# -*- coding: utf-8 -*-
"""从 DOCX 直接提取「正文 + 有序图片」，不依赖 LibreOffice / Word。

对比过三条路：
  - 转 PDF（LibreOffice）：版式最真，但要装几百 MB 的转换器，太重；
  - docx2pdf / mammoth：前者要 Windows 上的 Word COM，后者还要浏览器渲染；
  - **本方案（旧版 skill 的路线）**：python-docx 直接读 OOXML，文字 + 图片各取一份。
    依赖只有 python-docx + Pillow，服务器上零额外组件。

在旧版基础上补了三件事（旧版只是从 rels 里把图一股脑导出来，图和正文对不上）：
  1. 按**文档顺序**遍历，图片带的顺序就是文中顺序；
  2. 每张图记录**所属章节**（最近的标题段）；
  3. 每张图尝试配一个**图题**（段落后 3 段内出现的「图N/表N」）。

已知限制：docx 没有稳定页码，所以引用锚点是「章节 + 图号」，不是「第 N 页」。
"""

import hashlib
import io
import re
import sys

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

# 「一、」「1.」「2.2」「第X章」这类标题行
HEADING_RE = re.compile(r"^\s*(?:[一二三四五六七八九十]+[、.．]|第[一二三四五六七八九十]+[章节]|\d+(?:\.\d+)*[.．、\s])")
CAPTION_RE = re.compile(r"^\s*(图|表)\s*(\d+)")
TABLE_CAPTION_RE = re.compile(r"^\s*表\s*(\d+)")


def _iter_blocks(doc):
    """按文档顺序产出段落与表格（顶层）。"""
    for child in doc.element.body.iterchildren():
        if child.tag == qn("w:p"):
            yield Paragraph(child, doc)
        elif child.tag == qn("w:tbl"):
            yield Table(child, doc)


def _embed_ids(paragraph):
    ids = []
    for blip in paragraph._p.iter(qn("a:blip")):
        rid = blip.get(qn("r:embed"))
        if rid:
            ids.append(rid)
    return ids


def read_docx(path, max_images=40, min_px=120, max_side=4000, quality=80):
    """返回 (text, images, why)。

    images: [{"label", "section", "caption", "bytes", "w", "h"}]，已按文中顺序编号。
    """
    from PIL import Image

    try:
        doc = Document(str(path))
    except Exception as e:  # noqa: BLE001  损坏的 docx（如引用了不存在的部件）
        raise RuntimeError(f"docx 无法解析（文件可能损坏，请补交 PDF）: {type(e).__name__}: {e}") from e
    lines = []
    section = ""
    raw = []          # 先存位置，稍后补图题
    seen = set()

    for blk in _iter_blocks(doc):
        if isinstance(blk, Table):
            for row in blk.rows:
                cells = [c.text.strip().replace("\n", " ") for c in row.cells]
                if any(cells):
                    lines.append(" | ".join(cells))
            continue

        text = blk.text.strip()
        if text:
            lines.append(text)
            if len(text) < 40 and HEADING_RE.match(text):
                section = text

        for rid in _embed_ids(blk):
            try:
                part = doc.part.related_parts[rid]
                blob = part.blob
            except Exception:      # noqa: BLE001  关系指向不存在的部件（损坏的 docx）
                continue
            key = hashlib.sha1(blob).hexdigest()
            if key in seen:            # 同一张图在文中重复出现（如页眉 logo）只留一次
                continue
            seen.add(key)
            try:
                img = Image.open(io.BytesIO(blob))
                img.load()
            except Exception:          # noqa: BLE001  不是图片或已损坏
                continue
            w, h = img.size
            if min(w, h) < min_px:     # 过滤图标、小公式图
                continue
            scale = min(1.0, max_side / max(w, h))
            if scale < 1.0:
                img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
                w, h = img.size
            buf = io.BytesIO()
            img.convert("RGB").save(buf, format="JPEG", quality=quality, optimize=True)
            raw.append({"pos": len(lines), "section": section or "（未标章节）",
                        "bytes": buf.getvalue(), "w": w, "h": h})

    # 补图题：从图片所在位置往后找 3 段内的「图N」
    for idx, it in enumerate(raw, start=1):
        caption = ""
        for probe in lines[it["pos"]: it["pos"] + 3]:
            if CAPTION_RE.match(probe):
                caption = probe[:40]
                break
        it["caption"] = caption
        it["label"] = f"{it['section']} 图{idx}" + (f"（{caption}）" if caption else "")

    # 超量时保留前 max_images 张（正文顺序即重要度）
    total = len(raw)
    images = raw[:max_images]
    why = (f"docx 直接抽取：正文 {sum(len(x) for x in lines)} 字、"
           f"图片 {total} 张" + (f"（取前 {len(images)} 张）" if total > len(images) else "")
           + "；图片已标注所属章节与图题，无页码")
    return "\n".join(lines), images, why, total


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("usage: docx_reader.py <docx>")
    text, imgs, why, total = read_docx(sys.argv[1])
    print(why)
    print(f"需要 {total} 张，抽取 {len(imgs)} 张")
    for it in imgs:
        print(f"  {it['label']:<48} {it['w']}x{it['h']}  {len(it['bytes']) // 1024} KB")
