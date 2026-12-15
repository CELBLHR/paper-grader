# -*- coding: utf-8 -*-
"""智能体版批改：一个受限于预算的 agent loop，给单篇论文出评分报告。

设计要点（详见 NEXT_AGENT_VERSION.md）
  · 工具都是确定性的；「猜」不放在工具里，全部由 agent 显式给出
  · 三重闸：max_steps / max_tool_calls / max_tokens
  · 早退：连续 N 步无有效观察 → invalid，不猜分
  · 只有 submit_report 能终止；校验不过允许改 2 次
  · 全程 trace 落 JSONL

用法：
    python agent/grading_agent.py <paper> [--max-steps 100] [--max-tokens 250000]
"""
import argparse
import base64
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _sub in ("core", "single"):
        sys.path.insert(0, str(ROOT / _sub))

import factsheet  # noqa: E402
import config as sg          # noqa: E402  内核：细则/策略加载与渲染、字数口径
import verify_report as vr  # noqa: E402
import check_font  # noqa: E402
from docx_reader import read_docx  # noqa: E402

sys.path.insert(0, str(ROOT.parent / "config"))
import paths  # noqa: E402  （仓库根/config/paths.py：数据目录的唯一来源）

OUT = paths.GRADER_OUT / "agent"
MAX_SIDE = 4000
IMG_TOKENS = 1000


# ──────────────────────────────────────────────────────────────
# 论文上下文：所有确定性抽取都在这里，工具只读它
# ──────────────────────────────────────────────────────────────
class PaperContext:
    def __init__(self, path: Path, max_images: int = 40):
        self.path = Path(path)
        self.suffix = self.path.suffix.lower()
        self.max_images = max_images
        self.max_review = 2          # 同一页/同一图最多发送 2 次，防止重看死循环
        self._seen = {}
        self._text = None
        self._lines = None
        self._structure = None
        self._figures = None
        self._page_cache = {}
        self.images_sent = 0
        self.text_start_offset = 0     # 正文起始行（0-based），由 agent 通过 count_words 决定
        # 本次评审所用细则与从 checks 解析出的动态约束（由 run() 注入）
        self.rubric = None
        self.font_cfg = None
        self.wordcount_cfg = None

    # ---- 文本 ----
    @property
    def text(self) -> str:
        if self._text is None:
            if self.suffix == ".pdf":
                import pymupdf
                doc = pymupdf.open(str(self.path))
                self._text = "\n".join(pg.get_text() or "" for pg in doc)
                doc.close()
            elif self.suffix == ".docx":
                self._text, _, _, _ = read_docx(self.path, max_images=self.max_images)
            elif self.suffix == ".doc":
                raise RuntimeError("不支持二进制 .doc")
            else:
                raise RuntimeError(f"不支持的格式 {self.suffix}")
        return self._text

    @property
    def lines(self):
        if self._lines is None:
            self._lines = self.text.splitlines()
        return self._lines

    # ---- 结构核验 ----
    @property
    def structure(self):
        if self._structure is not None:
            return self._structure
        st = {"format": self.suffix.lstrip("."), "pages": None,
              "chars": {"word_metric": sg.word_count(self.text),
                        "cjk": sg.cjk_count(self.text)}}
        if self.suffix == ".pdf":
            import pymupdf
            doc = pymupdf.open(str(self.path))
            n = doc.page_count
            with_img, textless, total_imgs = [], [], 0
            for i in range(n):                      # i 是 0-based
                cnt = len(doc[i].get_images(full=True))
                if cnt:
                    with_img.append(i + 1)          # 对外一律 1-based
                    total_imgs += cnt
                if len((doc[i].get_text() or "").strip()) < 30:
                    textless.append(i + 1)
            doc.close()
            st.update({"pages": n, "pages_with_images": len(with_img),
                       "pages_textless": len(textless),
                       "scanned_ratio": round(len(textless) / n, 3) if n else 0,
                       "images_embedded": total_imgs,
                       "figure_pages": with_img[:60],
                       "extraction_note": (
                           f"PDF：共 {n} 页，其中 {len(with_img)} 页含位图对象（见 figure_pages），"
                           f"纯矢量图不会被计入。看图请优先看这些页。"
                           if with_img else
                           "PDF：未检出任何位图对象。若正文声称有图，可能是矢量图或扫描件。")})
        else:
            import zipfile
            with zipfile.ZipFile(self.path) as z:
                names = z.namelist()
                media = [n for n in names if n.startswith("word/media/")]
                rels = ""
                if "word/_rels/document.xml.rels" in names:
                    rels = z.read("word/_rels/document.xml.rels").decode("utf-8", "replace")
            st.update({
                "word_media_present": bool(media),
                "media_files": len(media),
                "rels_image_refs": len(re.findall(r'Type="[^"]*image"', rels)),
                "extraction_note": (
                    f"docx：包内 word/media 有 {len(media)} 个文件。" if media else
                    "docx：包结构核验 —— word/media 不存在、document.xml.rels 无图片关系。"
                    "**本文档确实未嵌入任何图片**（不是抽取失败）。"),
            })
        self._structure = st
        return st

    # ---- 图（docx 才有图级通道）----
    @property
    def figures(self):
        if self._figures is None:
            if self.suffix != ".docx":
                self._figures = []
            else:
                _, imgs, _, _ = read_docx(self.path, max_images=self.max_images)
                self._figures = imgs
        return self._figures

    def render_page(self, n: int):
        """按页渲染（仅 pdf）。返回 (bytes, w, h)。"""
        if n in self._page_cache:
            return self._page_cache[n]
        import pymupdf
        from PIL import Image
        doc = pymupdf.open(str(self.path))
        if not (1 <= n <= doc.page_count):
            doc.close()
            raise ValueError(f"页码越界：{n}，共 {doc.page_count} 页")
        page = doc[n - 1]
        rect = page.rect
        zoom = 130 / 72.0
        side = max(rect.width, rect.height) * zoom
        if side > MAX_SIDE:
            zoom *= MAX_SIDE / side
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=80, optimize=True)
        doc.close()
        self._page_cache[n] = (buf.getvalue(), pix.width, pix.height)
        return self._page_cache[n]

    def budget_line(self) -> str:
        return f"[预算] 图 {self.images_sent}/{self.max_images}"

    def seen_count(self, kind: str, key) -> int:
        k = (kind, key)
        self._seen[k] = self._seen.get(k, 0) + 1
        return self._seen[k] - 1

    def seen_peek(self, kind: str, key) -> int:
        return self._seen.get((kind, key), 0)

    def viewed_keys(self, kind: str):
        return {k[1] for k in self._seen if k[0] == kind}

    def coverage_gate(self):
        """交卷前的覆盖率闸：没看过承载证据的图页，不许判"证据不足"。

        实测依据：A006 同一篇论文看 20 页得 86 分、看 11 页得 81 分——
        "看多少页"是最大的人为随机源，必须把它从自由选择变成固定要求。

        关键：目标必须是**可达的**。图页数超过图片上限时，按上限算目标，
        否则会出现"要求看 54 页、但最多只能看 40 页"的不可满足条件
        （实测 D006：60 个图页 / 上限 40，agent 看到 39 页时预算耗尽）。
        返回 None 表示放行，否则返回拒绝理由。
        """
        # 逃生口：图片额度或预算已尽时不能再要求补看，否则死锁
        if self.images_sent >= self.max_images:
            return None
        if getattr(self, "pressure", 0.0) > 0.85:
            return None

        if self.suffix == ".pdf":
            pages = self.structure.get("figure_pages") or []
            if not pages:
                return None
            target = min(len(pages), self.max_images)      # 可达目标
            need = int(target * 0.9 + 0.999)               # 向上取整
            viewed = self.viewed_keys("page")
            got = sum(1 for p in pages if p in viewed)
            if got < need:
                miss = [p for p in pages if p not in viewed]
                return (f"含图页覆盖不足：需查看 {need} 个（共 {len(pages)} 个含图页，"
                        f"本次上限 {self.max_images}），已看 {got} 个。"
                        f"未看：{miss[:12]}{'…' if len(miss) > 12 else ''}。"
                        f"请先查看这些页（可并行请求多页）。")
        else:
            figs = self.figures
            if not figs:
                return None
            target = min(len(figs), self.max_images)
            need = int(target * 0.9 + 0.999)
            viewed = self.viewed_keys("fig")
            got = sum(1 for i in range(len(figs)) if i in viewed)
            if got < need:
                miss = [i + 1 for i in range(len(figs)) if i not in viewed]
                return (f"图片覆盖不足：需查看 {need} 张（共 {len(figs)} 张，"
                        f"本次上限 {self.max_images}），已看 {got} 张。"
                        f"未看：{miss[:12]}{'…' if len(miss) > 12 else ''}。"
                        f"请先用 list_figures/view_figure 查看这些图再交卷。")
        return None


