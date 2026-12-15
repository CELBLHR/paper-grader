# -*- coding: utf-8 -*-
"""全量批跑：读 manifest，用 agent loop 逐篇批改。

特性：
  · 断点续跑：已成功且 config_hash 相同的篇目自动跳过（--redo 强制重跑）
  · 并发可调：默认 20
  · 全程备案：每次运行独立目录 + index.jsonl

用法：
    python agent/run_batch.py --dry
    python agent/run_batch.py --concurrency 20
    python agent/run_batch.py --codes C001,C002 --redo
"""
import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
for _d in ("agent", "core", "single", "experiments"):
    _p = Path(__file__).resolve().parent.parent / _d
    if _p.exists():
        sys.path.insert(0, str(_p))
import grading_agent as ga  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "config"))
import paths  # noqa: E402

ROOT = paths.PROJECT_ROOT
MANIFEST = paths.BASELINE_MANIFEST
OUT = ga.OUT


def remap(p: Path) -> Path:
    """manifest 里的路径可能来自旧的目录结构（第三批/...），自动重映射到 data/inputs/第三批/..."""
    if p.is_file():
        return p
    s = str(p)
    for marker, repl in (("\\第三批\\", "\\data/inputs\\第三批\\"),
                         ("/第三批/", "/data/inputs/第三批/")):
        if marker in s:
            alt = Path(s.replace(marker, repl, 1))
            if alt.is_file():
                return alt
    return p


def load_cases(manifest=MANIFEST):
    cases = []
    for line in Path(manifest).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        p = remap(Path(r["report_path"]))
        r["_path"] = p
        r["_exists"] = p.is_file()
        cases.append(r)
    return cases


def done_map():
    """已完成记录：label -> latest {config_hash,...}"""
    f = OUT / "index.jsonl"
    got = {}
    if not f.exists():
        return got
    for line in f.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("status") == "ok" and e.get("total") is not None:
            got[Path(e["paper"]).stem[:24]] = e
    return got


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default=str(MANIFEST))
    ap.add_argument("--concurrency", type=int, default=20)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--codes", default=None)
    ap.add_argument("--redo", action="store_true")
    ap.add_argument("--max-tokens", type=int, default=500_000)
    ap.add_argument("--rubric", default="intl-2026-r1")
    ap.add_argument("--no-auto-retry", dest="auto_retry", action="store_false",
                    help="超预算时不自动加倍重试")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    cases = load_cases(a.manifest)
    if a.codes:
        want = {c.strip().upper() for c in a.codes.split(",") if c.strip()}
        cases = [c for c in cases if c["team"][:4].upper() in want]
    missing = [c for c in cases if not c["_exists"]]
    cases = [c for c in cases if c["_exists"]]

    # 不支持的格式（.doc 等）直接判 invalid，不进模型：读了也读不出来，只会浪费预算
    unsupported = [c for c in cases if c["_path"].suffix.lower() not in (".pdf", ".docx")]
    cases = [c for c in cases if c["_path"].suffix.lower() in (".pdf", ".docx")]

    print(f"manifest：可跑 {len(cases)}，缺文件 {len(missing)}，格式不支持 {len(unsupported)}")
    for c in missing:
        print(f"  [缺文件] {c['team']}  {c['_path']}")
    for c in unsupported:
        print(f"  [不支持] {c['team']}  {c['_path'].suffix}（需参赛队补交 PDF）")
    if a.dry:
        return 0

    # 用队号做 label，避免同名论文互相覆盖
    if not a.redo:
        got = done_map()
        keep = []
        for c in cases:
            code = c["team"][:4]
            if code in got:
                continue
            keep.append(c)
        skipped = len(cases) - len(keep)
        if skipped:
            print(f"续跑：跳过已完成 {skipped} 队")
        cases = keep
    if a.limit:
        cases = cases[:a.limit]
    if not cases:
        print("没有需要跑的篇目")
        return 0

    print(f"开始批改 {len(cases)} 队，并发 {a.concurrency}，预算 {a.max_tokens // 1000}k/篇\n")
    t0 = time.time()
    results = {}

    def one(c):
        code = c["team"][:4]
        res = ga.run(c["_path"], max_tokens=a.max_tokens, verbose=False,
                     label=code, rubric=a.rubric)

        # 两类失败，处理方式不同：
        #   infra_error —— 网络/API 瞬时故障，与材料无关 → **同预算**再试一次
        #   over_budget —— 算力不够（图多/正文长）→ 逐级**升预算**
        if res["status"] == "infra_error" and a.auto_retry:
            print(f"    {code} 基础设施故障（网络/API），同预算重试")
            res = ga.run(c["_path"], max_tokens=a.max_tokens, verbose=False,
                         label=code, rubric=a.rubric)

        if res["status"] == "over_budget" and a.auto_retry:
            # 实测 D006（106 页 / 60 个图页）400k、800k 都不够，需要第三档。
            for mult in (2, 3):
                budget = a.max_tokens * mult
                print(f"    {code} 超预算，以 {budget // 1000}k 预算重试")
                res = ga.run(c["_path"], max_tokens=budget, verbose=False,
                             label=code, rubric=a.rubric)
                if res["status"] != "over_budget":
                    break
        return code, res

    with ThreadPoolExecutor(max_workers=a.concurrency) as ex:
        futs = {ex.submit(one, c): c for c in cases}
        done = 0
        for fut in as_completed(futs):
            c = futs[fut]
            code = c["team"][:4]
            done += 1
            try:
                code, res = fut.result()
            except Exception as e:  # noqa: BLE001
                print(f"[{done}/{len(cases)}] {code} 异常 {type(e).__name__}: {e}")
                results[code] = {"status": "error", "total": None}
                continue
            results[code] = res
            hist = c.get("total")
            d = (res["total"] - hist) if (res.get("total") is not None and hist) else None
            print(f"[{done}/{len(cases)}] {code} {c['school'][:10]:<12} "
                  f"{res['status']:<12} {res.get('total')}  "
                  f"{'' if d is None else f'历史{hist} Δ{d:+.0f}'}  "
                  f"步{res['steps']:>2} {res['tokens'] / 1000:.0f}k")

    el = time.time() - t0
    ok = [r for r in results.values() if r.get("total") is not None]
    import statistics as st
    print(f"\n完成 {len(ok)}/{len(cases)}，用时 {el / 60:.1f} 分钟")
    if ok:
        tots = [r["total"] for r in ok]
        tok = sum(r["tokens"] for r in ok)
        print(f"分数 中位 {st.median(tots):.0f} 均值 {st.mean(tots):.1f} "
              f"范围 {min(tots):.0f}–{max(tots):.0f}")
        print(f"token 合计 {tok / 1e6:.2f}M，单篇中位 {st.median([r['tokens'] for r in ok]) / 1000:.0f}k")
        print(f"费用约 ${sum(r['billing']['usd_peak'] for r in ok):.2f}")
    bad = {k: v["status"] for k, v in results.items() if v.get("total") is None}
    if bad:
        print(f"\n未完成 {len(bad)} 队：{bad}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
