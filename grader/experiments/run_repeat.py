# -*- coding: utf-8 -*-
"""方差基线：同样的配置、同样的论文，重复跑 N 次，看分数到底抖多少。

用法：python agent/run_repeat.py --codes A001,A006,A008,A009 --rounds 3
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
import run_pilot as rp  # noqa: E402

OUT = ga.OUT


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--codes", default="A001,A006,A008,A009")
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--max-tokens", type=int, default=400_000)
    a = ap.parse_args()
    want = {c.strip().upper() for c in a.codes.split(",")}

    teams = {}
    for d in rp.INPUT.rglob("*"):
        if d.is_dir() and re.match(r"^A0(0[1-9]|10)", d.name) and d.name[:4].upper() in want:
            f = rp.pick_main(d)
            if f:
                teams[d.name[:4]] = f

    print(f"方差基线：{len(teams)} 篇 × {a.rounds} 轮\n")
    runs = {c: [] for c in teams}
    for rnd in range(1, a.rounds + 1):
        print(f"--- 第 {rnd} 轮 ---")

        def one(code):
            return code, ga.run(teams[code], max_tokens=a.max_tokens,
                                verbose=False, label=code)

        with ThreadPoolExecutor(max_workers=len(teams) or 1) as ex:
            futs = {ex.submit(one, c): c for c in sorted(teams)}
            for fut in as_completed(futs):
                code = futs[fut]
                try:
                    code, res = fut.result()
                except Exception as e:  # noqa: BLE001
                    print(f"  {code} 异常 {type(e).__name__}")
                    continue
                t = res.get("total")
                runs[code].append({"total": t, "steps": res["steps"],
                                   "tokens": res["tokens"], "status": res["status"]})
                print(f"  {code}  {res['status']:<13} {t}  "
                      f"步 {res['steps']:>2}  {res['tokens'] / 1000:.0f}k")

    print(f"\n{'队号':<6}{'各次得分':<22}{'中位':>6}{'极差':>6}{'sd':>6}{'中位步数':>9}")
    print("-" * 60)
    all_sd = []
    for code in sorted(runs):
        vals = [r["total"] for r in runs[code] if r["total"] is not None]
        stps = [r["steps"] for r in runs[code]]
        if not vals:
            print(f"{code:<6}全部失败")
            continue
        sd = st.pstdev(vals) if len(vals) > 1 else 0.0
        all_sd.append(sd)
        print(f"{code:<6}{str(vals):<22}{st.median(vals):>6.0f}"
              f"{max(vals) - min(vals):>6}{sd:>6.1f}{st.median(stps):>9.0f}")
    if all_sd:
        print("-" * 60)
        print(f"平均篇内标准差：{st.mean(all_sd):.2f}")
        print(f"→ 任何改动的效果必须大于约 {2 * st.mean(all_sd):.1f} 分才算超出噪声")
    (OUT / "variance_baseline.json").write_text(
        json.dumps(runs, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