# ──────────────────────────────────────────────────────────────
# 工具实现
# ──────────────────────────────────────────────────────────────
def _numbered(lines, start, end):
    return "\n".join(f"{i + 1}: {lines[i]}" for i in range(start, min(end, len(lines))))


def _font_constraint_text(ctx, status):
    """按细则的字体 check 生成给模型看的档位约束文案（未配置则明说无硬约束）。"""
    fc = getattr(ctx, "font_cfg", None)
    if not fc:
        return "本细则未设字体硬约束"
    if status == "fail":
        bands = (getattr(ctx, "rubric", None) or {}).get("structure", {}).get("bands", [])
        allowed = bands[1:-1] if len(bands) >= 2 else []
        feeds = "、".join(fc.get("feeds") or []) or "相关指标"
        return f"{feeds} 档位必须 ∈ [{', '.join(allowed)}]"
    if status == "unknown":
        return "无约束"
    return "仅字体一项符合，不代表其它格式子项合格"


def tool_inspect(ctx: PaperContext, **kw):
    st = dict(ctx.structure)
    fc = getattr(ctx, "font_cfg", None)
    if fc:
        font = check_font.analyze(ctx.path, expect={"family": fc["family"], "size_pt": fc["size_pt"]})
    else:
        font = check_font.analyze(ctx.path)
    ctx.font_status = font["status"]      # 供归档/服务端复用，避免重复分析
    st["font"] = {
        "status": font["status"],
        "observed": font["observed"],
        "expected": font["expected"],
        "reason": font["reason"],
        "constraint": _font_constraint_text(ctx, font["status"]),
    }
    return json.dumps(st, ensure_ascii=False, indent=1), None


def tool_read_text(ctx: PaperContext, part="full", **kw):
    lines = ctx.lines
    if part == "full":
        return _numbered(lines, 0, len(lines)), None
    m = re.match(r"^(\d+)\s*-\s*(\d+)$", str(part))
    if not m:
        return f"参数错误：part 应为 'full' 或 '起始行-结束行'，收到 {part!r}", None
    a, b = int(m.group(1)), int(m.group(2))
    return _numbered(lines, max(0, a - 1), b), None


