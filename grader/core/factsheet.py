# -*- coding: utf-8 -*-
"""事实包（facts）的唯一实现：build → 结构化字典，render → 固定措辞的文本。

契约见 contracts/factsheet_v2.yaml。这里刻意把「措辞」写死在代码里，
而不是让调用方拼字符串——因为实测证明：同一篇论文，事实包措辞变化能让分数移动约 10 分
（DECISIONS §6.10），而模型自身抖动只有 ±1.5 分。

规则：**调用方只填值，不写字。**

facts-v2 相对 v1 的唯一改动：新增「图片覆盖」一行，披露送图是否被裁剪。
"""

FACT_VERSION = "facts-v4"

# 「无法核验项」注册表：key → (中文名, 固定后置说明)。
# 措辞冻结在这里；调用方只能通过 key 决定"有哪些"，不能改"怎么说"。
_UNVERIFIED_SPEC = {
    "font": ("字体字号核验", "未执行（请注明未核验，不要臆断）"),
    "figure_index": ("图表编号核验", "未执行（请注明为视觉判断结果）"),
    "references": ("参考文献核验", "未执行"),
}
_UNVERIFIED_ORDER = ["font", "figure_index", "references"]

_WORDCOUNT_UNKNOWN = (
    "unknown（文字层几乎为空，判定为扫描件；**不得据此认为正文不足 4000 字**，"
    "请以视觉判断内容完整性，并注明字数未核验）"
)
_PAGES_DOCX = "未知（docx 无稳定页码；引用请用「章节号 + 图号」）"

# 4000 门槛的死区：只在明确时下结论，临界交模型判断。
# 原因：口径（汉字 vs Word）与范围（含不含目录/参考文献）都有 ±15% 的不确定，
# 4000 这个门槛没有 1 分以内的分辨力。
_WORD_SCOPE = "Word 口径，含参考文献与附件，未剔除"


def word_verdict(words: int, check: dict | None = None) -> str:
    """字数判定。check 缺省时沿用旧口径（≥4000 / D2），保证内置细则 golden 零变化；
    传入 {"op","value","feeds"} 时按 value 的 ±15% 死区动态判定，并提示 feeds 指标。"""
    if check is None:
        value, op, feeds = 4000, ">=", ["D2"]
    else:
        value = int(check.get("value") or 0)
        op = str(check.get("op") or ">=")
        feeds = list(check.get("feeds") or [])
    lo, hi = value * 0.85, value * 1.15
    target = "、".join(feeds) if feeds else "该指标"
    if op in ("<=", "<"):
        if words > hi:
            return f"明显超出（**{target} 不得高于「中」**）"
        if words > lo:
            return "临界（**请按正文实际内容判断，不要仅凭字数扣分**）"
        return "达标（字数达标不构成加分理由）"
    if words < lo:
        return f"明显不足（**{target} 不得高于「中」**）"
    if words < hi:
        return "临界（**请按正文实际内容判断，不要仅凭字数扣分**）"
    return "达标（字数达标不构成加分理由）"

# 无论是否真的裁剪，这一句都固定输出——保证同批所有论文的事实包结构完全一致。
_COVERAGE_TAIL = "（未送部分不代表报告缺图，不得据此判定附件缺失）"

# facts-v3：字体字号由 check 提供时，这一行改为动态结论；否则沿用"未执行"。
_FONT_UNCHECKED = "未执行（请注明未核验，不要臆断）"
_FONT_BOUND = "**D1 档位不得高于「良」，也不得低于「中」**"


