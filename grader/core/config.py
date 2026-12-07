# -*- coding: utf-8 -*-
"""判分内核：两条链路（single / agent）共用的域知识与纯函数。

这里**不放任何编排逻辑**：
  单次链路只做「拼 prompt → 一次调用」，智能体链路只做「工具循环」。
  两边共用的是：细则与判分框架的加载/渲染、字数口径、事实包、硬校验、字体检查。

历史背景：这些函数原先长在 `single/spike_grade.py` 里，导致智能体为了拿几个纯函数
而依赖整个单次链路模块。抽出来之后，agent 只依赖 core，不再依赖 single。

    core/config.py        细则/策略加载与渲染（本文件）
    core/factsheet.py     事实包（措辞冻结 + 金标守护）
    core/verify_report.py 硬校验（档位/加和/总分/整数/字体档位边界）
    core/check_font.py    字体字号三态核验
    core/docx_reader.py   docx 纯直读（不依赖 LibreOffice）
"""
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "config"))
import paths  # noqa: E402

ROOT = paths.GRADER
OUT = paths.GRADER_OUT

# API 硬约束：单张图片宽高各必须 ≤ 4096 px，超出直接 HTTP 400。
# 两条链路都要遵守（single 用它压渲染缩放，agent 用它压页面尺寸），所以放在内核。
MAX_SIDE = 4000


def load_env():
    cfg = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            cfg[k.strip()] = v.strip()
    return cfg


def load_rubric(rubric_id="intl-2026-r1", policy_id=None):
    r = yaml.safe_load((ROOT / "rubrics" / f"{rubric_id}.yaml").read_text(encoding="utf-8"))
    pid = policy_id or r["policy_ref"]
    p = yaml.safe_load((ROOT / "policies" / f"{pid}.yaml").read_text(encoding="utf-8"))
    return r, p


def render_rubric(r) -> str:
    st = r["structure"]
    inds = {i["code"]: i for i in st["indicators"]}
    out = [f"# 评分细则：{r['track']}《{r['doc_type']}》  总分 {r['total']}", "",
           "| 二级指标 | 名称 | 满分 | " + " | ".join(st["bands"]) + " |",
           "| --- | --- | ---: |" + " --- |" * len(st["bands"])]
    for g in st["groups"]:
        for code in g["members"]:
            i = inds[code]
            b = i["bands"]
            cells = " | ".join(f"{b[x][0]}-{b[x][1]}" if b[x][0] != b[x][1] else f"{b[x][0]}"
                               for x in st["bands"])
            out.append(f"| {code} | {i['name']} | {i['full']} | {cells} |")
    out += ["", "## 各指标档位判据"]
    for g in st["groups"]:
        for code in g["members"]:
            out.append(f"\n### {code} {inds[code]['name']}（{inds[code]['full']} 分，属 {g['code']} {g['name']}）")
            for band in st["bands"]:
                txt = " ".join((r["criteria"][code][band] or "").split())
                out.append(f"- **{band}**：{txt}")
    if r.get("evidence"):
        out += ["", "## 必须看图核验的证据（缺项处理：core→降档，secondary→档内扣分）"]
        for code, items in r["evidence"].items():
            for it in items:
                out.append(f"- {code}：{it['item']}（{it['kind']}）— {it.get('hint', '')}")
    out.append("\n一级加和关系：" + "；".join(
        f"{g['code']} {g['name']}={g['full']}（{' + '.join(g['members'])}）" for g in st["groups"]))
    out.append(f"总分 = 各一级指标之和，≤ {r['total']}。分数必须落在所报档位的区间内。")
    return "\n".join(out)


def render_policy(p) -> str:
    """按段落渲染 policy，v1/v2 段名不同，缺的跳过。"""
    SECTIONS = [
        ("sufficient_condition", "档位判定：充分条件（不是必要条件）"),
        ("downgrade_gate", "降档门槛（三条必须同时成立，否则不得降档）"),
        ("floor_symmetry", "防止过度放宽"),
        ("band_internal", "档内给分"),
        ("core_vs_secondary", "核心证据 vs 次要证据"),
        ("scale_rule", "数值口径"),
        ("no_fabrication", "反幻觉与可追溯"),
    ]
    out = ["## 判分框架（必须遵守）", ""]
    jo = p.get("judging_order") or []
    if jo:
        out.append("### 判分顺序")
        out += [f"{i + 1}. {x}" for i, x in enumerate(jo)]
        out.append("")
    for key, title in SECTIONS:
        v = p.get(key)
        if not v:
            continue
        out.append(f"### {title}")
        if isinstance(v, str):
            out += [" ".join(v.split()), ""]
        elif isinstance(v, list):
            out += [f"- {x}" for x in v] + [""]
        elif isinstance(v, dict):
            for k2, v2 in v.items():
                if isinstance(v2, str):
                    out.append(f"- **{k2}**：{' '.join(v2.split())}")
                elif isinstance(v2, list):
                    out += [f"  - {x}" for x in v2]
                elif isinstance(v2, dict):
                    for k3, v3 in v2.items():
                        label = "允许降档的情形" if k3 == "allow" else "不得降档的情形"
                        out.append(f"- {label}：")
                        out += [f"  - {x}" for x in v3]
            out.append("")
    return "\n".join(out)


def cjk_count(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", text))


# Word「字数」口径：中文字符（含中文/通用标点）+ 英文与数字词。
# 实测：D019 汉字 3402，Word 口径 4086（用户在 Word 里看到 4091），差约 20%。
# 只数汉字会系统性低估，导致"正文不足 4000 字"的错误判定。
_RE_PUNCT = re.compile(r"[\u2000-\u206f\u3000-\u303f\uff00-\uffef]")
_RE_WORD = re.compile(r"[A-Za-z0-9]+")


def word_count(text: str) -> int:
    """近似 Word「字数」：中文汉字 + 中文/通用标点 + 英文数字词。

    注意：这是**全文**字数，含目录、参考文献、附件，未剔除。
    细则要求的"正文 ≥4000 字"严格讲应剔除这些，但边界判断属语义问题，暂不做。
    """
    return len(re.findall(r"[\u4e00-\u9fff]", text)) + len(_RE_PUNCT.findall(text)) \
        + len(_RE_WORD.findall(text))
