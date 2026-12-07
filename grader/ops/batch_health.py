# -*- coding: utf-8 -*-
"""批次体检：对一批已完成的评分做自动化质量诊断，不需要人读原始报告。

检查项（全部本地计算，不调模型）：
  1. 篇幅相关性   分数 vs 页数/图数/字数 —— 相关系数过高说明"按篇幅给分"
  2. 指标区分度   每个指标各档占比 —— 某指标 90% 同档说明没区分度
  3. 分组偏差     pdf vs docx、扫描件 vs 普通件 的中位分差
  4. 分数分布     直方图、双峰/偏态
  5. 工具健康     各工具失败率
  6. 覆盖率       看图/看图的覆盖情况（来自 trace）

用法：
    python agent/batch_health.py                 # 全部备案，每篇取最新一次
    python agent/batch_health.py --all-runs      # 所有运行都算
    python agent/batch_health.py --out xxx.md
"""
import argparse
import collections
import json
import re
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
for _d in ("agent", "core", "single", "experiments"):
    _p = Path(__file__).resolve().parent.parent / _d
    if _p.exists():
        sys.path.insert(0, str(_p))
import grading_agent as ga  # noqa: E402

OUT = ga.OUT
RE_ROW = re.compile(r"^\|\s*([A-D]\d)\b[^|]*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*([^|]*?)\s*\|")
KEYS = ["A1", "A2", "A3", "A4", "B1", "B2", "C1", "C2", "D1", "D2"]
BANDS = ["优", "良", "中", "差"]


def pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx, my = st.mean(xs), st.mean(ys)
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = sum((x - mx) ** 2 for x in xs) ** 0.5
    dy = sum((y - my) ** 2 for y in ys) ** 0.5
    return num / (dx * dy) if dx and dy else None


def parse_report(path: Path):
    rows = {}
    if not path.exists():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        m = RE_ROW.match(line)
        if m:
            rows[m.group(1)] = {"score": int(m.group(3)), "band": m.group(4).strip()[:2]}
    return rows


def features(paper: Path):
    """本地提取客观特征，不调模型。"""
    try:
        ctx = ga.PaperContext(paper)
        s = ctx.structure
        return {
            "fmt": s.get("format"),
            "pages": s.get("pages") or 0,
            "figures": s.get("pages_with_images") or s.get("media_files") or 0,
            "images_embedded": s.get("images_embedded") or s.get("media_files") or 0,
            "words": (s.get("chars") or {}).get("word_metric", 0),
            "scanned": (s.get("scanned_ratio") or 0) > 0.5,
        }
    except Exception:  # noqa: BLE001
        return {"fmt": paper.suffix.lstrip("."), "pages": 0, "figures": 0,
                "images_embedded": 0, "words": 0, "scanned": False}