def tool_list_figures(ctx: PaperContext, **kw):
    figs = ctx.figures
    if not figs:
        return ("本文档没有可抽取的图片"
                + ("（PDF 不支持图级抽取，请用 view_page 看整页）" if ctx.suffix == ".pdf" else "")), None
    out = [{"id": i + 1, "section": f["section"], "caption": f.get("caption", ""),
            "w": f["w"], "h": f["h"]} for i, f in enumerate(figs)]
    return json.dumps(out, ensure_ascii=False, indent=1), None


def _img_meta(ctx):
    return ctx.budget_line()


def tool_view_figure(ctx: PaperContext, id=1, **kw):
    figs = ctx.figures
    try:
        i = int(id) - 1
        f = figs[i]
    except (IndexError, ValueError, TypeError):
        return f"图序号无效：{id}（共 {len(figs)} 张）", None
    if ctx.images_sent >= ctx.max_images:
        return f"已达图片上限 {ctx.max_images} 张，不能再取图", None
    n = ctx.seen_peek("fig", i)
    if n >= ctx.max_review:
        return (f"图 {id} 已经查看过 {n} 次，不再重复发送。"
                f"请基于已有观察判断；如确实缺证据，请在报告中写「证据不足」。"), None
    ctx.seen_count("fig", i)          # 只有真正发出图片才算"看过"
    ctx.images_sent += 1
    return f"图 {id}（{f['section']}｜{f.get('caption', '无图题')}）（第 {n + 1} 次查看）", f["bytes"]


def tool_view_page(ctx: PaperContext, n=1, **kw):
    n = int(n)
    if ctx.images_sent >= ctx.max_images:
        return f"已达图片上限 {ctx.max_images} 张，不能再取图", None
    k = ctx.seen_peek("page", n)
    if k >= ctx.max_review:
        return (f"第 {n} 页已经查看过 {k} 次，不再重复发送。"
                f"请基于已有观察判断；如确实缺证据，请在报告中写「证据不足」。"), None
    try:
        raw, w, h = ctx.render_page(n)
    except Exception as e:  # noqa: BLE001
        return f"渲染失败：{e}", None
    ctx.seen_count("page", n)         # 只有真正发出图片才算"看过"
    ctx.images_sent += 1
    return f"第 {n} 页（{w}x{h}）（第 {k + 1} 次查看）", raw


def tool_search_text(ctx: PaperContext, pattern="", **kw):
    if not pattern:
        return "参数错误：pattern 不能为空", None
    try:
        rx = re.compile(str(pattern))
    except re.error:
        rx = re.compile(re.escape(str(pattern)))
    hits = []
    for i, ln in enumerate(ctx.lines):
        if rx.search(ln):
            hits.append({"line": i + 1, "text": ln.strip()[:80]})
            if len(hits) >= 40:
                break
    if not hits:
        return f"未命中：{pattern}", None
    return json.dumps(hits, ensure_ascii=False, indent=1), None


def tool_count_words(ctx: PaperContext, start=None, end=None, **kw):
    lines = ctx.lines
    if start is None and end is None:
        seg = ctx.text
        scope = "全文（含目录/参考文献/附件）"
    else:
        a = max(1, int(start or 1))
        b = min(len(lines), int(end or len(lines)))
        if a > b:
            return f"参数错误：start={a} 大于 end={b}", None
        seg = "\n".join(lines[a - 1:b])
        scope = f"第 {a}–{b} 行"
    wc = sg.word_count(seg)
    out = {"scope": scope, "count": wc, "metric": "Word 口径"}
    cfg = getattr(ctx, "wordcount_cfg", None)
    if cfg is not None:
        out["verdict"] = factsheet.word_verdict(wc, check=cfg)
    return json.dumps(out, ensure_ascii=False, indent=1), None


def tool_submit_report(ctx: PaperContext, markdown="", **kw):
    if not markdown or len(markdown) < 200:
        return "报告太短，疑似未写完。请输出完整七节。", None
    errs = []
    if "META|" not in markdown:
        errs.append("缺少末行 META|title=..|school=..|total=..")
    for sec in ("一、", "二、", "三、", "四、", "五、", "六、", "七、"):
        if f"## {sec}" not in markdown:
            errs.append(f"缺少章节：{sec}")

    # 覆盖率闸：必须在格式校验之前——否则模型会用一份形式完整、证据残缺的报告过闸
    gate = ctx.coverage_gate()
    if gate:
        return f"提交被拒：\n- {gate}", None

    if errs:
        return "提交被拒：\n- " + "\n- ".join(errs), None
    ctx.submitted = markdown
    return "已接收，进入硬校验。", None


TOOLS = {
    "inspect_document": tool_inspect,
    "read_text": tool_read_text,
    "list_figures": tool_list_figures,
    "view_figure": tool_view_figure,
    "view_page": tool_view_page,
    "search_text": tool_search_text,
    "count_words": tool_count_words,
    "submit_report": tool_submit_report,
}

