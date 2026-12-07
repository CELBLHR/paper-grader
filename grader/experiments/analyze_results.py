# -*- coding: utf-8 -*-
"""分析批量跑分结果：状态、Δ 分布、与篇幅的关系、成本。"""
import json
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "config"))
import paths
ROOT = paths.GRADER
F = paths.GRADER_OUT / "full" / "results.jsonl"

rows_raw = [json.loads(l) for l in F.read_text(encoding="utf-8").splitlines() if l.strip()]
# 同一队可能有多条（失败后重跑），保留最后一条
latest = {}
for r in rows_raw:
    latest[r["code"]] = r
rows = list(latest.values())
ok = [r for r in rows if r.get("status") == "ok" and r.get("total") is not None]
bad = [r for r in rows if r not in ok]

print(f"总记录 {len(rows)}   成功 {len(ok)}   异常 {len(bad)}")
if bad:
    print("\n异常明细：")
    for r in bad:
        print(f"  {r['code']:<6}{r.get('status'):<16}{str(r.get('error', ''))[:70]}")

print(f"\n校验通过 {sum(1 for r in ok if r['verify'] == 'PASS')}/{len(ok)}"
      f"   失败 {sum(1 for r in ok if r['verify'] != 'PASS')}")

d = [r["total"] - r["hist"] for r in ok]
print(f"\nΔ（新 − 历史）")
print(f"  中位 {st.median(d):+.1f}   均值 {st.mean(d):+.1f}   "
      f"范围 {min(d):+.0f} ~ {max(d):+.0f}   标准差 {st.pstdev(d):.1f}")
q = st.quantiles(d, n=4)
print(f"  Q1 {q[0]:+.1f}   Q3 {q[2]:+.1f}   |Δ|≤5 的占比 {sum(1 for x in d if abs(x) <= 5) / len(d):.0%}"
      f"   |Δ|≤10 {sum(1 for x in d if abs(x) <= 10) / len(d):.0%}")

tn = [r["hist"] for r in ok]
print(f"\n历史分  均值 {st.mean(tn):.1f}  sd {st.pstdev(tn):.1f}  范围 {min(tn)}–{max(tn)}")
nn = [r["total"] for r in ok]
print(f"新分数  均值 {st.mean(nn):.1f}  sd {st.pstdev(nn):.1f}  范围 {min(nn):g}–{max(nn):g}")

print(f"\n篇幅相关性（页数 vs Δ）")
for lo, hi in [(1, 15), (16, 30), (31, 45), (46, 999)]:
    grp = [r for r in ok if lo <= r["n_pages"] <= hi]
    if grp:
        dd = [r["total"] - r["hist"] for r in grp]
        print(f"  {lo:>3}-{hi if hi < 999 else '∞':<3}页  n={len(grp):>3}  Δ中位 {st.median(dd):+5.1f}  "
              f"Δ均值 {st.mean(dd):+5.1f}")

tok = [r["tokens"] for r in ok]
sec = [r["secs"] for r in ok]
print(f"\n成本")
print(f"  token  总计 {sum(tok) / 1e6:.2f}M   中位 {st.median(tok) / 1e3:.1f}k   范围 {min(tok) / 1e3:.1f}k–{max(tok) / 1e3:.1f}k")
print(f"  单篇秒  中位 {st.median(sec):.0f}s   范围 {min(sec)}–{max(sec)}s")
print(f"  按 113 篇外推：约 {sum(tok) / len(ok) * 113 / 1e6:.2f}M token")

rk = sorted(ok, key=lambda r: r["total"] - r["hist"])
print("\n偏最严的 5 篇：")
for r in rk[:5]:
    print(f"  {r['code']} {r['school'][:10]:<12} {r['n_pages']:>3}页 历史{r['hist']} → {r['total']:g}  Δ{r['total'] - r['hist']:+g}")
print("偏最松的 5 篇：")
for r in rk[-5:]:
    print(f"  {r['code']} {r['school'][:10]:<12} {r['n_pages']:>3}页 历史{r['hist']} → {r['total']:g}  Δ{r['total'] - r['hist']:+g}")
