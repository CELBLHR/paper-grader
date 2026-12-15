# -*- coding: utf-8 -*-
"""造几个「干净」的演示包：只装真实主报告 + 配套名单表，不含任何刻意伪造的脏数据。

每个包是：
    <输出>/<包名>.zip      目录形态与主办方交付一致：线上答辩3组/<队名>/<主报告>
    <输出>/<包名>.csv      名单表：队号,学校,组别
另出一份 <输出>/演示包索引.xlsx 与 .md，说明每个包演示什么。

用法：
    python tools/make_demo_packs.py            # 默认写到 data/deliveries/演示包
    python tools/make_demo_packs.py --out D:\\demo
"""
import argparse
import csv
import json
import sys
import zipfile
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE))
import app  # noqa: E402,F401  （导入 app 会把 config/ 加入 sys.path）
import paths  # noqa: E402

GROUP = "线上答辩3组"

# 每个包：互不重复的单赛道小队，控制在 5 MB 内（演示机带宽有限）
PACKS = [
    {
        "id": "P1",
        "title": "P1_最小闭环",
        "track": "B",
        "codes": ["B011"],
        "purpose": "最快看完一条完整链路：上传→识别→确认→出分→下载报告",
        "minutes": "约 3–5 分钟（1 篇）",
    },
    {
        "id": "P2",
        "title": "P2_docx解析",
        "track": "B",
        "codes": ["B010", "B017"],
        "purpose": "两队都是 Word 稿：演示 docx 转 PDF、图片抽取与版面检查",
        "minutes": "约 6–8 分钟（2 篇）",
    },
    {
        "id": "P3",
        "title": "P3_档位对比",
        "track": "E",
        "codes": ["E014", "E002"],
        "purpose": "一份偏弱、一份较强：对比档位判定与扣分理由是否说得清",
        "minutes": "约 6–8 分钟（2 篇）",
    },
    {
        "id": "P4",
        "title": "P4_看板导出",
        "track": "E",
        "codes": ["E006", "E010", "E022", "E009"],
        "purpose": "四队成绩集中：演示看板、筛选、单篇下载、整批打包与汇总表导出",
        "minutes": "约 12–15 分钟（4 篇）",
    },
    {
        "id": "P5",
        "title": "P5_大批量15队",
        "track": "D",
        "codes": ["D019", "D021", "D016", "D010", "D005",
                  "D017", "D022", "D015", "D004", "D001",
                  "D003", "D008", "D018", "D009", "D013"],
        "purpose": "压测与观感：15 篇连跑，看进度条一格一格走、并发与总耗时；含 7 份 Word 稿",
        "minutes": "约 12–18 分钟（15 篇，并发 4–6）",
    },
]


def load_baseline() -> dict:
    rows = {}
    for line in paths.BASELINE_MANIFEST.read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            rows[r["team"][:4]] = r
    return rows


def build_pack(pack: dict, base: dict, out_dir: Path) -> dict:
    zip_path = out_dir / f"{pack['title']}.zip"
    csv_path = out_dir / f"{pack['title']}.csv"
    entries = []
    roster = []
    for code in pack["codes"]:
        r = base.get(code)
        if not r:
            raise KeyError(f"名单里没有 {code}")
        src = paths.resolve(r["report_path"])
        if not src.exists():
            raise FileNotFoundError(f"{code} 的主报告不存在：{src}")
        team_dir = r["team"]                      # 形如 C001北方工业大学
        arc = f"{GROUP}/{team_dir}/{src.name}"
        entries.append((src, arc))
        roster.append({
            "队号": code,
            "学校": r.get("school_rec") or team_dir[4:],
            "组别": GROUP,
        })

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for src, arc in entries:
            z.write(src, arc)

    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["队号", "学校", "组别"])
        w.writeheader()
        w.writerows(roster)

    total = sum(s.stat().st_size for s, _ in entries)
    return {
        "id": pack["id"],
        "title": pack["title"],
        "track": pack["track"],
        "zip": zip_path,
        "csv": csv_path,
        "teams": len(entries),
        "zip_mb": zip_path.stat().st_size / 2 ** 20,
        "raw_mb": total / 2 ** 20,
        "roster": roster,
        "purpose": pack["purpose"],
        "minutes": pack["minutes"],
        "rows": [
            {
                "队号": code,
                "学校": next(x["学校"] for x in roster if x["队号"] == code),
                "报告": base[code]["main_candidate"],
                "类型": base[code].get("report_type"),
                "历史自动分": base[code].get("total"),
                "题目": base[code].get("title"),
            }
            for code in pack["codes"]
        ],
    }