SPECS = [
    {"type": "function", "function": {
        "name": "inspect_document",
        "description": "核验文档结构事实：格式、页数、字数、图像对象数、扫描页比例、是否含 word/media、字体核验结论。必须先调它。",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "read_text",
        "description": "读取带行号的正文文本。part='full' 读全文，或 '起始行-结束行'（如 '40-120'）。行号与 count_words 的坐标系一致。",
        "parameters": {"type": "object", "properties": {
            "part": {"type": "string", "description": "full 或 a-b"}},
            "required": ["part"]}}},
    {"type": "function", "function": {
        "name": "list_figures",
        "description": "列出可抽取的图片清单（仅 docx 有）。返回序号、所属章节、图题、尺寸。",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "view_figure",
        "description": "查看某张抽取出的图片原图（仅 docx）。用 list_figures 返回的 id。",
        "parameters": {"type": "object", "properties": {
            "id": {"type": "integer"}}, "required": ["id"]}}},
    {"type": "function", "function": {
        "name": "view_page",
        "description": "渲染并查看整页（仅 pdf）。用于看版式、图题、编号。",
        "parameters": {"type": "object", "properties": {
            "n": {"type": "integer", "description": "页码，从 1 开始"}}, "required": ["n"]}}},
    {"type": "function", "function": {
        "name": "search_text",
        "description": "在全文里搜索（支持正则），返回命中行号与上下文。用于定位章节、图号、参考文献。",
        "parameters": {"type": "object", "properties": {
            "pattern": {"type": "string"}}, "required": ["pattern"]}}},
    {"type": "function", "function": {
        "name": "count_words",
        "description": "按 Word 口径数字数。不传参数=全文；传 start/end=指定行区间。行号与 read_text 一致。",
        "parameters": {"type": "object", "properties": {
            "start": {"type": "integer"}, "end": {"type": "integer"}}}}},
    {"type": "function", "function": {
        "name": "submit_report",
        "description": "提交最终评分报告（七节 + 末行 META）。这是唯一的终止方式。",
        "parameters": {"type": "object", "properties": {
            "markdown": {"type": "string"}}, "required": ["markdown"]}}},
]


# ──────────────────────────────────────────────────────────────
# 系统提示词
# ──────────────────────────────────────────────────────────────
def build_system_prompt(r, p) -> str:
    st = r["structure"]
    band_names = st["bands"]
    codes = [i["code"] for i in st["indicators"]]
    code_list = "、".join(codes)
    group_codes = "/".join(g["code"] for g in st["groups"])
    total = r["total"]
    integer_only = bool(st.get("score_integer"))
    font_cfg = sg.get_font_check(r)
    wc_cfg = sg.get_wordcount_check(r)

    # 字体约束句：仅在细则配置了字体 check 时才写
    if font_cfg and font_cfg.get("feeds"):
        allowed = band_names[1:-1] if len(band_names) >= 2 else []
        feeds_txt = "、".join(font_cfg["feeds"])
        allowed_txt = "、".join(f"「{b}」" for b in allowed)
        font_clause = (f"特别地：`inspect_document().font.status == \"fail\"` 时，"
                       f"{feeds_txt} 档位只能取 {allowed_txt}。")
    else:
        font_clause = ""

    if integer_only:
        score_clause = (f"所有分数必须是**整数**，且落在所报档位的区间内；"
                        f"一级指标 = 下属二级之和；总分 ≤ {total}。")
    else:
        score_clause = (f"分数必须落在所报档位的区间内；"
                        f"一级指标 = 下属二级之和；总分 ≤ {total}。")

    if wc_cfg:
        op = wc_cfg.get("op", ">=")
        kind = "不少于" if op in (">=", ">") else ("不超过" if op in ("<=", "<") else op)
        wc_line = (f"- 判断「正文{kind} {wc_cfg['value']} 字」：先 `count_words()` 看全文，"
                   f"再用 `search_text` 找到「一、/引言」与「参考文献」所在行，"
                   f"然后 `count_words(start=, end=)` 数真正的正文。两者都写进依据。")
    else:
        wc_line = "- 本细则未设字数硬门槛；可用 `count_words()` 报告字数，但不得仅凭字数扣分。"

    title = (f"你是「{r.get('event', '')}」{r.get('track', '')}"
             f"《{r.get('doc_type', '技术报告')}》评审智能体。给你一份论文，产出一份可审计的评分报告。")

    return f"""{title}

## 硬性约束（违反即失败）
1. **无图 / 字数 / 字体**这三类结论必须来自工具，不得凭印象判断。
2. 工具结论与你的观察冲突时，**以工具为准**。{font_clause}
3. `inspect_document()` 里的 `extraction_note` 会明确区分「文档确实没有图」与「抽取不到图」。前者是材料缺陷（按细则扣分），后者不得据此扣分。
4. 引用必须指向真实章节/图号/数据；找不到写「证据不足」或「报告未体现」，**不得虚构**。
5. {score_clause}
6. 只能通过 `submit_report` 结束，不得用普通回复交卷。

## 定档决策顺序（必须严格遵守，不许跳步）
对**每一个**二级指标，按下面三步走：

1. **先定档位**：只问一个问题——该档位的「充分条件」是否由**核心证据**满足？
   - 核心证据齐备 → 档位已定，进入第 2 步（**不得因次要缺失降档**）
   - 核心证据缺失或明显不满足 → 降到下一档，并在扣分点开头写「**核心证据缺失：**<缺的是哪一项>」
2. **再定档内位置**：次要证据缺失**只在本档内**扣分（例：优档 10 分扣到 9 分），绝不跨档。
   - 若你在依据里把某项标为 secondary，它就**只能**造成档内扣减，**不能**成为降档理由。
3. **自检**：降档前反问自己——「我能写出一句『核心证据缺失：…』吗？」
   写不出来，就说明这是次要缺失，档位不许动。

同一件缺陷只能扣一次，不得在不同指标重复计扣。

## 判分框架
{sg.render_policy(p)}

## 评分细则
{sg.render_rubric(r)}

## 工具使用建议
- 先 `inspect_document()`**一次**，它已经告诉你结构事实与字体结论。它没有副作用，重复调用只会浪费步数。
- 文本用 `read_text('full')` 一次读完（很长可分段）。
- **需要看多页/多图时，一次发出多个调用（可并行）**，不要一步只取一页——每多一个来回就多付一次全量上下文的钱。
  例如同时调用 `view_page(3)`、`view_page(5)`、`view_page(7)`；最多一次取 4–6 张。
- **看图要覆盖 `inspect_document()` 返回的 `figure_pages`（含图页清单）**。这些页是正文所有位图所在，
  判断需要看图核验的指标的图证时必须实际查看，不能因为没看就说"报告未体现"。
  一次可并行请求多页，但**不要把含图页跳过**。
- 若要判「证据不足」，前提是你**确实看过**承载该证据的页；否则只能继续查找，不得直接下结论。
{wc_line}
- 每步都会回显 `[预算]`，注意别超出图片上限。**看到 40 页以上就该收口交卷**，不要无限看图。
- **同一页/同一张图最多看两次**（超出会被拒绝发送）。所以每次看完请在回复里写一句要点
  （例：「p14 偏差色谱：辐面绿 ±0.5mm，边缘黄红」），后续图片会从上下文移除，你的文字笔记是唯一凭据。

## 输出契约
报告必须是 Markdown，**总长度控制在 3500 字以内**（实测旧版中位 3100 字；写成 6000 字属于不合格）。
包含以下七节：

## 一、二级指标评分明细表
表头固定：| 二级指标 | 满分 | 得分 | 档位 | 核心依据 | 主要扣分点 | 改进建议 |
{code_list} 各一行。
**核心依据 / 主要扣分点 / 改进建议 三列各 ≤50 字**（超出必须压缩；这是硬要求，不是建议）。
核心依据写"章节号/图号 + 关键数据"，不要复述全文。

## 二、分数汇总
表头固定：| 一级指标 | 满分 | 得分 |，{group_codes} 各一行，再加一行 | **总分** | **{total}** | xx |

## 三、主要优点(≤5)   ## 四、关键扣分点(≤5)   ## 五、改进建议(≤5)
每节最多 5 条，每条 ≤60 字。

## 六、总体评价(简洁)   ## 七、最终结论(含总分)
各 ≤150 字。

末行固定：META|title=<作品名称>|school=<参赛单位>|total=<总分>
"""


