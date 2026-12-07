#!/usr/bin/env python3
"""Convert a grading report Markdown into a landscape A4 PDF using ReportLab.

No browser is involved, so this runs entirely within the workspace-write sandbox
(i.e. it does NOT need full-access approval). Chinese text uses the built-in
CID font STSong-Light.
"""
import re
import sys
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import (ListItem, ListFlowable, Paragraph, SimpleDocTemplate,
                                Spacer, Table, TableStyle)

FONT = "STSong-Light"
pdfmetrics.registerFont(UnicodeCIDFont(FONT))

MARGIN = 12 * mm


def mk_styles():
    title = ParagraphStyle("title", fontName=FONT, fontSize=16, leading=22,
                           alignment=TA_CENTER, spaceAfter=8)
    h2 = ParagraphStyle("h2", fontName=FONT, fontSize=13, leading=18,
                        spaceBefore=10, spaceAfter=6)
    body = ParagraphStyle("body", fontName=FONT, fontSize=10, leading=15,
                          spaceAfter=4, wordWrap="CJK")
    cell = ParagraphStyle("cell", fontName=FONT, fontSize=7.5, leading=10,
                          wordWrap="CJK")
    cellh = ParagraphStyle("cellh", fontName=FONT, fontSize=8, leading=10,
                           wordWrap="CJK", textColor=colors.white)
    return title, h2, body, cell, cellh


def rich(t):
    """Convert markdown **bold** into ReportLab <b>bold</b>."""
    return re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", t)


def is_comment(l):
    return l.strip().startswith("<!--") or l.strip().startswith("-->")


def parse_md(text):
    """Return a list of (kind, content) items. kind in {title,h2,para,table,list}."""
    items = []
    lines = text.splitlines()
    i = 0
    in_comment = False
    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if s.startswith("<!--"):
            in_comment = True
            i += 1
            continue
        if in_comment:
            if s.endswith("-->"):
                in_comment = False
            i += 1
            continue
        if s.startswith("# "):
            items.append(("title", s[2:].strip()))
        elif s.startswith("## "):
            items.append(("h2", s[3:].strip()))
        elif s.startswith("|"):
            tbl = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                row = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                tbl.append(row)
                i += 1
            # drop separator rows (---:)
            tbl = [r for r in tbl if not all(re.fullmatch(r":?-{2,}:?", c.replace(" ", "")) for c in r)]
            items.append(("table", tbl))
            continue
        elif re.match(r"^\d+[\.、]\s*", s):
            lst = []
            while i < len(lines) and re.match(r"^\d+[\.、]\s*", lines[i].strip()):
                item = re.sub(r"^\d+[\.、]\s*", "", lines[i].strip())
                lst.append(item)
                i += 1
            items.append(("list", lst))
            continue
        elif s and s.startswith("**") and "：**" in s:
            items.append(("para", s))
        elif s:
            items.append(("para", s))
        i += 1
    return items


def col_widths(rows, usable):
    ncol = max(len(r) for r in rows)
    if ncol <= 3:
        return [usable / ncol] * ncol
    # wide table: give the text-heavy middle/rear columns more room
    weights = [1.0] * ncol
    # for grading detail table (7 cols) hint widths
    if ncol == 7:
        weights = [1.6, 0.7, 0.7, 0.7, 2.6, 2.3, 2.2]
    total = sum(weights)
    return [usable * w / total for w in weights]


def build(items, out):
    title_s, h2_s, body_s, cell_s, cellh_s = mk_styles()
    doc = SimpleDocTemplate(str(out), pagesize=landscape(A4),
                            leftMargin=MARGIN, rightMargin=MARGIN,
                            topMargin=MARGIN, bottomMargin=MARGIN,
                            title="技术报告评分报告")
    usable = doc.width
    flow = []
    for kind, val in items:
        if kind == "title":
            flow.append(Paragraph(val, title_s))
        elif kind == "h2":
            flow.append(Spacer(1, 4))
            flow.append(Paragraph(val, h2_s))
        elif kind == "para":
            flow.append(Paragraph(rich(val), body_s))
        elif kind == "list":
            items_para = [Paragraph(rich(x), body_s) for x in val]
            flow.append(ListFlowable(items_para, bulletType="1", leftIndent=12,
                                     bulletFontName=FONT, bulletFontSize=9))
        elif kind == "table":
            rows = val
            if not rows:
                continue
            widths = col_widths(rows, usable)
            data = []
            for ri, r in enumerate(rows):
                cells = []
                for c in r:
                    sty = cellh_s if ri == 0 else cell_s
                    cells.append(Paragraph(rich(c), sty))
                cells += [""] * (len(widths) - len(cells))
                data.append(cells)
            t = Table(data, colWidths=widths, repeatRows=1)
            t.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#4a4a4a")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f2f2")]),
            ]))
            flow.append(t)
            flow.append(Spacer(1, 6))
    doc.build(flow)
    print(f"wrote {out}")


def main():
    if len(sys.argv) < 3:
        raise SystemExit("usage: md_to_pdf_rl.py <input.md> -o <out.pdf>")
    src = Path(sys.argv[1])
    out = Path(sys.argv[sys.argv.index("-o") + 1])
    out.parent.mkdir(parents=True, exist_ok=True)
    items = parse_md(src.read_text(encoding="utf-8"))
    build(items, out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
