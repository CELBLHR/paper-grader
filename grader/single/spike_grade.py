# -*- coding: utf-8 -*-
"""单篇批改链路：正文 + 图像 → 一次多模态调用 → 一份评分报告。

两种输入走两条不同的「看图」路线：
  PDF  → 逐页渲染成 JPEG（可引用页码）
  DOCX → 直接抽正文 + 有序图片（不转 PDF、**不依赖 LibreOffice**），引用锚点是「章节 + 图号」

用法：
    python tools/spike_grade.py <pdf|docx> [--max-pages 40] [--dpi 130] [--max-tokens 20000] [--policy default-v2]
"""
import argparse
import base64
import io
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "config"))
import paths
ROOT = paths.GRADER
OUT = paths.GRADER_OUT
for _sub in ("core", "single"):
        sys.path.insert(0, str(ROOT / _sub))


# 以下 6 个纯函数已抽到 core/config.py：单次链路与智能体链路共用同一套
# 细则/策略渲染与字数口径。这里重新导出，保持既有调用方兼容。
from config import (load_env, load_rubric, render_rubric, render_policy,  # noqa: F401,E402
                    cjk_count, word_count, MAX_SIDE)

# ── 单次链路的「送图预算」模型（只属于这条链路，不进内核）──
CONTEXT_LIMIT = 181_000      # 实测：180 张图时 prompt tokens = 181,309
CONTEXT_SAFETY = 0.85        # 留 15% 余量给输出与重试
PROMPT_OVERHEAD = 5_000      # 细则 + 判分框架 + 输出要求
TOK_PER_IMAGE = 1_000        # 实测 A4 页面 ≈ 1002
TOK_PER_CHAR = 1.05          # 中文 ≈ 1 token/字
MIN_IMAGES = 5               # **下限**：即使正文很长把预算吃光，也至少送 5 张图