def write_index(results: list, out_dir: Path) -> None:
    # Markdown
    lines = ["# 演示包说明", "",
             "每个包都是真实报告，只装了主报告，没有伪造任何脏数据。",
             "上传后先看识别与对账，再决定批改哪些队。", "",
             "## 怎么演（建议顺序）", "",
             "1. **P1 最小闭环**：上传包 + 名单 → 看识别结果 → 确认 → 开批改 → 出报告 → 下载 PDF。",
             "   全程 3–5 分钟，先把「这条链路是通的」讲清楚。",
             "2. **P2 docx**：说明很多队交的是 Word，系统会先转 PDF 再检查版面与图片。",
             "3. **P3 档位对比**：把 64 分和 85 分两份放在一起，讲「为什么差 20 分」——档位、",
             "   硬性扣分、证据是否充分。",
             "4. **P4 看板**：四队跑完后演示看板、筛选、单篇下载、整包下载、汇总表导出。",
             "",
             "> 每批上传时赛道选对（P1/P2 是 B，P3/P4 是 E）。",
             "> 不批改也能演示：上传 → 识别 → 确认 这三步不花钱，只有「开始批改」才调模型。",
             "",
             "## 两个要说在前面的事实", "",
             "- **分数会小幅波动**：同一篇重复批改通常差 ±4 分，属正常（模型判定有随机性）。",
             "  表里「历史自动分」是上一次的运行结果，只用来预判档位，不要当标准答案。",
             "- **识别置信度**：P1 的 B011 是中等置信、P4 的 E022 是低置信——因为文件名不规范",
             "  （不是「技术报告」）。这正好可以演示「系统会提示低置信度、由人最终确认」。", ""]
    for r in results:
        lines += [
            f"## {r['title']}（{r['track']} 赛道 · {r['teams']} 队 · {r['zip_mb']:.2f} MB）",
            "",
            f"- **演示重点**：{r['purpose']}",
            f"- **预计耗时**：{r['minutes']}",
            f"- **上传**：`{r['zip'].name}` ｜ **名单**：`{r['csv'].name}` ｜ 赛道选 `{r['track']}`",
            "",
            "| 队号 | 学校 | 报告类型 | 历史自动分 | 题目 |",
            "|---|---|---|---:|---|",
        ]
        for row in r["rows"]:
            lines.append(f"| {row['队号']} | {row['学校']} | {row['类型']} | "
                         f"{row['历史自动分']} | {str(row['题目'])[:30]} |")
        lines.append("")
    (out_dir / "演示包说明.md").write_text("\n".join(lines), encoding="utf-8")

    # xlsx
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
    except ImportError:
        print("  （未装 openpyxl，跳过 xlsx 索引）")
        return

    wb = Workbook()
    ws = wb.active
    ws.title = "包一览"
    head = ["包名", "赛道", "队数", "包大小(MB)", "演示重点", "预计耗时", "上传文件", "名单文件"]
    ws.append(head)
    for c in range(1, len(head) + 1):
        cell = ws.cell(row=1, column=c)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="4472C4")
        cell.alignment = Alignment(horizontal="center", vertical="center")
    for r in results:
        ws.append([r["title"], r["track"], r["teams"], round(r["zip_mb"], 2),
                   r["purpose"], r["minutes"], r["zip"].name, r["csv"].name])
    widths = [18, 6, 6, 12, 52, 20, 26, 22]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[chr(64 + i)].width = w
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=(cell.column == 5))

    ws2 = wb.create_sheet("队伍明细")
    head2 = ["包名", "队号", "学校", "报告类型", "历史自动分", "题目"]
    ws2.append(head2)
    for c in range(1, len(head2) + 1):
        cell = ws2.cell(row=1, column=c)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="4472C4")
    for r in results:
        for row in r["rows"]:
            ws2.append([r["title"], row["队号"], row["学校"], row["类型"],
                        row["历史自动分"], row["题目"]])
    for i, w in enumerate([18, 8, 26, 10, 12, 52], 1):
        ws2.column_dimensions[chr(64 + i)].width = w

    wb.save(out_dir / "演示包索引.xlsx")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    if not paths.BASELINE_MANIFEST.exists():
        print("跳过：缺少私有名单 data/inputs/第三批/baseline/batch_manifest.jsonl\n"
              "      这个工具从真实材料里挑队造演示包，公开仓库不含该名单。")
        return 0

    out_dir = Path(args.out) if args.out else (paths.DELIVERY / "演示包")
    out_dir.mkdir(parents=True, exist_ok=True)

    base = load_baseline()
    results = [build_pack(p, base, out_dir) for p in PACKS]
    write_index(results, out_dir)

    print(f"  输出目录：{out_dir}")
    print()
    print("  包名                  赛道  队数   包大小   名单")
    for r in results:
        print(f"  {r['title']:20} {r['track']:4} {r['teams']:3}  "
              f"{r['zip_mb']:6.2f} MB  {r['csv'].name}")
    print()
    print("  已生成：演示包索引.xlsx、演示包说明.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
