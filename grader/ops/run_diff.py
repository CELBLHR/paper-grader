# -*- coding: utf-8 -*-
"""分析同一篇论文多次运行之间的差异：到底哪一步开始分叉。

用法：python agent/run_diff.py A001
"""
import collections
import json
import sys
from pathlib import Path

OUT = Path(r"F:\2026_08_10\paper_grading\data/products\grader-out\agent")


def load_runs(code):
    base = OUT / "runs" / code
    if not base.exists():
        return []
    runs = []
    for d in sorted(base.iterdir()):
        if not d.is_dir():
            continue
        s_path = d / "summary.json"
        t_path = d / "trace.jsonl"
        if not s_path.exists():
            continue
        s = json.loads(s_path.read_text(encoding="utf-8"))
        trace = []
        if t_path.exists():
            trace = [json.loads(l) for l in
                     t_path.read_text(encoding="utf-8").splitlines() if l.strip()]
        runs.append({"dir": d.name, "summary": s, "trace": trace})
    return runs


def seq_of(trace):
    """工具调用序列（去掉只记 reasoning 的条目）。"""
    out = []
    for r in trace:
        if r.get("kind") in ("reasoning", "budget_warning"):
            continue
        t = r.get("tool")
        if not t:
            continue
        a = (r.get("args") or "").strip("{}").replace('"', "").replace(":", "=")
        out.append(f"{t}({a})" if a and a != "{}" else t)
    return out


def main():
    codes = sys.argv[1:] or ["A001", "A006", "A008", "A009"]
    for code in codes:
        runs = load_runs(code)
        if len(runs) < 2:
            print(f"\n=== {code}: 备案不足（{len(runs)} 次）")
            continue
        print(f"\n{'=' * 66}\n=== {code}   共 {len(runs)} 次备案")
        print(f"{'run_id':<22}{'总分':>5}{'步':>4}{'调用':>5}{'token':>8}{'配图':>5}"
              f"{'config':>14}")
        for r in runs:
            s = r["summary"]
            print(f"{r['dir']:<22}{(s.get('total') or 0):>5}{s['steps']:>4}"
                  f"{s['calls']:>5}{s['tokens'] / 1000:>7.0f}k"
                  f"{s.get('images_sent', 0):>5}{s.get('config_hash', '?'):>14}")

        totals = [r["summary"].get("total") for r in runs]
        names = [" ".join(f"{x:g}" for x in totals)]
        print(f"  得分：{names[0]}")

        # 看过的页/图 —— 这是分叉最可能的地方
        print("\n  各次查看的页面/图片：")
        for r in runs:
            pages = [json.loads(x["args"]).get("n") for x in r["trace"]
                     if x.get("tool") == "view_page" and x.get("args")]
            figs = [json.loads(x["args"]).get("id") for x in r["trace"]
                    if x.get("tool") == "view_figure" and x.get("args")]
            got = pages or figs
            print(f"    {r['dir'][-4:]}  {len(got)} 张：{got}")

        # 工具使用分布
        print("\n  工具分布：")
        for r in runs:
            c = collections.Counter(x["tool"] for x in r["trace"] if x.get("tool"))
            print(f"    {r['dir'][-4:]}  {dict(c.most_common())}")

        # 各指标
        print("\n  逐项得分：")
        keys = ["A1", "A2", "A3", "A4", "B1", "B2", "C1", "C2", "D1", "D2"]
        rows = {}
        for r in runs:
            rp = OUT / "runs" / code / r["dir"] / "report.md"
            if not rp.exists():
                continue
            got = {}
            import re
            for line in rp.read_text(encoding="utf-8").splitlines():
                m = re.match(r"^\|\s*([A-D]\d)\b[^|]*\|\s*(\d+)\s*\|\s*(\d+)\s*\|", line)
                if m:
                    got[m.group(1)] = int(m.group(3))
            rows[r["dir"][-4:]] = got
        if rows:
            head = "    指标  " + "  ".join(f"{k:<4}" for k in rows)
            print(head)
            for k in keys:
                vals = [rows[t].get(k) for t in rows]
                spread = max(v for v in vals if v is not None) - min(
                    v for v in vals if v is not None) if all(v is not None for v in vals) else None
                mark = "  ← 波动" if spread else ""
                print(f"    {k:<6}" + "  ".join(f"{v if v is not None else '—':<4}" for v in vals) + mark)


if __name__ == "__main__":
    main()
