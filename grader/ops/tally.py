# -*- coding: utf-8 -*-
"""全量结果汇总：只统计 status=ok 且 total 非空的篇目。"""
import json
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
for _d in ("agent", "core", "single", "experiments"):
    _p = Path(__file__).resolve().parent.parent / _d
    if _p.exists():
        sys.path.insert(0, str(_p))
import run_batch as rb  # noqa: E402

RUNS = rb.OUT / "runs"
cases = rb.load_cases()

rows, ungraded = [], []
for c in cases:
    code = c["team"][:4]
    d = RUNS / code
    if not d.exists():
        ungraded.append((code, "无备案", None))
        continue
    subs = sorted([x for x in d.iterdir()
                   if x.is_dir() and (x / "summary.json").exists()],
                  key=lambda p: p.name)
    if not subs:
        ungraded.append((code, "无完成记录", None))
        continue
    s = json.loads((subs[-1] / "summary.json").read_text(encoding="utf-8"))
    if s.get("total") is None:
        ungraded.append((code, s["status"], s.get("note", "")[:70]))
        continue
    rows.append({"code": code, "hist": c.get("total"), "new": s["total"],
                 "status": s["status"], "steps": s["steps"],
                 "tokens": s["tokens"], "note": s.get("note", "")})

print(f"有分 {len(rows)} 篇   无分 {len(ungraded)} 篇   合计 {len(rows) + len(ungraded)}")
print("\n无分篇目（应当无分：材料不可解析或核心工具失败）：")
for code, why, note in ungraded:
    print(f"  {code}  {why}  {note}")

d = [r["new"] - r["hist"] for r in rows if r["hist"]]
print(f"\n{'':=<52}")
print(f"Δ（新 − 历史，n={len(d)}）")
print(f"  中位 {st.median(d):+.1f}   均值 {st.mean(d):+.1f}   sd {st.pstdev(d):.1f}")
print(f"  范围 {min(d):+.0f} ~ {max(d):+.0f}")
print(f"  |Δ|≤5: {sum(1 for x in d if abs(x) <= 5) / len(d):.0%}   "
      f"|Δ|≤10: {sum(1 for x in d if abs(x) <= 10) / len(d):.0%}")
new = [r["new"] for r in rows]
hist = [r["hist"] for r in rows if r["hist"]]
print(f"\n新分：中位 {st.median(new):.0f} 均值 {st.mean(new):.1f} "
      f"sd {st.pstdev(new):.1f} 范围 {min(new):.0f}–{max(new):.0f}")
print(f"历史：中位 {st.median(hist):.0f} 均值 {st.mean(hist):.1f} "
      f"sd {st.pstdev(hist):.1f} 范围 {min(hist):.0f}–{max(hist):.0f}")

tok = sum(r["tokens"] for r in rows)
print(f"\ntoken 合计 {tok / 1e6:.2f}M，单篇中位 {st.median([r['tokens'] for r in rows]) / 1000:.0f}k")
print(f"步数 中位 {st.median([r['steps'] for r in rows]):.0f}，"
      f"范围 {min(r['steps'] for r in rows)}–{max(r['steps'] for r in rows)}")

print("\n偏离最大的 10 篇：")
for r in sorted(rows, key=lambda x: -abs(x["new"] - x["hist"]))[:10]:
    print(f"  {r['code']} 历史{r['hist']} → {r['new']:.0f} "
          f"Δ{r['new'] - r['hist']:+.0f}  {r['status']} 步{r['steps']}")