def build_user_prompt(ctx: PaperContext) -> str:
    return (f"请批改这份论文：{ctx.path.name}\n"
            f"（文件路径已由系统绑定，你不需要也不能自己去找文件。）\n"
            f"先从 inspect_document() 开始。")


# ──────────────────────────────────────────────────────────────
# API
# ──────────────────────────────────────────────────────────────
def api_call(cfg, messages, tools=None, max_tokens=20000, timeout=120):
    payload = {"model": cfg["DEEPSEEK_MODEL"], "messages": messages,
               "temperature": 0.2, "max_tokens": max_tokens}
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    req = urllib.request.Request(
        cfg["DEEPSEEK_BASE_URL"].rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {cfg['DEEPSEEK_API_KEY']}",
                 "Content-Type": "application/json"},
        method="POST")
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r), time.time() - t0


# ──────────────────────────────────────────────────────────────
# 主循环
# ──────────────────────────────────────────────────────────────
def _drop_old_images(messages, keep_last=2):
    """把较早的图片消息替换成文字占位，避免每步重发全部历史图片。"""
    img_idx = [i for i, m in enumerate(messages)
               if isinstance(m.get("content"), list)
               and any(b.get("type") == "image_url" for b in m["content"])]
    for i in img_idx[:-keep_last] if keep_last else img_idx:
        m = messages[i]
        n = sum(1 for b in m["content"] if b.get("type") == "image_url")
        m["content"] = [{"type": "text",
                         "text": f"[此前查看的 {n} 张图片已从上下文移除；"
                                 f"如需重看请重新调用工具，判断依据请以你已写下的观察为准]"}]


def _usd(bill, peak=True):
    """按 deepseek-flash 公开价折算美元。peak: 输入 $0.30/M、缓存 $0.006/M、输出 $1.20/M。"""
    inp_price = 0.30 if peak else 0.15
    out_price = 1.20 if peak else 0.60
    cache_price = 0.006 if peak else 0.003
    return (bill.get("miss", 0) * inp_price
            + bill.get("hit", 0) * cache_price
            + bill.get("out", 0) * out_price) / 1_000_000


def _early_invalid(paper, label, note, rubric_id=None):
    """材料不可解析：直接返回 invalid，不调模型、不给分。"""
    started = time.strftime("%Y-%m-%dT%H:%M:%S")
    run_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    stem = label or Path(paper).stem[:24]
    run_dir = OUT / "runs" / stem / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    out = {"paper": str(paper), "status": "invalid", "note": note,
           "steps": 0, "calls": 0, "tokens": 0, "tool_ok": {}, "tool_err": {},
           "billing": {"inp": 0, "out": 0, "hit": 0, "miss": 0, "max_req": 0,
                       "usd_peak": 0.0, "usd_offpeak": 0.0},
           "images_sent": 0, "elapsed_s": 0.0, "total": None,
           "fact_version": factsheet.FACT_VERSION, "config_hash": "n/a",
           "rubric_id": rubric_id,
           "run_id": run_id, "started_at": started,
           "run_dir": str(run_dir), "report_path": None,
           "trace_path": str(run_dir / "trace.jsonl")}
    (run_dir / "summary.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    (run_dir / "trace.jsonl").write_text("", encoding="utf-8")
    with (OUT / "index.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"run_id": run_id, "started_at": started,
                             "paper": str(paper), "status": "invalid",
                             "total": None, "steps": 0, "calls": 0, "tokens": 0,
                             "config_hash": "n/a", "fact_version": factsheet.FACT_VERSION,
                             "elapsed_s": 0.0, "tool_err": {}}, ensure_ascii=False) + "\n")
    return out


