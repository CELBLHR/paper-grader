# -*- coding: utf-8 -*-
"""pdf vs docx 配对实验：同一篇论文的两种格式各跑一次，比较分数差。

设计要点：**配对**而非分组比较。同篇论文内容相同，唯一变量是格式，
这样比较能把"两组真实水平不同"这个混杂因素彻底排除。

用法：
    python agent/format_ab.py --dry          # 只看找到哪些配对
    python agent/format_ab.py --pairs 6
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
INPUT = ROOT / "data/inputs"
OUT = ga.OUT


def norm_stem(p: Path) -> str:
    """归一化文件名：去掉 (2)(1)、_20260625... 、行尾 pdf、空格。"""
    s = p.stem
    s = re.sub(r"[(（]\d+[)）]", "", s)
    s = re.sub(r"_\d{8,}", "", s)
    s = re.sub(r"\s+", "", s)
    s = re.sub(r"(pdf|PDF)$", "", s)
    return s.strip()


def find_pairs(limit=6):
    """在同一目录里找同名 pdf/docx 配对。"""
    dirs = {}
    for p in INPUT.rglob("*"):
        if not p.is_file() or p.name.startswith(("~$", ".")):
            continue
        ext = p.suffix.lower().lstrip(".")
        if ext not in ("pdf", "docx"):
            continue
        dirs.setdefault(p.parent, {"pdf": {}, "docx": {}})[ext][norm_stem(p)] = p
    pairs = []
    for d, m in dirs.items():
        for stem, pdf in m["pdf"].items():
            docx = m["docx"].get(stem)
            if docx:
                pairs.append({"dir": d, "stem": stem, "pdf": pdf, "docx": docx})
    # 优先挑正文体量接近的（大小差异大的可能不是同一版本）
    pairs.sort(key=lambda x: abs(x["pdf"].stat().st_size - x["docx"].stat().st_size))
    return pairs[:limit]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pairs", type=int, default=6)
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--max-tokens", type=int, default=400_000)
    a = ap.parse_args()

    pairs = find_pairs(a.pairs)
    if not pairs:
        print("未找到同名的 pdf/docx 配对")
        return 1
    print(f"找到 {len(pairs)} 对：\n")
    for i, p in enumerate(pairs, 1):
        print(f"{i}. [{p['dir'].name[:26]}]")
        print(f"   pdf : {p['pdf'].name[:60]}  ({p['pdf'].stat().st_size / 1024:.0f} KB)")
        print(f"   docx: {p['docx'].name[:60]}  ({p['docx'].stat().st_size / 1024:.0f} KB)")
    if a.dry:
        return 0

    jobs = []
    for i, p in enumerate(pairs, 1):
        jobs.append((f"P{i:02d}pdf", p["pdf"]))
        jobs.append((f"P{i:02d}docx", p["docx"]))

    results = {}
    print(f"\n开始配对评测（{len(jobs)} 次运行）…\n")

    def one(label, path):
        return label, ga.run(path, max_tokens=a.max_tokens, verbose=False, label=label)

    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(one, lab, path): lab for lab, path in jobs}
        for fut in as_completed(futs):
            lab = futs[fut]
            try:
                lab, res = fut.result()
            except Exception as e:  # noqa: BLE001
                print(f"  {lab} 异常 {type(e).__name__}: {e}")
                results[lab] = {"status": "error", "total": None}
                continue
            results[lab] = res
            print(f"  {lab}  {res['status']:<12} {res['total']}  "
                  f"步 {res['steps']:>2}  {res['tokens'] / 1000:.0f}k")

    print(f"\n{'配对':<6}{'pdf':>6}{'docx':>7}{'Δ(docx-pdf)':>13}   来源")
    print("-" * 66)
    diffs = []
    for i, p in enumerate(pairs, 1):
        a_ = results.get(f"P{i:02d}pdf", {}).get("total")
        b_ = results.get(f"P{i:02d}docx", {}).get("total")
        src = p["dir"].name[:22]
        if a_ is None or b_ is None:
            print(f"P{i:<5}{a_ or '—':>6}{b_ or '—':>7}{'—':>13}   {src}")
            continue
        d = b_ - a_
        diffs.append(d)
        print(f"P{i:<5}{a_:>6.0f}{b_:>7.0f}{d:>+13.0f}   {src}")

    if diffs:
        print("-" * 66)
        print(f"{'均值':<6}{'':>6}{'':>7}{st.mean(diffs):>+13.2f}")
        print(f"{'中位':<6}{'':>6}{'':>7}{st.median(diffs):>+13.2f}")
        se = (st.pstdev(diffs) / len(diffs) ** 0.5) if len(diffs) > 1 else 0
        print(f"标准误 {se:.2f}   样本 {len(diffs)} 对")
        verdict = ("⚠️ 存在格式偏差（|均值| > 2×标准误 且 >3 分）"
                   if se and abs(st.mean(diffs)) > max(2 * se, 3)
                   else "格式偏差不显著（在噪声范围内）")
        print(f"\n结论：{verdict}")

    (OUT / "format_ab.json").write_text(
        json.dumps({"pairs": [str(p["stem"]) for p in pairs], "results": results},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
