# -*- coding: utf-8 -*-
"""检查器类型注册表。

为什么要这张表：
    细则 yaml 里可以声明任意 `type`，但程序只认识登记过的类型。
    如果不对齐，细则会声明一个"程序不会算"的检查项，然后被静默跳过 ——
    该指标就在没有事实依据的情况下被判分，质量静默劣化，且没人知道。
    所以 validator 用它做加载期门禁：类型未登记 → 细则自检不通过，不许进批次。

params 是该类型的必填参数，validator 会据此校验 yaml，防止拼写错误导致
检查器拿到 None 还能"算"出一个值。

implemented 标记该类型是否**真的有执行器**。第一期仅 text_length 与
pdf_font_profile 为 True，其余为 False —— 导入解析只把 implemented=True 的
清单注入提取模型，未命中白名单的条款留在 criteria 里由 Agent 把握。

新增一个检查类型 = 在这里加一条 + 写一个执行器函数。这是**代码变更**，不是配置变更。
"""

SPEC = {
    # ── 文本与结构 ───────────────────────────────────────────────
    "text_length": {
        "desc": "统计指定文本段长度并与阈值比较（正文字数等）",
        "params": ["target", "op", "value"],
        "param_schema": {
            "target": "统计对象，文本如 body（正文）",
            "op": "比较运算符：>=（不少于）、>（多于）、<=（不多于）、<（少于）",
            "value": "整数阈值，如 4000",
        },
        "implemented": True,
    },
    "page_count": {
        "desc": "总页数 / 指定区间页数",
        "params": ["op", "value"],
        "param_schema": {
            "op": "比较运算符，如 >=、<=",
            "value": "整数页数阈值",
        },
        "implemented": False,
    },
    "sections_present": {
        "desc": "必要章节关键词是否命中",
        "params": ["sections"],
        "param_schema": {
            "sections": "字符串数组，每一章需在正文中出现的关键词",
        },
        "implemented": False,
    },
    "title_bilingual": {
        "desc": "题目是否中英双语",
        "params": [],
        "param_schema": {},
        "implemented": False,
    },

    # ── 图表与参考文献 ───────────────────────────────────────────
    "figure_caption_numbered": {
        "desc": "图表是否均有编号与标题，返回 总数 / 已编号 / 缺失清单",
        "params": ["expect"],
        "param_schema": {
            "expect": "期望的图表编号标题要求说明（字符串）",
        },
        "implemented": False,
    },
    "reference_has_english": {
        "desc": "参考文献中英文文献数量",
        "params": ["min"],
        "param_schema": {
            "min": "英文文献最少篇数（整数）",
        },
        "implemented": False,
    },
    "reference_style": {
        "desc": "参考文献格式风格判定（gb/t 7714 / apa / 混用）",
        "params": ["allowed"],
        "param_schema": {
            "allowed": "允许的格式风格数组，如 [gb/t 7714, apa]",
        },
        "implemented": False,
    },

    # ── 版式 ─────────────────────────────────────────────────────
    "pdf_font_profile": {
        "desc": "从 PDF 文字层提取字体名/字号/行距，与期望条款比对（扫描件返回 unknown）",
        "params": ["expect"],
        "param_schema": {
            "expect": "期望条款数组，每项 {role: body/heading1/title, family: 字族, size_pt: 字号, label: 档位名}；只对 body 项做正文核验",
        },
        "implemented": True,
    },
    "margin_check": {
        "desc": "页边距是否符合要求",
        "params": ["expect"],
        "param_schema": {
            "expect": "页边距要求（字符串或数值）",
        },
        "implemented": False,
    },

    # ── 计划中，M1 不实现（登记了但执行器为空）──────────────────
    "formula_count": {
        "desc": "公式数量（需要 OMML/MathType 解析）",
        "params": ["op", "value"],
        "param_schema": {
            "op": "比较运算符",
            "value": "整数阈值",
        },
        "planned": True,
        "implemented": False,
    },
    "image_dpi": {
        "desc": "关键图分辨率是否达到印刷要求",
        "params": ["min"],
        "param_schema": {
            "min": "最小 DPI（整数）",
        },
        "planned": True,
        "implemented": False,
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


def implemented_specs() -> dict:
    """返回仅包含 implemented=True 的检查项规格（含 desc / params / param_schema），
    供 service 注入提取模型 Prompt。"""
    return {
        name: {
            "desc": spec.get("desc", ""),
            "params": list(spec.get("params", [])),
            "param_schema": dict(spec.get("param_schema", {})),
            "implemented": True,
        }
        for name, spec in SPEC.items()
        if spec.get("implemented") is True
    }