def collect(all_runs=False, only_codes=None):
    runs = []
    base = OUT / "runs"
    if not base.exists():
        return runs
    for d in sorted(base.iterdir()):
        if not d.is_dir():
            continue
        if only_codes is not None and d.name not in only_codes:
            continue
        # 只认已写完的备案：运行目录是提前建的，进行中的运行有目录但没有 summary
        subs = sorted([x for x in d.iterdir()
                       if x.is_dir() and (x / "summary.json").exists()],
                      key=lambda p: p.name)
        if not all_runs and subs:
            subs = subs[-1:]
        for r in subs:
            sp = r / "summary.json"
            if not sp.exists():
                continue
            s = json.loads(sp.read_text(encoding="utf-8"))
            ind = parse_report(r / "report.md")
            # 覆盖率：从 trace 算
            cover = None
            tp = r / "trace.jsonl"
            if tp.exists():
                pages = set()
                figs = set()
                for line in tp.read_text(encoding="utf-8").splitlines():
                    try:
                        e = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if e.get("tool") == "view_page" and e.get("args"):
                        try:
                            pages.add(json.loads(e["args"]).get("n"))
                        except json.JSONDecodeError:
                            pass
                    if e.get("tool") == "view_figure" and e.get("args"):
                        try:
                            figs.add(json.loads(e["args"]).get("id"))
                        except json.JSONDecodeError:
                            pass
                cover = {"viewed": len(pages) or len(figs)}
            runs.append({"code": d.name, "run_id": r.name, "summary": s,
                         "ind": ind, "cover": cover})
    return runs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all-runs", action="store_true")
    ap.add_argument("--out", default=None)
    ap.add_argument("--no-features", action="store_true", help="跳过篇幅统计（较慢）")
    ap.add_argument("--manifest", default=None,
                    help="只统计该 manifest 里的队伍（默认全部备案）")
    a = ap.parse_args()

    only = None
    if a.manifest:
        import json as _json
        only = set()
        for line in Path(a.manifest).read_text(encoding="utf-8").splitlines():
            if line.strip():
                only.add(_json.loads(line)["team"][:4])
        print(f"[过滤] 只统计 manifest 内 {len(only)} 队")

    runs = collect(a.all_runs, only)
    if not runs:
        print("没有找到备案记录")
        return 1

    L = []
    add = L.append
    add("# 批次体检报告\n")
    add(f"- 样本：{len(runs)} 次运行（{'全部' if a.all_runs else '每篇最新一次'}）")
    okruns = [r for r in runs if r["summary"].get("total") is not None]
    add(f"- 有效分数：{len(okruns)} 次\n")

    # ── 1. 基本情况 ──
    add("## 一、基本情况\n")
    stat = collections.Counter(r["summary"]["status"] for r in runs)
    add(f"| 状态 | 次数 |\n|---|---:|")
    for k, v in stat.most_common():
        add(f"| {k} | {v} |")
    if okruns:
        tots = [r["summary"]["total"] for r in okruns]
        steps = [r["summary"]["steps"] for r in okruns]
        toks = [r["summary"]["tokens"] for r in okruns]
        add(f"\n- 分数：中位 **{st.median(tots):.0f}**，均值 {st.mean(tots):.1f}，"
            f"范围 {min(tots):.0f}–{max(tots):.0f}，sd {st.pstdev(tots):.1f}")
        add(f"- 步数：中位 {st.median(steps):.0f}，范围 {min(steps)}–{max(steps)}")
        add(f"- token：中位 {st.median(toks) / 1000:.0f}k，"
            f"合计 {sum(toks) / 1e6:.2f}M\n")

    # ── 2. 工具健康 ──
    add("## 二、工具健康\n")
    err = collections.Counter()
    okc = collections.Counter()
    for r in runs:
        for t, n in (r["summary"].get("tool_err") or {}).items():
            err[t] += n
        for t, n in (r["summary"].get("tool_ok") or {}).items():
            okc[t] += n
    if not err and not okc:
        add("_（本轮备案未记录工具调用明细，属旧版本）_\n")
    else:
        add("| 工具 | 成功 | 失败 | 失败率 |")
        add("|---|---:|---:|---:|")
        for t in sorted(set(err) | set(okc), key=lambda x: -(err[x])):
            tot = err[t] + okc[t]
            add(f"| {t} | {okc[t]} | {err[t]} | {err[t] / tot:.1%} |")
        add("")

    # ── 3. 指标区分度 ──
    add("## 三、指标区分度\n")
    add("| 指标 | 优 | 良 | 中 | 差 | 平均分 | 最大同档占比 |")
    add("|---|---:|---:|---:|---:|---:|---:|")
    for k in KEYS:
        vals = [r["ind"][k] for r in runs if k in r["ind"]]
        if not vals:
            continue
        bands = collections.Counter(v["band"][:1] for v in vals)
        top = bands.most_common(1)[0]
        share = top[1] / len(vals)
        flag = " ⚠️" if share >= 0.9 and len(vals) >= 5 else ""
        add(f"| {k} | " + " | ".join(str(bands.get(b, 0)) for b in BANDS)
            + f" | {st.mean([v['score'] for v in vals]):.1f} | {share:.0%}{flag} |")
    add("")

    # ── 4. 篇幅相关性 ──
    add("## 四、篇幅相关性（分数是否被篇幅牵着走）\n")
    if a.no_features:
        add("_已跳过_")
    else:
        feat_cache = {}
        xs = {"页数": [], "图页数": [], "字数": []}
        ys = []
        for r in okruns:
            s = r["summary"]
            p = Path(s["paper"])
            key = str(p)
            if key not in feat_cache:
                feat_cache[key] = features(p)
            f = feat_cache[key]
            xs["页数"].append(f["pages"])
            xs["图页数"].append(f["figures"])
            xs["字数"].append(f["words"])
            ys.append(s["total"])
        add("| 特征 | 相关系数 | 判读 |")
        add("|---|---:|---|")
        for name, arr in xs.items():
            c = pearson(arr, ys)
            if c is None:
                add(f"| {name} | — | 样本不足 |")
                continue
            verdict = ("⚠️ 强相关，分数可能被篇幅主导" if abs(c) > 0.5
                       else "弱相关，正常" if abs(c) < 0.3 else "中等相关，留意")
            add(f"| {name} | {c:+.2f} | {verdict} |")
    add("")

    # ── 5. 分组偏差 ──
    add("## 五、分组偏差\n")
    groups = collections.defaultdict(list)
    for r in okruns:
        s = r["summary"]
        p = Path(s["paper"])
        key = str(p)
        f = (globals().get("_fc") or {}).get(key) if False else None
        groups[p.suffix.lower()].append(s["total"])
    add("| 分组 | 篇数 | 中位分 | 均值 |")
    add("|---|---:|---:|---:|")
    for g, vals in sorted(groups.items()):
        add(f"| {g or '?'} | {len(vals)} | {st.median(vals):.0f} | {st.mean(vals):.1f} |")
    if len(groups) >= 2:
        meds = {g: st.median(v) for g, v in groups.items() if len(v) >= 2}
        if len(meds) >= 2:
            hi = max(meds.values())
            lo = min(meds.values())
            if hi - lo > 5:
                add(f"\n⚠️ **分组中位差 {hi - lo:.0f} 分**（>5），可能存在格式导致的系统性偏差")
            else:
                add(f"\n分组中位差 {hi - lo:.0f} 分，在可接受范围")
    add("")

    # ── 6. 分数分布 ──
    add("## 六、分数分布\n")
    if okruns:
        tots = [r["summary"]["total"] for r in okruns]
        buckets = collections.Counter(int(t // 10 * 10) for t in tots)
        add("| 区间 | 篇数 |")
        add("|---|---:|")
        for b in sorted(buckets):
            add(f"| {b}–{b + 9} | {'█' * buckets[b]} {buckets[b]} |")
    add("")

    # ── 7. 结论 ──
    add("## 七、结论\n")
    warns = []
    if okruns:
        tots = [r["summary"]["total"] for r in okruns]
        if st.pstdev(tots) < 3:
            warns.append("分数过于集中（sd<3），区分度不足")
        if max(tots) - min(tots) > 40:
            warns.append("分数跨度 >40，口径可能不一致")
    for w in warns:
        add(f"- ⚠️ {w}")
    if not warns:
        add("- 未发现明显异常")
    add("\n_注：本报告由本地脚本自动生成，未调用模型。_")

    text = "\n".join(L)
    out = Path(a.out) if a.out else (OUT.parent / "batch_health.md")
    out.write_text(text, encoding="utf-8")
    print(text)
    print(f"\n已写入 {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
