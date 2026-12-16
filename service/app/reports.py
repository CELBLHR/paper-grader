# -*- coding: utf-8 -*-
"""报告取件：在线渲染、单篇下载、整批打包、汇总表导出。

原则：**路径只从数据库 / 固定约定推导，绝不接受用户输入拼路径**（防路径穿越）。
"""

import csv
import io
import re
import zipfile
from pathlib import Path

import paths

from . import pipeline

_BAD = re.compile(r'[\\/:*?"<>|\r\n\t]')


def safe_name(s: str) -> str:
    return _BAD.sub("_", (s or "").strip())[:80] or "unnamed"


def pdf_path(bid: str, code: str) -> Path:
    """服务侧生成的 PDF（在 service-work 里，固定命名）。"""
    return paths.SERVICE_WORK / bid / code / f"{code}.评分报告.pdf"


def md_path_of(team) -> Path | None:
    """agent 归档里的 report.md（存在 result_json 里）。

    注意：result_json 里存的是**当年的绝对路径**。目录搬过家（03_产物 → data/products），
    所以必须过一遍 paths.resolve() 做重定位，否则老批次会显示"没有报告"。
    """
    import json
    try:
        res = json.loads(team["result_json"] or "{}")
    except Exception:  # noqa: BLE001
        return None
    p = res.get("report_path")
    return paths.resolve(p) if p else None


def run_dir_of(team) -> Path | None:
    import json
    try:
        res = json.loads(team["result_json"] or "{}")
    except Exception:  # noqa: BLE001
        return None
    p = res.get("run_dir")
    return paths.resolve(p) if p else None


def md_to_html(md_text: str) -> str:
    """报告 Markdown → HTML。报告大量用表格，必须开 tables 扩展。"""
    import markdown
    return markdown.markdown(
        md_text,
        extensions=["tables", "fenced_code", "sane_lists", "nl2br"],
        output_format="html5")


# ── 报告表头（人类可读版）────────────────────────────────────────────────
# agent 的输出契约是「七节 ##」，标题/单位/总分都塞在**末行的 META** 里（给机器读）。
# 于是下载到的 PDF 没有任何标题和队伍信息——这不是 agent 的错，是展示层没把它还原出来。
# 这里在渲染时补一个表头；**一旦 md 自己带了 `# ` 标题就不再补**（避免将来重复）。
_META_RE = re.compile(r"^META\|", re.M)


def parse_meta(md_text: str) -> dict:
    """解析末行的 META 行：META|title=…|school=…|total=…"""
    for line in reversed(md_text.strip().splitlines()):
        s = line.strip()
        if s.startswith("META|"):
            out = {}
            for part in s.split("|")[1:]:
                if "=" in part:
                    k, v = part.split("=", 1)
                    out[k.strip()] = v.strip()
            return out
    return {}


def strip_meta(md_text: str) -> str:
    """去掉 META 行（只在渲染给人看时用，磁盘上的 md 不动）。"""
    return "\n".join(l for l in md_text.splitlines() if not l.strip().startswith("META|")).strip()


def _fmt_num(v) -> str:
    """66.0 → 66；66.5 保持 66.5。"""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    return f"{f:g}"


def build_header(*, code: str = "", school: str = "", title: str = "",
                 total=None, date: str = "", reviewer: str = "",
                 reviewed_at: str = "") -> str:
    """生成人类可读表头。学校优先用台账（名单为准），META 里的作为补充。"""
    bits = []
    if code:
        bits.append(f"**队号**：{code}")
    if school:
        bits.append(f"**参赛单位**：{school}")
    if title:
        bits.append(f"**作品名称**：{title}")
    if total is not None and str(total) != "":
        bits.append(f"**总分**：{_fmt_num(total)}")
    if date:
        bits.append(f"**评分日期**：{date}")
    if reviewer or reviewed_at:
        who = " ".join(x for x in (reviewer, (reviewed_at or "")[:10]) if x)
        bits.append(f"**人工复核**：{who}")
    body = "　".join(bits)
    return f"# 《技术报告》评分报告\n\n{body}\n\n" if body else "# 《技术报告》评分报告\n\n"


def md_for_human(md_text: str, *, code: str = "", school: str = "",
                 total=None, date: str = "", reviewer: str = "",
                 reviewed_at: str = "") -> str:
    """产出「给人看」的报告 Markdown：补表头 + 去掉 META 行。

    幂等：md 里已经有 `# ` 一级标题时不再补（将来 agent 自己加标题也不会重复）。
    """
    meta = parse_meta(md_text)
    body = strip_meta(md_text)
    has_title = any(l.startswith("# ") for l in body.splitlines())
    if has_title:
        return body
    header = build_header(code=code, school=school or meta.get("school", ""),
                          title=meta.get("title", ""),
                          total=total if total is not None else meta.get("total"),
                          date=date, reviewer=reviewer, reviewed_at=reviewed_at)
    return header + body


def best_md(bid: str, code: str, team) -> Path | None:
    """优先 agent 归档的 report.md；没有再退回 PDF 同目录的 md。"""
    p = md_path_of(team)
    if p and p.exists():
        return p
    alt = pdf_path(bid, code).with_suffix(".md")
    return alt if alt.exists() else None


# ── 汇总表 ──────────────────────────────────────────────────────────────
COLUMNS = ["队号", "学校", "状态", "总分", "校验", "字体", "步数", "token", "费用(USD)", "报告"]


def summary_rows(bid: str, teams) -> list:
    rows = []
    for t in teams:
        has_pdf = pdf_path(bid, t["code"]).exists()
        rows.append({
            "队号": t["code"],
            "学校": t["school"] or "",
            "状态": t["status"],
            "总分": t["total"] if t["total"] is not None else "",
            "校验": t["verify"] or "",
            "字体": t["font_status"] or "",
            "步数": t["steps"] if t["steps"] is not None else "",
            "token": t["tokens"] or "",
            "费用(USD)": round(t["usd"], 4) if t["usd"] else "",
            "报告": "有" if has_pdf else "无",
        })
    return rows


def rows_to_csv_bytes(rows) -> bytes:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNS)
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")      # 带 BOM，Excel 直接打开不乱码


def rows_to_xlsx_bytes(rows, title="汇总") -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = title
    ws.append(COLUMNS)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="4472C4")
        c.alignment = Alignment(horizontal="center")
    for r in rows:
        ws.append([r[c] for c in COLUMNS])
    widths = [8, 24, 10, 8, 8, 8, 8, 10, 12, 8]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = w
    ws.freeze_panes = "A2"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ── 整批打包 ────────────────────────────────────────────────────────────
def batch_zip_bytes(bid: str, teams) -> bytes:
    """把本批所有 PDF + 汇总 CSV 打成一个 zip。没有 PDF 的队伍跳过并在 CSV 里标注。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for t in teams:
            p = pdf_path(bid, t["code"])
            if p.exists():
                z.write(p, f"{safe_name(t['code'] + '_' + (t['school'] or ''))}_评分报告.pdf")
        z.writestr("汇总表.csv", rows_to_csv_bytes(summary_rows(bid, teams)))
    return buf.getvalue()


def verify_report_available(bid: str, code: str, team) -> dict:
    """给详情页用：报告存在性与路径。"""
    pdf = pdf_path(bid, code)
    md = best_md(bid, code, team)
    return {"pdf": pdf if pdf.exists() else None,
            "md": md,
            "run_dir": run_dir_of(team)}
