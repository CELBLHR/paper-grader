# -*- coding: utf-8 -*-
"""工具自检：不调模型，直接干跑全部确定性工具，验证没坏。

用途：每次批跑前跑一遍。彻底避免"工具一直报错但没人发现"——
inspect_document 曾因 0-based/1-based 混用对所有 PDF 报错，潜伏了十几轮才被察觉。

用法：
    python agent/selftest.py                # 自动挑 pdf/docx 各若干篇
    python agent/selftest.py <file> [...]   # 指定文件
"""
import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
for _d in ("agent", "core", "single", "experiments"):
    _p = Path(__file__).resolve().parent.parent / _d
    if _p.exists():
        sys.path.insert(0, str(_p))
import grading_agent as ga  # noqa: E402

ROOT = ga.ROOT.parent.parent
INPUT = ROOT / "data/inputs"


def pick_samples(limit=6):
    """挑几篇代表性论文：pdf 有图 / pdf 无图 / docx。跳过 Word 临时锁文件。"""
    pdfs, docxs = [], []
    for p in INPUT.rglob("*"):
        if not p.is_file() or p.name.startswith(("~$", ".")):
            continue
        suf = p.suffix.lower()
        if suf == ".pdf" and len(pdfs) < limit:
            pdfs.append(p)
        elif suf == ".docx" and len(docxs) < limit // 2:
            docxs.append(p)
        if len(pdfs) >= limit and len(docxs) >= limit // 2:
            break
    return pdfs + docxs


def check_one(path: Path):
    """跑一遍所有工具，返回 [(工具, 是否通过, 摘要)]。"""
    out = []
    try:
        ctx = ga.PaperContext(path)
    except Exception as e:  # noqa: BLE001
        return [("PaperContext", False, f"{type(e).__name__}: {e}")]

    def run(name, fn, *a, **kw):
        try:
            text, image = fn(ctx, *a, **kw)
            if "工具内部错误" in str(text):
                out.append((name, False, str(text)[:120]))
                return None
            out.append((name, True, str(text)[:90].replace("\n", " ")))
            return text
        except Exception as e:  # noqa: BLE001
            out.append((name, False, f"{type(e).__name__}: {e}"))
            return None

    insp = run("inspect_document", ga.tool_inspect)
    if insp:
        try:
            d = json.loads(insp)
            need = ["format", "chars"]
            missing = [k for k in need if k not in d]
            if path.suffix.lower() == ".pdf":
                missing += [k for k in ("pages", "pages_with_images", "figure_pages")
                            if k not in d]
            if missing:
                out.append(("inspect_schema", False, f"缺字段 {missing}"))
            else:
                out.append(("inspect_schema", True, "字段齐全"))
        except json.JSONDecodeError:
            out.append(("inspect_schema", False, "返回不是合法 JSON"))

    run("read_text", ga.tool_read_text, part="1-20")
    run("count_words", ga.tool_count_words)
    run("count_words(range)", ga.tool_count_words, start=1, end=50)
    run("search_text", ga.tool_search_text, pattern="图|表")

    if path.suffix.lower() == ".docx":
        run("list_figures", ga.tool_list_figures)
        figs = ctx.figures
        if figs:
            run("view_figure", ga.tool_view_figure, id=1)
    else:
        run("view_page", ga.tool_view_page, n=1)
        if ctx.structure.get("figure_pages"):
            run("view_page(fig)", ga.tool_view_page,
                n=ctx.structure["figure_pages"][0])
    return out


def main():
    files = [Path(a) for a in sys.argv[1:]] or pick_samples()
    if not files:
        print("找不到样本")
        return 1
    total = fails = 0
    print(f"工具自检：{len(files)} 篇\n")
    for f in files:
        print(f"=== {f.name[:56]}")
        try:
            rows = check_one(f)
        except Exception:  # noqa: BLE001
            print(traceback.format_exc())
            fails += 1
            continue
        for name, ok, msg in rows:
            total += 1
            if not ok:
                fails += 1
            print(f"  {'[OK  ]' if ok else '[FAIL]'} {name:<20} {msg}")
        print()
    print(f"合计 {total} 项，失败 {fails} 项")
    if fails:
        print("!! 有工具不可用，先修再跑批，否则整批结果不可信")
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
