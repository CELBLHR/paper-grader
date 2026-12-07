# -*- coding: utf-8 -*-
"""跑「试改10」的 10 篇，与 8 月子智能体、单次 pipeline 做三方对照。

用法：python agent/run_pilot.py [--dry]
"""
import argparse
import json
import re
import statistics as st
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
for _d in ("agent", "core", "single", "experiments"):
    _p = Path(__file__).resolve().parent.parent / _d
    if _p.exists():
        sys.path.insert(0, str(_p))
import grading_agent as ga  # noqa: E402

ROOT = ga.ROOT.parent.parent
INPUT = ROOT / "data/inputs" / "第三批"
OUT = ga.OUT

# 8 月子智能体的参考分（来自 试改10 manifest）
REF8 = {"A001": 87, "A002": 86, "A003": 72, "A004": 77, "A005": 81,
        "A006": 85, "A007": 76, "A008": 76, "A009": 81, "A010": 79}
# 我们单次 pipeline 的分（facts-v4 阶段跑的 pilot）
SINGLE = {"A001": 85, "A002": 84, "A003": 71, "A004": 72, "A005": 79,
          "A006": 80, "A007": 84, "A008": 73, "A009": 73, "A010": 83}

GOOD = ("技术报告", "技术说明书", "研究报告", "说明书", "报告")
BAD = ("附件", "仿真", "检测", "PPT", "ppt", "展示材料", "软著", "专利", "声明", "优势", "清单")


def score_name(p: Path):
    n = p.stem
    s = 0
    s += sum(3 for k in ("技术报告", "技术说明书", "研究报告") if k in n)
    s += sum(1 for k in GOOD if k in n)
    s -= sum(4 for k in BAD if k in n)
    if p.suffix.lower() == ".pdf":
        s += 2
    return s


def pick_main(team_dir: Path):
    cands = [p for p in team_dir.rglob("*")
             if p.is_file() and p.suffix.lower() in (".pdf", ".docx")
             # 排除 Word 临时锁文件 ~$xxx.docx 与隐藏文件，它们不是论文
             and not p.name.startswith(("~$", "."))]
    if not cands:
        return None
    return max(cands, key=lambda p: (score_name(p), p.stat().st_size))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--concurrency", type=int, default=3)
    ap.add_argument("--max-steps", type=int, default=100)
    ap.add_argument("--max-tokens", type=int, default=400_000)
    ap.add_argument("--max-images", type=int, default=40)
    ap.add_argument("--codes", default=None, help="逗号分隔，只跑这些队号")
    a = ap.parse_args()

    want = {x.strip().upper() for x in a.codes.split(",")} if a.codes else None

    teams = {}
    for d in INPUT.rglob("*"):
        if d.is_dir() and re.match(r"^A0(0[1-9]|10)", d.name):
            if want and d.name[:4].upper() not in want:
                continue
            main_file = pick_main(d)
            if main_file:
                teams[d.name[:4]] = main_file

    print(f"找到 {len(teams)} 支队伍：")
    for code in sorted(teams):
        print(f"  {code}  {teams[code].parent.name[:16]:<18} {teams[code].name[:52]}")
    if a.dry:
        return 0

    OUT.mkdir(parents=True, exist_ok=True)
    results = {}

    def one(code):
        return code, ga.run(teams[code], max_steps=a.max_steps,
                            max_tokens=a.max_tokens, max_images=a.max_images,
                            verbose=False, label=code)

    with ThreadPoolExecutor(max_workers=a.concurrency) as ex:
        futs = {ex.submit(one, c): c for c in sorted(teams)}
        for fut in as_completed(futs):
            code = futs[fut]
            try:
                code, res = fut.result()
            except Exception as e:  # noqa: BLE001
                print(f"  {code} 异常 {type(e).__name__}: {e}")
                results[code] = {"status": "error", "total": None}
                continue
            results[code] = res
            print(f"  {code}  {res['status']:<14} 总分 {res['total']}  "
                  f"步 {res['steps']:>2} 调用 {res['calls']:>2} "
                  f"{res['tokens'] / 1000:.0f}k {res['elapsed_s']:.0f}s")

    print(f"\n{'队号':<6}{'8月参考':>7}{'单次':>6}{'agent':>7}{'agent-8月':>10}{'agent-单次':>11}")
    print("-" * 52)
    d8, ds = [], []
    for code in sorted(results):
        r = results[code]
        t = r.get("total")
        if t is None:
            print(f"{code:<6}{REF8.get(code, 0):>7}{SINGLE.get(code, 0):>6}{'—':>7}")
            continue
        x = t - REF8[code]
        y = t - SINGLE[code]
        d8.append(x)
        ds.append(y)
        print(f"{code:<6}{REF8[code]:>7}{SINGLE[code]:>6}{t:>7g}{x:>+10g}{y:>+11g}")
    if d8:
        print("-" * 52)
        print(f"{'Δ 中位':<6}{'':>7}{'':>6}{'':>7}{st.median(d8):>+10.1f}{st.median(ds):>+11.1f}")
        print(f"{'Δ 均值':<6}{'':>7}{'':>6}{'':>7}{st.mean(d8):>+10.1f}{st.mean(ds):>+11.1f}")
        print(f"|Δ|≤5 占比（vs 8月）：{sum(1 for x in d8 if abs(x) <= 5) / len(d8):.0%}")
    (OUT / "pilot_compare.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
