# -*- coding: utf-8 -*-
"""报告展示层自测：表头生成 / META 解析 / PDF 渲染。

背景：agent 的输出契约是「七节 ##」，标题与队伍信息放在末行 META（给机器读）。
人看的 PDF 由服务端补表头——这里守住的正是这一段。

用法：python tests/test_reports.py
"""
import shutil
import sys
import tempfile
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import pipeline, reports  # noqa: E402

OK = BAD = 0


def check(cond, msg):
    global OK, BAD
    if cond:
        OK += 1
        print(f"  [OK]   {msg}")
    else:
        BAD += 1
        print(f"  [FAIL] {msg}")


AGENT_MD = """## 一、二级指标评分明细表

| 二级指标 | 满分 | 得分 |
| --- | ---: | ---: |
| A1 数据采集 | 12 | 10 |

## 七、最终结论

总分 66 分。

META|title=赛车方向盘轻量化设计|school=文档自称大学|total=66
"""


def main():
    tmp = Path(tempfile.mkdtemp(prefix="reports_test_"))
    try:
        print("① META 解析")
        meta = reports.parse_meta(AGENT_MD)
        check(meta.get("title") == "赛车方向盘轻量化设计", f"title={meta.get('title')}")
        check(meta.get("total") == "66", f"total={meta.get('total')}")

        print("② 表头生成")
        h = reports.md_for_human(AGENT_MD, code="C001", school="示例甲大学",
                                 total=66.0, date="2026-12-07")
        head = [l for l in h.splitlines() if l.strip()][:2]
        check(head[0] == "# 《技术报告》评分报告", f"首行是标题：{head[0]}")
        check("**队号**：C001" in head[1], "含队号")
        check("**参赛单位**：示例甲大学" in head[1],
              "学校用台账（不是文档里自称的）")
        check("**作品名称**：赛车方向盘轻量化设计" in head[1], "作品名取自 META.title")
        check("**总分**：66" in head[1] and "66.0" not in head[1], "总分格式 66 而不是 66.0")
        check("**评分日期**：2026-12-07" in head[1], "含评分日期")

        print("③ META 行不给人看")
        check("META|" not in h, "渲染文本里没有 META 行")
        check("## 一、二级指标评分明细表" in h, "正文各节完整保留")

        print("④ 幂等：已有标题不再补")
        already = "# 《技术报告》评分报告\n\n## 一、table\n"
        check(reports.md_for_human(already, code="C001") == already.strip(),
              "已带 `# ` 标题时不重复补")

        print("⑤ 台账缺失时回落到 META")
        h2 = reports.md_for_human(AGENT_MD, code="C001", school="", total=None)
        check("**参赛单位**：文档自称大学" in h2, "学校回落到 META.school")

        print("⑥ PDF 渲染（含表头、无 META）")
        md = tmp / "r.md"
        md.write_text(AGENT_MD, encoding="utf-8")
        pdf = tmp / "r.pdf"
        pipeline.render_pdf(md, pdf, text=h)
        check(pdf.exists() and pdf.stat().st_size > 1000, f"PDF 已生成（{pdf.stat().st_size} 字节）")
        import pymupdf
        d = pymupdf.open(pdf)
        txt = d[0].get_text()
        d.close()
        check("评分报告" in txt, "PDF 首页有标题")
        check("C001" in txt and "示例甲大学" in txt, "PDF 首页有队号与单位")
        check("META|" not in txt, "PDF 里没有 META 行")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n通过 {OK} 项，失败 {BAD} 项")
    return 0 if BAD == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
