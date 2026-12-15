# -*- coding: utf-8 -*-
"""check：字体字号（D1 的子项之一）。

设计要点（来自实测，不是拍脑袋）：
  1. **只提供观察，不替模型下判断**：输出里带原始字体名与字号，让模型能复核；
  2. **三态**：pass / fail / unknown。读不出字体名（如 CIDFont+F3）一律 unknown，
     绝不因为"读不懂"就判 fail —— 那是误扣的最大来源；
  3. **只统计正文区**（10–16pt），否则会被封面 58pt 大字带偏（D004 就踩过）；
  4. **覆盖率阈值 60%**：正文混排字体太多时不下结论；
  5. PDF 用 ±0.5pt 容差（实测 13.9 / 14.0 / 14.1 都是四号）；DOCX 精确到半磅，不需容差。

PDF 的字体名有 290 种（FangSong / FangSong_GB2312 / 仿宋 是同一个字体），必须走别名表。
DOCX 直接读 w:rFonts/@w:eastAsia，比 PDF 准得多。
"""

import collections
import re
from pathlib import Path

DEFAULT_EXPECT = {"family": "仿宋", "size_pt": 14.0}   # 细则默认：正文仿宋四号
EXPECT = DEFAULT_EXPECT                                # 向后兼容别名
MIN_COVERAGE = 0.60
SIZE_TOL = 0.5
# 标称字号的合理区间。超出说明这份 PDF 用了非标准页面或整体缩放，
# 此时"字号"这个量本身不可信 —— 必须返回 unknown，绝不能因此判 fail。
PLAUSIBLE_SIZE = (8.0, 20.0)
BODY_WINDOW = 0.25    # 正文窗口：主体字号 ±25%，用于排除标题大字

ALIAS = {
    "fangsong": "仿宋", "fangsonggb2312": "仿宋", "stfangsong": "仿宋", "仿宋": "仿宋",
    "simsun": "宋体", "songti": "宋体", "stsong": "宋体", "nsimsun": "宋体",
    "宋体": "宋体", "中易宋体": "宋体",
    "simhei": "黑体", "heiti": "黑体", "stheiti": "黑体", "黑体": "黑体",
    "kaiti": "楷体", "kaitigb2312": "楷体", "stkaiti": "楷体", "楷体": "楷体",
    "microsoftyahei": "微软雅黑", "microsoftyaheiui": "微软雅黑", "微软雅黑": "微软雅黑",
    "dengxian": "等线", "等线": "等线",
    "calibri": "Calibri", "arial": "Arial", "timesnewroman": "Times New Roman",
}


def family_of(raw: str):
    """把任意字体名归一到中文族名；未登记返回 None（→ unknown，绝不判 fail）。"""
    if not raw:
        return None
    key = raw.split("+")[-1]                      # 去掉 ABCDEF+ 子集前缀
    key = re.sub(r"[\s_\-]", "", key).lower()
    if key.startswith("cidfont"):
        return None
    return ALIAS.get(key)


def _norm_expect(expect):
    e = dict(DEFAULT_EXPECT)
    if expect:
        if expect.get("family") is not None:
            e["family"] = str(expect["family"])
        if expect.get("size_pt") is not None:
            try:
                e["size_pt"] = float(expect["size_pt"])
            except (TypeError, ValueError):
                pass
        if expect.get("label"):
            e["label"] = str(expect["label"])
    return e


def _verdict(family, size, coverage, expect=None):
    exp = _norm_expect(expect)
    if not (PLAUSIBLE_SIZE[0] <= size <= PLAUSIBLE_SIZE[1]):
        return "unknown", f"标称正文字号 {size}pt 不在合理区间（可能为非标准页面或整体缩放），不判断"
    if coverage < MIN_COVERAGE:
        return "unknown", f"正文主体字体占比仅 {coverage:.0%}，混排过多，不下结论"
    if family is None:
        return "unknown", "字体名无法识别（子集名或 CIDFont）"
    if family != exp["family"]:
        return "fail", f"正文字体为「{family}」，细则要求「{exp['family']}」"
    if abs(size - exp["size_pt"]) > SIZE_TOL:
        label = f"（{exp['label']}）" if exp.get("label") else ""
        return "fail", f"正文字号 {size}pt，细则要求 {exp['size_pt']}pt{label}"
    return "pass", ""


def _pick_body(counter):
    """从 (字体, 字号) × 汉字数 的计数里挑出正文主体。

    做法与样本无关：主体字号 = 汉字数最多的那个字号；只保留 ±25% 窗口内的项，
    这样标题大字（1.5 倍以上）会被自动排除，且不依赖绝对 pt 值。
    """
    if not counter:
        return None, 0, 0
    size_all = collections.Counter()
    for (_, size), n in counter.items():
        size_all[size] += n
    body_size = size_all.most_common(1)[0][0]
    lo, hi = body_size * (1 - BODY_WINDOW), body_size * (1 + BODY_WINDOW)
    in_win = {k: v for k, v in counter.items() if lo <= k[1] <= hi}
    total = sum(in_win.values())
    if not total:
        return None, body_size, 0
    (raw, size), cnt = max(in_win.items(), key=lambda kv: kv[1])
    return raw, size, cnt / total


