# -*- coding: utf-8 -*-
"""配置驱动的评分报告校验器：档位区间 / 一级加和 / 总分。
与具体赛道无关——全部从 rubric.yaml 读取，换细则不改代码。

用法：python tools/verify_report.py <报告.md> [--rubric intl-2026-r1]
"""
import argparse
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "config"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402
import config  # noqa: E402
ROOT = paths.GRADER


def load_rubric(rubric_id):
    return yaml.safe_load(config.resolve_rubric_path(rubric_id).read_text(encoding="utf-8"))


NUM = r"(\d+(?:\.\d+)?)"


def parse_indicators(md: str, codes=None):
    """抓 | A1 xxx | 12 | 8 | 良（7-9） | 这种行。容忍小数分，便于报出违规。
    指标 code 由细则动态生成（不再写死 A-D）。"""
    rows = {}
    if codes:
        ordered = sorted({str(c) for c in codes}, key=len, reverse=True)
        code_pat = "|".join(re.escape(c) for c in ordered)
        pat = re.compile(r"^\|\s*(" + code_pat + r")(?![A-Za-z0-9])[^|]*\|\s*"
                         + NUM + r"\s*\|\s*" + NUM + r"\s*\|\s*([^|]*?)\s*\|")
    else:
        pat = re.compile(r"^\|\s*([A-D]\d)\b[^|]*\|\s*" + NUM + r"\s*\|\s*" + NUM + r"\s*\|\s*([^|]*?)\s*\|")
    for line in md.splitlines():
        m = pat.match(line)
        if m:
            rows[m.group(1)] = {"full": float(m.group(2)),
                                "score": float(m.group(3)),
                                "band_raw": m.group(4)}
    return rows


def normalize_band(raw: str, band_names):
    """容忍 '良（7-9）' '良' '良好' 这类写法，取 rubric 里出现的档位名。"""
    for b in band_names:
        if b in raw:
            return b
    return None


def parse_total(md: str):
    m = re.search(r"\|\s*\**总分\**\s*\|\s*\**\s*(\d+(?:\.\d+)?)\s*\**\s*\|\s*\**\s*(\d+(?:\.\d+)?)\s*\**\s*\|", md)
    return float(m.group(2)) if m else None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("report")
    ap.add_argument("--rubric", default="intl-2026-r1")
    ap.add_argument("--font-status", default=None,
                    choices=["pass", "fail", "unknown"],
                    help="字体核验结论；fail 时按细则 font check 的 feeds 约束目标指标档位（首尾档之外）")
    a = ap.parse_args(argv)

    r = load_rubric(a.rubric)
    st = r["structure"]
    band_names = st["bands"]
    inds = {i["code"]: i for i in st["indicators"]}
    md = Path(a.report).read_text(encoding="utf-8")

    rows = parse_indicators(md, list(inds))
    print(f"校验 {Path(a.report).name}   细则 {r['id']}   总分上限 {r['total']}")
    print(f"解析到 {len(rows)} 项 / 应为 {len(inds)} 项")

    errors = []
    integer_only = bool(st.get("score_integer"))
    print("\n--- 档位区间 ---")
    for code, ind in inds.items():
        row = rows.get(code)
        if not row:
            errors.append(f"{code} 未解析到")
            print(f"  [FAIL] {code} 未解析到")
            continue
        band = normalize_band(row["band_raw"], band_names)
        if band is None:
            errors.append(f"{code} 档位无法识别: {row['band_raw']!r}")
            print(f"  [FAIL] {code} 档位无法识别: {row['band_raw']!r}")
            continue
        lo, hi = ind["bands"][band]
        ok = lo <= row["score"] <= hi
        flag = "OK  " if ok else "FAIL"
        if not ok:
            errors.append(f"{code} {row['score']:g} 不在 {band}[{lo},{hi}]")
        if integer_only and row["score"] != int(row["score"]):
            errors.append(f"{code} 得分 {row['score']:g} 不是整数（细则要求整数分）")
            flag = "FAIL"
        full_ok = row["full"] == ind["full"]
        if not full_ok:
            errors.append(f"{code} 满分不符 {row['full']:g}!={ind['full']}")
        print(f"  [{flag}] {code} 得分{row['score']:<5g} 档位{band} 区间[{lo},{hi}]"
              + ("" if full_ok else f"  !!满分{row['full']:g}!={ind['full']}"))

    print("\n--- 字体核验约束 ---")
    if a.font_status == "fail":
        fc = config.get_font_check(r)
        if not fc or not fc.get("feeds"):
            print("  [--]  本细则未配置字体核验目标指标，跳过字体档位约束")
        else:
            allowed = band_names[1:-1]          # 去掉首档与末档
            for code in fc["feeds"]:
                row = rows.get(code)
                band_x = normalize_band(row["band_raw"], band_names) if row else None
                if band_x is None:
                    errors.append(f"字体不符，但 {code} 档位无法解析，无法执行档位约束")
                    print(f"  [FAIL] 无法解析 {code} 档位")
                elif band_x not in allowed:
                    errors.append(f"字体不符时 {code} 档位必须 ∈ {allowed}，实际为 {band_x}")
                    print(f"  [FAIL] {code}={band_x}，字体不符时只允许 {allowed}")
                else:
                    print(f"  [OK  ] {code}={band_x}，在允许范围 {allowed} 内")
    elif a.font_status == "pass":
        print("  [OK  ] 字体符合，目标指标不受档位约束")
    else:
        print("  [--]  字体未核验，目标指标不受约束")

    print("\n--- 一级加和 ---")
    total = 0
    for g in st["groups"]:
        s = sum(rows[m]["score"] for m in g["members"] if m in rows)
        total += s
        ok = s <= g["full"]
        if not ok:
            errors.append(f"一级 {g['code']} 得分 {s} > 满分 {g['full']}")
        print(f"  [{'OK  ' if ok else 'FAIL'}] {g['code']} {g['name']}: {s} / {g['full']}")

    print("\n--- 总分 ---")
    reported = parse_total(md)
    print(f"  计算总分 = {total}   报告内总分 = {reported}")
    if reported is None:
        errors.append("报告里没找到总分行")
    elif reported != total:
        errors.append(f"总分不符：报告 {reported} != 加和 {total}")
    if total > r["total"]:
        errors.append(f"总分 {total} 超过上限 {r['total']}")

    print("\n" + "=" * 52)
    if errors:
        print(f"结论：不通过 —— {len(errors)} 处问题")
        for e in errors:
            print("  -", e)
        return 1
    print("结论：通过 —— 档位全部落在区间、加和一致、总分正确")
    return 0


if __name__ == "__main__":
    sys.exit(main())