def render_font_line(font: dict) -> str:
    """把 check_font 的结果渲染成固定句式（措辞只在这里定义，调用方不写文字）。"""
    st = font["status"]
    o = font.get("observed") or {}
    e = font.get("expected") or {}
    if st == "unknown":
        return f"无法核验：{font.get('reason', '原因未给出')}"
    fam = o.get("family") or o.get("raw") or "?"
    obs = (f"正文实测 {fam} {o.get('size_pt')}pt"
           f"（要求 {e.get('family')} {e.get('size_pt')}pt），"
           f"覆盖率 {o.get('coverage', 0):.0%}")
    if st == "pass":
        return f"{obs} → **符合**（仅就字体字号一项；不代表其它格式子项合格）"
    return f"{obs} → **不符**：{font.get('reason', '')}。{_FONT_BOUND}"


def build(*, code, school, fmt, n_pages=None, image_sent, image_need=None,
          image_mode="page", fig_pages=None, words=0, wordcount_status="computed",
          font=None, unverified=None):
    """构造事实包。image_need 缺省等于 image_sent（即未裁剪）。"""
    if fmt not in ("pdf", "docx"):
        raise ValueError(f"fmt 只能是 pdf/docx，收到 {fmt!r}")
    if image_mode not in ("page", "labeled"):
        raise ValueError(f"image_mode 只能是 page/labeled，收到 {image_mode!r}")
    if wordcount_status not in ("computed", "unknown"):
        raise ValueError(f"wordcount_status 只能是 computed/unknown，收到 {wordcount_status!r}")
    if fmt == "docx" and n_pages is not None:
        raise ValueError("docx 的 n_pages 必须为 None（无稳定页码）")
    if fmt == "pdf" and not isinstance(n_pages, int):
        raise ValueError("pdf 必须提供整数 n_pages")
    if wordcount_status == "unknown" and words > 500:
        raise ValueError(f"wordcount_status=unknown 但 全文字数={words}，数据自相矛盾")

    need = int(image_need if image_need is not None else image_sent)
    sent = int(image_sent)
    if need < 0 or sent < 0:
        raise ValueError("图片数量不能为负")
    if sent > need:
        raise ValueError(f"本次送出 {sent} 张 > 需求 {need} 张，数据自相矛盾")

    keys = list(_UNVERIFIED_ORDER) if unverified is None else list(unverified)
    if font is not None:
        if font.get("status") not in ("pass", "fail", "unknown"):
            raise ValueError(f"font.status 非法：{font.get('status')!r}")
        keys = [k for k in keys if k != "font"]   # 有 check 结果就不再算"未核验"
    unknown_keys = [k for k in keys if k not in _UNVERIFIED_SPEC]
    if unknown_keys:
        raise ValueError(f"unverified 含未注册的 key：{unknown_keys}；可用 {_UNVERIFIED_ORDER}")

    return {
        "fact_version": FACT_VERSION,
        "code": code,
        "school": school,
        "fmt": fmt,
        "n_pages": n_pages,
        "words": int(words),
        "wordcount_status": wordcount_status,
        "image_sent": sent,
        "image_need": need,
        "image_mode": image_mode,
        "fig_pages": list(fig_pages or []),
        "font": font,
        "unverified": keys,
    }


def render(f) -> str:
    """把事实包渲染成固定措辞的多行文本（直接放进提示词的「程序预核事实」段）。"""
    if f.get("fact_version") != FACT_VERSION:
        raise ValueError(f"事实包版本不符：{f.get('fact_version')!r} != {FACT_VERSION!r}")

    pages = f["n_pages"] if f["fmt"] == "pdf" else _PAGES_DOCX
    if f["wordcount_status"] == "computed":
        wc = (f"{f['words']}（{_WORD_SCOPE}；细则要求正文 ≥4000）"
              f" → {word_verdict(f['words'])}")
    else:
        wc = _WORDCOUNT_UNKNOWN
    if f["image_mode"] == "page":
        img = f"含图页（≥2 图）：{len(f['fig_pages'])} 个"
    else:
        img = f"图片：共 {f['image_sent']} 张，以【章节 图N】标签随文给出"
    cover = f"共需 {f['image_need']} 张，本次送 {f['image_sent']} 张{_COVERAGE_TAIL}"

    lines = [
        f"- 队号：{f['code']}",
        f"- 参赛单位：{f['school']}（**以此为准，不得自行更改或推测**）",
        f"- 输入格式：{f['fmt']}",
        f"- 总页数：{pages}",
        f"- 全文字数：{wc}",
        f"- {img}",
        f"- 图片覆盖：{cover}",
    ]
    for key in _UNVERIFIED_ORDER:
        if key in f["unverified"]:
            name, note = _UNVERIFIED_SPEC[key]
            lines.append(f"- {name}：{note}")
    if f.get("font") is not None:
        # 字体行由 check 结果决定；上面 unverified 已把 font 摘掉，这里补在末尾固定位置
        idx = next(i for i, ln in enumerate(lines) if ln.startswith("- 图片覆盖"))
        lines.insert(idx + 1, f"- 字体字号核验：{render_font_line(f['font'])}")
    return "\n".join(lines)