def _result(family, size, coverage, raw, verdict, reason, expect=None):
    exp = _norm_expect(expect)
    return {
        "id": "font",
        "status": verdict,
        "observed": {"family": family, "raw": raw, "size_pt": round(size, 1),
                     "coverage": round(coverage, 3)},
        "expected": exp,
        "reason": reason,
    }


def check_pdf(path: Path, expect=None):
    import pymupdf

    doc = pymupdf.open(str(path))
    counter = collections.Counter()
    for pg in doc:
        try:
            d = pg.get_text("dict")
        except Exception:  # noqa: BLE001
            continue
        for blk in d.get("blocks", []):
            for line in blk.get("lines", []):
                for span in line.get("spans", []):
                    n = sum(1 for ch in span.get("text", "") if "\u4e00" <= ch <= "\u9fff")
                    if n:
                        counter[(span.get("font", "?"), round(span.get("size", 0), 1))] += n
    doc.close()
    return _from_counter(counter, expect)


def _from_counter(counter, expect=None):
    total_all = sum(counter.values())
    if total_all < 200:
        return _result(None, 0, 0, "?", "unknown",
                       f"正文汉字仅 {total_all} 个，无法统计（可能是扫描件）", expect)
    raw, size, coverage = _pick_body(counter)
    if raw is None:
        return _result(None, size, 0, "?", "unknown", "无法确定正文主体字号", expect)
    fam = family_of(raw)
    verdict, reason = _verdict(fam, size, coverage, expect)
    return _result(fam, size, coverage, raw, verdict, reason, expect)


def check_docx(path: Path, expect=None):
    exp = _norm_expect(expect)
    from docx import Document
    from docx.oxml.ns import qn

    doc = Document(str(path))
    # styles.xml 的默认字体（第三层继承，C015 就卡在这）
    default_font = None
    try:
        dd = doc.styles.element.find(qn("w:docDefaults"))
        if dd is not None:
            rf = dd.find(qn("w:rPrDefault") + "/" + qn("w:rPr") + "/" + qn("w:rFonts"))
            if rf is not None:
                default_font = rf.get(qn("w:eastAsia")) or rf.get(qn("w:ascii"))
    except Exception:  # noqa: BLE001
        pass

    counter = collections.Counter()
    total = 0
    for para in doc.paragraphs:
        style = (para.style.name or "") if para.style is not None else ""
        if any(k in style for k in ("标题", "Heading", "Title")):
            continue
        style_font = None
        try:
            if para.style is not None:
                rpr = para.style.element.rPr
                if rpr is not None and rpr.rFonts is not None:
                    style_font = rpr.rFonts.get(qn("w:eastAsia"))
        except Exception:  # noqa: BLE001
            pass
        for run in para.runs:
            n = sum(1 for ch in run.text if "\u4e00" <= ch <= "\u9fff")
            if not n:
                continue
            raw = None
            rpr = run._element.find(qn("w:rPr"))
            if rpr is not None:
                rf = rpr.find(qn("w:rFonts"))
                if rf is not None:
                    raw = rf.get(qn("w:eastAsia")) or rf.get(qn("w:ascii"))
                sz = rpr.find(qn("w:sz"))
                size = int(sz.get(qn("w:val"))) / 2.0 if sz is not None else exp["size_pt"]
            else:
                size = exp["size_pt"]
            raw = raw or style_font or default_font
            if raw:
                counter[(raw, round(size, 1))] += n
                total += n
    if total < 200:
        return _result(None, 0, 0, "?", "unknown", f"正文汉字仅 {total} 个，无法统计", expect)
    return _from_counter(counter, expect)


def analyze(path, expect=None) -> dict:
    """expect 如 {"family": "宋体", "size_pt": 12.0}；缺省沿用 {"family": "仿宋", "size_pt": 14.0}。"""
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix == ".pdf":
        return check_pdf(p, expect)
    if suffix == ".docx":
        try:
            return check_docx(p, expect)
        except Exception as e:  # noqa: BLE001
            return _result(None, 0, 0, "?", "unknown", f"docx 解析失败：{type(e).__name__}", expect)
    return _result(None, 0, 0, "?", "unknown", f"不支持的格式 {suffix}", expect)


def describe(res: dict) -> str:
    """渲染成给模型看的一行（facts 用）。"""
    st = res["status"]
    o, e = res["observed"], res["expected"]
    if st == "unknown":
        return f"无法核验（{res['reason']}）"
    obs = f"正文实测 {o['family'] or o['raw']} {o['size_pt']}pt（要求 {e['family']} {e['size_pt']}pt），覆盖率 {o['coverage']:.0%}"
    if st == "pass":
        return f"{obs} → 符合"
    return f"{obs} → **不符**：{res['reason']}。D1 档位不得高于「良」，也不得低于「中」"


if __name__ == "__main__":
    import sys

    for arg in sys.argv[1:]:
        r = analyze(arg)
        print(f"{Path(arg).name[:40]:<42} [{r['status']:<7}] {describe(r)}")
