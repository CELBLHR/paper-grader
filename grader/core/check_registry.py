# -*- coding: utf-8 -*-
"""检查器类型注册表。

为什么要这张表：
    细则 yaml 里可以声明任意 `type`，但程序只认识登记过的类型。
    如果不对齐，细则会声明一个"程序不会算"的检查项，然后被静默跳过 ——
    该指标就在没有事实依据的情况下被判分，质量静默劣化，且没人知道。
    所以 validator 用它做加载期门禁：类型未登记 → 细则自检不通过，不许进批次。

params 是该类型的必填参数，validator 会据此校验 yaml，防止拼写错误导致
检查器拿到 None 还能"算"出一个值。

新增一个检查类型 = 在这里加一条 + 写一个执行器函数。这是**代码变更**，不是配置变更。
"""

SPEC = {
    # ── 文本与结构 ───────────────────────────────────────────────
    "text_length": {
        "desc": "统计指定文本段长度并与阈值比较（正文字数等）",
        "params": ["target", "op", "value"],
    },
    "page_count": {
        "desc": "总页数 / 指定区间页数",
        "params": ["op", "value"],
    },
    "sections_present": {
        "desc": "必要章节关键词是否命中",
        "params": ["sections"],
    },
    "title_bilingual": {
        "desc": "题目是否中英双语",
        "params": [],
    },

    # ── 图表与参考文献 ───────────────────────────────────────────
    "figure_caption_numbered": {
        "desc": "图表是否均有编号与标题，返回 总数 / 已编号 / 缺失清单",
        "params": ["expect"],
    },
    "reference_has_english": {
        "desc": "参考文献中英文文献数量",
        "params": ["min"],
    },
    "reference_style": {
        "desc": "参考文献格式风格判定（gb/t 7714 / apa / 混用）",
        "params": ["allowed"],
    },

    # ── 版式 ─────────────────────────────────────────────────────
    "pdf_font_profile": {
        "desc": "从 PDF 文字层提取字体名/字号/行距，与期望条款比对（扫描件返回 unknown）",
        "params": ["expect"],
    },
    "margin_check": {
        "desc": "页边距是否符合要求",
        "params": ["expect"],
    },

    # ── 计划中，M1 不实现（登记了但执行器为空）──────────────────
    "formula_count": {
        "desc": "公式数量（需要 OMML/MathType 解析）",
        "params": ["op", "value"],
        "planned": True,
    },
    "image_dpi": {
        "desc": "关键图分辨率是否达到印刷要求",
        "params": ["min"],
        "planned": True,
    },
}


def known(type_name: str) -> bool:
    return type_name in SPEC


def required_params(type_name: str):
    return SPEC.get(type_name, {}).get("params", [])


def default_required(type_name: str) -> bool:
    """default_required：该检查项在细则未写 required 时的默认值。

    字体/版式这类依赖文字层的项默认 soft（算不出来就回退视觉判断），
    字数/图表编号这类纯客观项默认 hard（算不出来说明文件异常，该转人工）。
    """
    return type_name in {"text_length", "page_count", "figure_caption_numbered"}