_FONT_PASS = {"status": "pass",
              "observed": {"family": "仿宋", "raw": "FangSong", "size_pt": 14.0, "coverage": 0.97},
              "expected": {"family": "仿宋", "size_pt": 14.0}, "reason": ""}
_FONT_FAIL = {"status": "fail",
              "observed": {"family": "微软雅黑", "raw": "MicrosoftYaHeiUI", "size_pt": 12.0,
                           "coverage": 0.82},
              "expected": {"family": "仿宋", "size_pt": 14.0},
              "reason": "正文字体为「微软雅黑」，细则要求「仿宋」"}
_FONT_UNKNOWN = {"status": "unknown", "observed": {}, "expected": {},
                 "reason": "字体名无法识别（子集名或 CIDFont）"}

DEMOS = [
    dict(code="C001", school="示例学校", fmt="pdf", n_pages=17,
         image_sent=9, image_need=9, image_mode="page", fig_pages=[5, 6, 7], words=5653,
         font=_FONT_PASS),
    dict(code="C022", school="示例学校", fmt="docx",
         image_sent=26, image_need=26, image_mode="labeled", words=4409, font=_FONT_FAIL),
    # 真实上限：预算按上下文动态算，D006 需要 76 张，全部送出（零截断）
    dict(code="D006", school="示例学校", fmt="pdf", n_pages=106,
         image_sent=76, image_need=76, image_mode="page", fig_pages=[3, 5, 7], words=22000,
         font=_FONT_UNKNOWN),
    # 合成样本（构造值，非真实论文）：守护「被裁剪」与「字数明显不足」两个分支
    dict(code="DEMO-EDGE", school="（合成样本·非真实队伍）", fmt="pdf", n_pages=120,
         image_sent=80, image_need=95, image_mode="page", fig_pages=[2], words=2800),
]


def golden_text() -> str:
    """三种形态的标准渲染结果（含一篇被裁剪的），用于守护措辞不被悄悄改动。"""
    return "\n\n".join(render(build(**d)) for d in DEMOS) + "\n"


if __name__ == "__main__":
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "config"))
    import paths
    root = paths.GRADER
    golden = root / "contracts" / f"{FACT_VERSION}.golden.txt"

    if "--update" in sys.argv:
        golden.parent.mkdir(parents=True, exist_ok=True)
        golden.write_text(golden_text(), encoding="utf-8")
        print(f"golden 已写入 {golden}")
    elif "--check" in sys.argv:
        if not golden.exists():
            print("[FAIL] 找不到 golden 基准文件")
            sys.exit(1)
        if golden.read_text(encoding="utf-8") == golden_text():
            print(f"[OK] 事实包措辞与契约 {FACT_VERSION} 一致")
            sys.exit(0)
        print("[FAIL] 事实包措辞已被改动 —— 必须升版本号并跑回归，否则不许发布")
        sys.exit(1)
    else:
        print(golden_text())
    sys.exit(0)