def image_budget(chars: int) -> int:
    """按本篇的文字量动态算出「还能送多少张图」，不吃固定上限。"""
    usable = CONTEXT_LIMIT * CONTEXT_SAFETY - PROMPT_OVERHEAD - chars * TOK_PER_CHAR
    return max(MIN_IMAGES, int(usable // TOK_PER_IMAGE))


def render_pages(path: Path, dpi: int, max_pages=None, selection: str = "figures"):
    """返回 (text, images, why, n_pages, fig_pages, cov)。

    max_pages=None → 按上下文动态预算（等价于"完全放开，只要不爆上下文"）。
    传入整数则作为硬上限（A/B 对照或人工压测用）。

    images 元素 = (label, jpeg_bytes, w, h)：
      PDF  → label = "第14页"
      DOCX → label = "2.2 主要内容 图3（图3 点云模型）"

    selection 仅对 PDF 生效：
      "figures"（默认）封面 + 含图页 + 无文字层页 —— 纯文字页不送（其文字已在正文里）
      "all"          逐页全渲染（旧做法，用于 A/B 对照）
    """
    suffix = path.suffix.lower()

    if suffix == ".docx":
        import docx_reader
        text, imgs, why, total = docx_reader.read_docx(
            path, max_images=max_pages or image_budget(0) * 4)
        images = [(it["label"], it["bytes"], it["w"], it["h"]) for it in imgs]
        return text, images, why, 0, [], {"image_need": total, "image_sent": len(images)}

    if suffix == ".doc":
        raise RuntimeError(f"不支持二进制 .doc（需参赛队补交 PDF 或 docx）: {path.name}")

    import pymupdf
    from PIL import Image

    doc = pymupdf.open(str(path))
    n = doc.page_count
    fig_pages = sorted(
        (i for i in range(n) if len(doc[i].get_images(full=True)) >= 2),
        key=lambda i: -len(doc[i].get_images(full=True)),
    )

    # 先取全文，才能按本篇文字量算预算
    text = "\n".join(doc[i].get_text() for i in range(n))
    budget = max_pages if max_pages else image_budget(cjk_count(text))

    if selection == "all":
        selected = list(range(n))[:budget]
        need = n
        why = (f"共 {n} 页，逐页渲染 {len(selected)} 页"
               + ("" if n <= budget else f"（超上下文预算 {budget} 已截断）"))
    else:
        with_img = [i for i in range(n) if doc[i].get_images(full=True)]
        textless = [i for i in range(n) if len((doc[i].get_text() or "").strip()) < 30]
        pick = sorted({0} | set(with_img) | set(textless))
        need = len(pick)
        if need > budget:
            ranked = sorted(pick, key=lambda i: -len(doc[i].get_images(full=True)))
            pick = sorted(ranked[:budget])
            why = (f"共 {n} 页；封面+含图页+扫描页原为 {need} 页，"
                   f"超出本篇上下文预算 {budget} 张，已按「图多优先」裁剪至 {len(pick)} 页")
        else:
            why = (f"共 {n} 页；送封面 + 含图页 + 扫描页 共 {need} 页"
                   f"（纯文字页未送图，其文字已包含在上方正文中）")
        selected = pick

    images = []
    for i in selected:
        page = doc[i]
        rect = page.rect
        zoom = dpi / 72.0
        max_side = max(rect.width, rect.height) * zoom
        if max_side > MAX_SIDE:
            zoom *= MAX_SIDE / max_side
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=80, optimize=True)
        images.append((f"第{i + 1}页", buf.getvalue(), pix.width, pix.height))

    doc.close()
    return text, images, why, n, fig_pages, {"image_need": need, "image_sent": len(images)}

def build_prompt(rubric_txt, policy_txt, facts, text, n_pages, why):
    return f"""你是「逆向工程与创新设计竞赛」技术报告评审专家。请批改下面这份参赛论文，输出一份表格化的 Markdown 评分报告。

{policy_txt}

{rubric_txt}

## 程序预核事实（已由程序核验，直接采信，无需你再数）
{facts}

## 论文正文（文字层）
{why}

<report_text>
{text[:60000]}
</report_text>

## 输出要求
严格输出以下七节 Markdown，不要输出任何解释性前言：
# 《技术报告》评分报告
## 一、二级指标评分明细表
表头固定为：| 二级指标 | 满分 | 得分 | 档位 | 核心依据 | 主要扣分点 | 改进建议 |
A1..A4、B1、B2、C1、C2、D1、D2 各一行；每行"核心依据"必须引用真实章节号/图号/表号，找不到写"证据不足"或"报告未体现"，不得虚构。
## 二、分数汇总
表头固定为：| 一级指标 | 满分 | 得分 |，A/B/C/D 各一行，再加一行 | **总分** | **100** | xx |
## 三、主要优点（≤5 条）
## 四、关键扣分点（≤5 条）
## 五、改进建议（≤5 条）
## 六、总体评价（简洁）
## 七、最终结论（含总分）

硬性约束：每个指标的分必须落在其档位区间内；一级指标 = 下属二级指标之和；总分 = 四项一级之和且 ≤100。
分数格式：**所有二级指标得分与总分必须是整数**，不得出现 7.5、82.5 这类半分。
最后一行单独输出：META|title=<作品名称>|school=<参赛单位>|total=<总分>
"""


def image_blocks(images):
    """把 (label, jpeg, w, h) 列表转成多模态消息块。"""
    blocks = []
    for label, raw, w, h in images:
        blocks.append({"type": "text", "text": f"【{label}】"})
        blocks.append({"type": "image_url",
                       "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(raw).decode()}})
    return blocks


def call_model(cfg, blocks, max_tokens=20000, temperature=0.2, timeout=900):
    """调一次模型，返回 (body, 耗时秒)。服务端 worker 与 CLI 共用同一请求形状。"""
    payload = {"model": cfg["DEEPSEEK_MODEL"], "max_tokens": max_tokens,
               "temperature": temperature, "messages": [{"role": "user", "content": blocks}]}
    req = urllib.request.Request(
        cfg["DEEPSEEK_BASE_URL"].rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {cfg['DEEPSEEK_API_KEY']}",
                 "Content-Type": "application/json"},
        method="POST")
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp), time.time() - t0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paper")
    ap.add_argument("--max-pages", type=int, default=None,
                    help="图片硬上限；默认 None = 按上下文动态预算（完全放开）")
    ap.add_argument("--dpi", type=int, default=130)
    ap.add_argument("--max-tokens", type=int, default=20000)
    ap.add_argument("--policy", default=None, help="覆盖 rubric 引用的 policy id")
    a = ap.parse_args()

    cfg = load_env()
    src = Path(a.paper)
    OUT.mkdir(parents=True, exist_ok=True)

    print(f"论文：{src.name}")
    t0 = time.time()
    text, images, why, n_pages, fig_pages, cov = render_pages(src, a.dpi, a.max_pages)
    print(f"  {why}（渲染/抽取 {time.time() - t0:.1f}s）")
    print(f"  正文汉字数：{cjk_count(text)}")

    r, p = load_rubric(policy_id=a.policy)
    rubric_txt, policy_txt = render_rubric(r), render_policy(p)
    import factsheet
    import check_font
    is_docx = src.suffix.lower() == ".docx"
    try:
        font_res = check_font.analyze(src)
    except Exception as e:  # noqa: BLE001
        font_res = {"status": "unknown", "observed": {}, "expected": {},
                    "reason": f"check 执行失败：{type(e).__name__}"}
    facts = factsheet.render(factsheet.build(
        code=src.parent.name[:8] or "（未提供队号）",
        school="（见名单）",
        fmt="docx" if is_docx else "pdf",
        n_pages=None if is_docx else n_pages,
        image_sent=cov["image_sent"],
        image_need=cov["image_need"],
        image_mode="labeled" if is_docx else "page",
        fig_pages=fig_pages,
        words=word_count(text),
        wordcount_status="unknown" if len(text.strip()) < 400 else "computed",
        font=font_res,
    ))

    blocks = [{"type": "text", "text": build_prompt(rubric_txt, policy_txt, facts, text, n_pages, why)}]
    total_bytes = 0
    for label, raw, w, h in images:
        total_bytes += len(raw)
        blocks.append({"type": "text", "text": f"【{label}】"})
        blocks.append({"type": "image_url",
                       "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(raw).decode()}})
    print(f"  图像共 {total_bytes // 1024} KB")

    payload = {"model": cfg["DEEPSEEK_MODEL"], "max_tokens": a.max_tokens,
               "temperature": 0.2, "messages": [{"role": "user", "content": blocks}]}
    req = urllib.request.Request(
        cfg["DEEPSEEK_BASE_URL"].rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {cfg['DEEPSEEK_API_KEY']}",
                 "Content-Type": "application/json"},
        method="POST")

    print("\n--- 调用模型 ---")
    t1 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=900) as resp:
            body = json.load(resp)
    except urllib.error.HTTPError as e:
        print("FAIL", e.code, e.read().decode("utf-8", "replace")[:400])
        return 1
    dt = time.time() - t1
    choice = body["choices"][0]
    msg = choice["message"]
    content = (msg.get("content") or "").strip()
    usage = body.get("usage", {})
    print(f"  {dt:.1f}s  finish={choice.get('finish_reason')}  "
          f"prompt={usage.get('prompt_tokens')} completion={usage.get('completion_tokens')}")
    if not content:
        print("  !! content 为空：", (msg.get("reasoning_content") or "")[:300])
        return 2

    out_md = OUT / f"spike_{src.stem[:24]}.md"
    out_md.write_text(content, encoding="utf-8")
    print(f"\n  报告已写出：{out_md}（{len(content)} 字符）  总耗时 {time.time() - t0:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