def _fingerprint(model, system, specs):
    """配置指纹：模型 + 系统提示词 + 工具定义。两次运行指纹相同才可比较分数。"""
    import hashlib
    blob = json.dumps({"model": model, "system": system, "tools": specs},
                      ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(blob.encode()).hexdigest()[:12]


def run(paper, max_steps=100, max_tokens=500_000, max_calls=80,
        max_images=40, max_retries=2, rubric="intl-2026-r1", policy=None,
        verbose=True, label=None):
    cfg = sg.load_env()
    paper = Path(paper)
    if not paper.is_file():
        raise SystemExit(f"文件不存在：{paper}")
    OUT.mkdir(parents=True, exist_ok=True)
    ctx = PaperContext(Path(paper), max_images=max_images)

    # 按 rubric 加载细则（内置 / 用户导入 双源），并把动态约束注入上下文
    r, p = sg.load_rubric(rubric_id=rubric, policy_id=policy)
    ctx.rubric = r
    ctx.font_cfg = sg.get_font_check(r)
    ctx.wordcount_cfg = sg.get_wordcount_check(r)

    # 开工前先验证材料可读：损坏/不支持的文档不该让循环跑 40 多步才发现。
    # 实测 D011（损坏 docx）在 47 步 / 377k token 后才失败，纯属浪费。
    try:
        _ = ctx.text
    except Exception as e:  # noqa: BLE001
        return _early_invalid(paper, label, f"材料无法解析：{type(e).__name__}: {e}"[:160],
                              rubric_id=r["id"])

    sys_prompt = build_system_prompt(r, p)
    config_hash = _fingerprint(cfg["DEEPSEEK_MODEL"], sys_prompt, SPECS)
    started_at = time.strftime("%Y-%m-%dT%H:%M:%S")
    run_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    # 运行目录提前建：看图时就要把图片落盘（否则无法复核模型看到了什么）
    stem = label or Path(paper).stem[:24]
    run_dir = OUT / "runs" / stem / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    messages = [{"role": "system", "content": sys_prompt},
                {"role": "user", "content": build_user_prompt(ctx)}]
    trace = []
    used_tokens = 0
    bill = {"inp": 0, "out": 0, "hit": 0, "miss": 0, "max_req": 0}
    calls = 0
    idle = 0
    last_err = ""
    warned = False
    tool_ok = {}
    tool_err = {}
    t_start = time.time()
    status, report, note = "over_budget", None, ""

    for step in range(1, max_steps + 1):
        ctx.pressure = used_tokens / max_tokens if max_tokens else 0.0
        # 预算预警：接近上限时逼它收口，而不是撞墙后空手而回
        if not warned and used_tokens > max_tokens * 0.75:
            warned = True
            messages.append({"role": "user", "content":
                             f"【预算预警】已用 {used_tokens / 1000:.0f}k / 上限 {max_tokens / 1000:.0f}k。"
                             "请立即收口：基于已有观察给出判定，并在本轮调用 submit_report 交卷。"})
            trace.append({"step": step, "kind": "budget_warning", "used": used_tokens})
            if verbose:
                print(f"  step {step:>2}  预算预警 {used_tokens / 1000:.0f}k")
        if used_tokens >= max_tokens or calls >= max_calls:
            status, note = "over_budget", f"预算耗尽（token {used_tokens}，调用 {calls}）"
            break
        try:
            body, dt = api_call(cfg, messages, SPECS)
        except urllib.error.HTTPError as e:
            err = e.read().decode("utf-8", "replace")[:300]
            messages.append({"role": "user", "content": f"（上一次调用失败：HTTP {e.code} {err}，请继续）"})
            idle += 1
            last_err = f"HTTP {e.code}: {err[:160]}"
            trace.append({"step": step, "kind": "api_error", "detail": last_err})
            if verbose:
                print(f"  step {step:>2}  API错误 {last_err}")
            if idle >= 4:
                # 这是「我们这边出问题」，不是「材料有问题」——必须与 invalid 分开：
                # 接入方据此决定「重试」还是「让参赛队补交」，不用猜 note 前缀。
                status, note = "infra_error", f"连续调用失败：{last_err}"
                break
            time.sleep(1.5 * idle)
            continue
        except Exception as e:  # noqa: BLE001  网络/超时
            idle += 1
            last_err = f"{type(e).__name__}: {e}"
            trace.append({"step": step, "kind": "api_error", "detail": last_err[:300]})
            if verbose:
                print(f"  step {step:>2}  网络错误 {last_err[:120]}")
            if idle >= 4:
                status, note = "infra_error", f"连续网络失败：{last_err[:160]}"
                break
            time.sleep(1.5 * idle)
            continue
        usage = body.get("usage", {})
        in_tok = usage.get("prompt_tokens", 0)
        out_tok = usage.get("completion_tokens", 0)
        hit = usage.get("prompt_cache_hit_tokens")
        if hit is None:
            hit = (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0)
        miss = usage.get("prompt_cache_miss_tokens")
        if miss is None:
            miss = max(0, in_tok - (hit or 0))
        used_tokens += in_tok + out_tok
        bill["inp"] += in_tok
        bill["out"] += out_tok
        bill["hit"] += hit or 0
        bill["miss"] += miss or 0
        if in_tok > bill.get("max_req", 0):
            bill["max_req"] = in_tok
        msg = body["choices"][0]["message"]
        content = (msg.get("content") or "").strip()
        reasoning = (msg.get("reasoning_content") or "").strip()
        tcs = msg.get("tool_calls") or []
        if reasoning:
            # 不截断：模型的观察笔记既是它的记忆载体，也是唯一的"它看到了什么"的证据
            trace.append({"step": step, "kind": "reasoning", "text": reasoning[:6000]})

        if verbose:
            print(f"  step {step:>2}  {dt:5.1f}s  tok={used_tokens / 1000:.0f}k  "
                  f"tools={[t['function']['name'] for t in tcs]}")

        if not tcs:
            idle += 1
            trace.append({"step": step, "kind": "text_only", "text": content[:200]})
            messages.append({"role": "assistant", "content": content or "（无输出）"})
            messages.append({"role": "user", "content":
                             "请不要用普通回复交卷。继续用工具工作，最后必须调用 submit_report。"})
            if idle >= 4:
                # 模型连续不调工具 = 我们这边的故障（可重试），不是材料问题
                status, note = "infra_error", "模型连续 4 步未调用工具"
                break
            continue

        idle = 0
        calls += len(tcs)
        messages.append({"role": "assistant", "content": content or None, "tool_calls": tcs})

        def run_tool(tc):
            name = tc["function"]["name"]
            fn = TOOLS.get(name)
            if fn is None:
                return tc["id"], f"未知工具：{name}", None, False
            try:
                args = json.loads(tc["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                # 最常见原因是单次输出被 max_tokens 截断（报告太长，JSON 未闭合）
                return (tc["id"], "参数不是合法 JSON（可能是报告过长被截断）。"
                                  "请把报告写短一些后重试。", None, False)
            last = None
            # 核心工具（inspect_document）失败自动重试一次：
            # 它是所有结构事实的唯一来源，失败后 agent 只能盲猜。
            for attempt in range(2):
                try:
                    text, image = fn(ctx, **args)
                    return tc["id"], text, image, True
                except Exception as e:  # noqa: BLE001
                    last = e
                    if name != "inspect_document" or attempt == 1:
                        break
                    time.sleep(0.3)
            return tc["id"], f"工具内部错误：{type(last).__name__}: {last}", None, False

        with ThreadPoolExecutor(max_workers=min(len(tcs), 6)) as ex:
            results = list(ex.map(run_tool, tcs))

        pending_images = []
        for tc, (cid, text, image, ok) in zip(tcs, results):
            name = tc["function"]["name"]
            if ok:
                tool_ok[name] = tool_ok.get(name, 0) + 1
            else:
                tool_err[name] = tool_err.get(name, 0) + 1
            messages.append({"role": "tool", "tool_call_id": cid,
                             "content": f"{text}\n{ctx.budget_line()}"})
            trace.append({"step": step, "tool": name, "ok": ok,
                          "args": tc["function"].get("arguments", ""),
                          "result": text[:300],
                          "image": bool(image)})
            if image:
                # 图片落盘：否则"它说看到了什么"无法复核。用工具返回的原文当标签，
                # 一步多图时才能分清哪张是哪页/哪张图。
                slug = re.sub(r"[^0-9A-Za-z_-]+", "", str(tc["function"].get("arguments", "")))[:20]
                fname = f"step{step:02d}_{name}_{slug}.jpg"
                rel = None
                try:
                    (run_dir / "images").mkdir(parents=True, exist_ok=True)
                    (run_dir / "images" / fname).write_bytes(image)
                    rel = f"images/{fname}"
                except OSError:
                    pass
                pending_images.append((text.split("\n")[0][:60], image))
                trace[-1]["image_path"] = rel

        # 图片必须放在「所有 tool 消息之后」：
        # OpenAI 协议要求 assistant(tool_calls) 后紧跟完整的 tool 应答序列，
        # 中间插入 user 消息会 400（实测导致 9/10 篇连续报错退出）。
        if pending_images:
            blocks = []
            for cap, raw in pending_images:
                blocks.append({"type": "text", "text": f"[{cap}]"})
                blocks.append({"type": "image_url",
                               "image_url": {"url": "data:image/jpeg;base64,"
                                             + base64.b64encode(raw).decode()}})
            # 强制留笔记：图片稍后会从上下文移除，模型自己写下的文字是唯一凭据。
            # 8 月那套智能体每看完一张图都会写一段观察，这是它能跨步引用图内容的关键。
            blocks.append({"type": "text", "text":
                           "（看完请立刻用 1-2 句话写下关键观察：**页码/图号 + 具体看到了什么**，"
                           "例如「p14 偏差色谱：辐面绿 ±0.5mm，轮缘黄红」。"
                           "后续图片会从上下文移除，这些文字是你之后唯一的凭据。）"})
            messages.append({"role": "user", "content": blocks})
            # 关键：每步都会重发全部历史图片，成本 O(n²)。只保留最近 4 批图片，
            # 更早的替换成文字占位（trace 里仍有完整记录，可追溯）。
            # 注意：压缩会导致模型"忘记看过"，从而重看同一页 —— 已用 max_review 封住。
            _drop_old_images(messages, keep_last=4)

        # submit_report 被接收 → 校验
        submitted = getattr(ctx, "submitted", None)
        if submitted:
            errs = verify(ctx, submitted, r["id"])
            if not errs:
                status, report = "ok", submitted
                break
            ctx.submitted = None
            retries = getattr(ctx, "_verify_retries", 0) + 1
            ctx._verify_retries = retries
            if retries > max_retries:
                status, note = "failed_verify", "；".join(errs)
                report = submitted
                break
            messages.append({"role": "user", "content":
                             "硬校验未通过，请修正后重新 submit_report：\n- " + "\n- ".join(errs)})
            trace.append({"step": step, "kind": "verify_fail", "errors": errs})

    elapsed = time.time() - t_start
    # 核心工具一次都没成功 → 该篇结论不可信，降级为 degraded（不能当 ok 交付）
    CORE = ("inspect_document", "read_text")
    core_failed = [t for t in CORE if tool_err.get(t) and not tool_ok.get(t)]
    if core_failed and status == "ok":
        status = "degraded"
        note = f"核心工具失败且从未成功：{', '.join(core_failed)}"

    # 分数完整性铁律：只有 status=ok 才允许产出分数。
    # 教训：D011（核心工具全失败）曾带着 0 分、E018（.doc 读不了）带着 45 分进入结果表，
    # 这种"看起来有分"的错误比没有分危险得多。
    total = vr.parse_total(report) if (report and status == "ok") else None
    out = {
        "paper": str(paper), "status": status, "note": note,
        "steps": len(trace), "calls": calls, "tokens": used_tokens,
        "tool_ok": tool_ok, "tool_err": tool_err,
        "billing": dict(bill, usd_peak=round(_usd(bill, peak=True), 4),
                        usd_offpeak=round(_usd(bill, peak=False), 4)),
        "images_sent": ctx.images_sent, "elapsed_s": round(elapsed, 1),
        "total": total,
        "fact_version": factsheet.FACT_VERSION,
        "rubric_id": r["id"],
        "font_status": getattr(ctx, "font_status", None),
        "config_hash": config_hash,
        "run_id": run_id,
        "started_at": started_at,
        # 供服务端直接取用的产物路径
        "run_dir": str(run_dir),
        "report_path": str(run_dir / "report.md") if report else None,
        "trace_path": str(run_dir / "trace.jsonl"),
        "index_path": str(OUT / "index.jsonl"),
    }
    body_report = report or ""
    body_trace = "\n".join(json.dumps(t, ensure_ascii=False) for t in trace)

    # ── 备案：每次运行独立归档，绝不覆盖 ──
    # 教训：早先直接写 OUT/{stem}.*，三次重复跑互相覆盖，导致"为什么两次差 8 分"无法回答。
    if body_report:
        (run_dir / "report.md").write_text(body_report, encoding="utf-8")
    (run_dir / "trace.jsonl").write_text(body_trace, encoding="utf-8")
    (run_dir / "summary.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    # 追加式索引：一行一次运行，便于跨运行对比/回归
    with (OUT / "index.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({k: out[k] for k in
                             ("run_id", "started_at", "paper", "status", "total",
                              "steps", "calls", "tokens", "config_hash",
                              "fact_version", "elapsed_s")}
                            | {"tool_err": out.get("tool_err") or {}},
                            ensure_ascii=False) + "\n")

    # 兼容：仍写一份"最新"到固定名字，方便直接查看
    if body_report:
        (OUT / f"{stem}.评分报告.md").write_text(body_report, encoding="utf-8")
    (OUT / f"{stem}.trace.jsonl").write_text(body_trace, encoding="utf-8")
    (OUT / f"{stem}.summary.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def verify(ctx: PaperContext, markdown: str, rubric_id: str = "intl-2026-r1"):
    """用既有 verify_report 做硬校验（档位/加和/总分/整数/字体档位边界）。"""
    # 必须用唯一临时文件：同批多篇论文常同名（如都叫「技术报告」），
    # 共用固定文件名会在并发下互相删除，实测触发 FileNotFoundError。
    import contextlib
    import tempfile
    OUT.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(suffix=".md", dir=str(OUT))
    os.close(fd)
    tmp = Path(tmp_path)
    fc = getattr(ctx, "font_cfg", None)
    if fc:
        font_status = check_font.analyze(
            ctx.path, expect={"family": fc["family"], "size_pt": fc["size_pt"]})["status"]
    else:
        font_status = "unknown"
    try:
        tmp.write_text(markdown, encoding="utf-8")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = vr.main([str(tmp), "--rubric", rubric_id,
                          "--font-status", font_status])
    finally:
        tmp.unlink(missing_ok=True)
    if rc == 0:
        return []
    lines = [ln.strip() for ln in buf.getvalue().splitlines()
             if ln.strip().startswith("- ")]
    return lines[:8] or ["硬校验未通过（未取到明细）"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paper")
    ap.add_argument("--max-steps", type=int, default=100)
    ap.add_argument("--max-tokens", type=int, default=500_000)
    ap.add_argument("--max-calls", type=int, default=80)
    ap.add_argument("--max-images", type=int, default=40)
    ap.add_argument("--rubric", default="intl-2026-r1")
    ap.add_argument("--policy", default=None)
    a = ap.parse_args()

    print(f"论文：{Path(a.paper).name}")
    res = run(a.paper, a.max_steps, a.max_tokens, a.max_calls, a.max_images,
              rubric=a.rubric, policy=a.policy)
    print("\n" + json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
