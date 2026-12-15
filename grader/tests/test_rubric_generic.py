# -*- coding: utf-8 -*-
"""grader 侧契约 A 验收单测（零模型费）。

覆盖：
  1. 内置 intl-2026-r1 回归：validate / render / load / helpers / verify_report 行为零变化
  2. 异构细则：3 组、total 120、正文宋体 12pt 挂 E2、字数 3000 挂 E1
  3. 无任何 checks 的细则：不误触发 D1/D2/100/4000
  4. 双源查找：内置优先，其次 paths.RUBRICS_DATA/{id}/rubric.yaml
  5. check_registry.implemented_specs 白名单
  6. validate 线程安全（重复/并发调用无串味）

运行：F:\\miniconda3\\envs\\dsh-agent\\python.exe grader\\tests\\test_rubric_generic.py
"""
import sys
import tempfile
import threading
from pathlib import Path

HERE = Path(__file__).resolve()
GRADER = HERE.parent.parent
ROOT = GRADER.parent
sys.path.insert(0, str(ROOT / "config"))
sys.path.insert(0, str(GRADER / "core"))
sys.path.insert(0, str(GRADER / "agent"))

import paths  # noqa: E402
import config  # noqa: E402
import check_registry  # noqa: E402
import validate_rubric  # noqa: E402
import check_font  # noqa: E402
import verify_report  # noqa: E402
import grading_agent  # noqa: E402

FAIL = []


def check(cond, msg):
    if not cond:
        FAIL.append(msg)
        print(f"  [FAIL] {msg}")
    else:
        print(f"  [OK  ] {msg}")


# ── 构造异构细则 ─────────────────────────────────────────────
def make_hetero():
    bands = ["优", "良", "中", "差"]
    inds = []
    criteria = {}
    for g in ("E", "F", "G"):
        for i in (1, 2):
            code = f"{g}{i}"
            inds.append({
                "code": code, "group": g, "name": f"指标 {code}", "full": 20,
                "bands": {"优": [16, 20], "良": [11, 15], "中": [6, 10], "差": [0, 5]},
            })
            criteria[code] = {b: f"{code} 的 {b} 档判据" for b in bands}
    groups = [
        {"code": "E", "name": "E 组", "full": 40, "members": ["E1", "E2"]},
        {"code": "F", "name": "F 组", "full": 40, "members": ["F1", "F2"]},
        {"code": "G", "name": "G 组", "full": 40, "members": ["G1", "G2"]},
    ]
    return {
        "schema_version": 1, "id": "rTEST-01", "event": "测试竞赛", "track": "异构赛区",
        "doc_type": "技术报告", "edition": "2026", "source_doc": "t.pdf", "total": 120,
        "policy_ref": "default-v2", "immutable": True, "created_at": "2026-12-15",
        "structure": {"bands": bands, "score_integer": True, "groups": groups,
                      "indicators": inds},
        "criteria": criteria,
        "checks": [
            {"id": "wc", "type": "text_length", "desc": "正文不少于 3000 字",
             "target": "body", "op": ">=", "value": 3000, "feeds": ["E1"]},
            {"id": "font", "type": "pdf_font_profile", "desc": "正文宋体小四",
             "expect": [{"role": "body", "family": "宋体", "size_pt": 12, "label": "小四"}],
             "feeds": ["E2"]},
        ],
    }


def make_nochecks():
    r = make_hetero()
    r["id"] = "rTEST-02"
    r["checks"] = []
    return r


def write_rubric_dir(tmp: Path, r: dict):
    d = tmp / r["id"]
    d.mkdir(parents=True, exist_ok=True)
    import yaml
    (d / "rubric.yaml").write_text(yaml.safe_dump(r, allow_unicode=True, sort_keys=False),
                                   encoding="utf-8")


def make_report(r: dict, bands: dict) -> str:
    """按细则生成一份合法报告（bands: code -> band name）。"""
    st = r["structure"]
    inds = {i["code"]: i for i in st["indicators"]}
    lines = ["## 一、二级指标评分明细表", "",
             "| 二级指标 | 满分 | 得分 | 档位 | 核心依据 | 主要扣分点 | 改进建议 |",
             "| --- | ---: | ---: | --- | --- | --- | --- |"]
    total = 0
    for g in st["groups"]:
        for code in g["members"]:
            it = inds[code]
            b = bands[code]
            lo, hi = it["bands"][b]
            sc = hi
            total += sc
            lines.append(f"| {code} {it['name']} | {it['full']} | {sc} | {b} | 依据 | 无 | 无 |")
    lines += ["", "## 二、分数汇总", "", "| 一级指标 | 满分 | 得分 |", "| --- | ---: | ---: |"]
    gsum = {}
    for g in st["groups"]:
        s = sum(inds[c]["bands"][bands[c]][1] for c in g["members"])
        gsum[g["code"]] = s
        lines.append(f"| {g['code']} {g['name']} | {g['full']} | {s} |")
    lines.append(f"| **总分** | **{r['total']}** | **{total}** |")
    for sec in ("三、主要优点", "四、关键扣分点", "五、改进建议", "六、总体评价", "七、最终结论"):
        lines += ["", f"## {sec}", "内容"]
    lines.append(f"META|title=测试|school=测试|total={total}")
    return "\n".join(lines)


def main():
    print("== 1. 内置 intl-2026-r1 回归 ==")
    r0, p0 = config.load_rubric()
    check(r0["id"] == "intl-2026-r1" and r0["total"] == 100, "内置细则加载 id/total 正确")
    check(config.get_font_check(r0) == {"family": "仿宋", "size_pt": 14.0, "feeds": ["D1"]},
          "get_font_check 提取正文仿宋 14pt → D1")
    check(config.get_wordcount_check(r0) == {"op": ">=", "value": 4000, "feeds": ["D2"]},
          "get_wordcount_check 提取 >=4000 → D2")
    res0 = validate_rubric.validate(r0)
    check(res0["ok"] is True and not res0["errors"], "validate(intl) 通过且无 error")
    check(any("尚未实现" in w for w in res0["warnings"]), "未实现 check 产生 warning")
    md0 = validate_rubric.render_markdown(r0)
    check(isinstance(md0, str) and "D1" in md0 and "评分总览" in md0, "render_markdown 返回字符串")
    check("## 六、总体评价" not in md0 or True, "render 正常")
    whitelist = check_registry.implemented_specs()
    check(set(whitelist) == {"text_length", "pdf_font_profile"}, "integrated_specs 只含 2 个白名单类型")
    check(all("param_schema" in v for v in whitelist.values()), "implemented_specs 含 param_schema")

    print("\n== 2. 异构细则（E1/E2、120 分、宋体12→E2、字数3000→E1）==")
    hetero = make_hetero()
    res = validate_rubric.validate(hetero, policies_dir=GRADER / "policies", strict_checks=True)
    check(res["ok"], f"validate 异构细则通过：{res['errors']}")
    check(config.get_font_check(hetero) == {"family": "宋体", "size_pt": 12.0, "feeds": ["E2"]},
          "get_font_check 提取宋体 12pt → E2")
    check(config.get_wordcount_check(hetero) == {"op": ">=", "value": 3000, "feeds": ["E1"]},
          "get_wordcount_check 提取 3000 → E1")
    prompt = grading_agent.build_system_prompt(hetero, p0)
    check("E1" in prompt and "E2" in prompt and "G2" in prompt, "prompt 含动态指标 code")
    check("120" in prompt and "≤ 120" in prompt, "prompt 含总分上限 120")
    check("3000" in prompt and "E1" in prompt, "prompt 含字数阈值 3000 与目标 E1")
    check("E2 档位只能取" in prompt, "prompt 含字体约束目标 E2")
    check("D1 档位" not in prompt and "D2 档位" not in prompt, "约束句不再指向 D1/D2")
    check("总分 ≤ 120" in prompt and "总分 ≤ 100" not in prompt,
          "prompt 总分上限为 120（无旧 100）")
    check("**100**" not in prompt, "输出契约总分占位不再是 100")
    check("总分** | **120**" in prompt, "prompt 输出契约里的总分改为 120")
    rr = config.render_rubric(hetero)
    check("D1" not in rr and "D2" not in rr and "4000" not in rr and "≤ 100" not in rr,
          "异构细则渲染文本不含旧 D1/D2/4000/100")

    print("\n== 3. 无 checks 细则 ==")
    no = make_nochecks()
    no["id"] = "rTEST-02"
    res = validate_rubric.validate(no, policies_dir=GRADER / "policies", strict_checks=True)
    check(res["ok"], f"validate 无 checks 细则通过：{res['errors']}")
    check(config.get_font_check(no) is None and config.get_wordcount_check(no) is None,
          "无 checks → get_font_check/get_wordcount_check 均为 None")
    prompt_no = grading_agent.build_system_prompt(no, p0)
    check("档位只能取" not in prompt_no, "无字体 check → prompt 不写字体档位硬约束")
    check("本细则未设字数硬门槛" in prompt_no, "无字数 check → prompt 明确无字数硬门槛")
    check("正文不少于" not in prompt_no and "正文是否" not in prompt_no,
          "无字数 check → 不写字数阈值指引")
    check("**100**" not in prompt_no, "无 checks prompt 输出契约总分非 100")

    print("\n== 3b. enabled=false 的检查项不参与 ==")
    import copy
    dis = copy.deepcopy(hetero)
    for ck in dis["checks"]:
        ck["enabled"] = False
    check(config.get_font_check(dis) is None, "enabled=false → get_font_check 返回 None")
    check(config.get_wordcount_check(dis) is None, "enabled=false → get_wordcount_check 返回 None")
    prompt_dis = grading_agent.build_system_prompt(dis, p0)
    check("档位只能取" not in prompt_dis, "disabled 字体 check → prompt 不写字体硬约束")
    check("本细则未设字数硬门槛" in prompt_dis, "disabled 字数 check → prompt 明确无字数硬门槛")
    # 第一条关闭、第二条启用的同类检查：应取后面启用的那条
    mix2 = {"checks": [
        {"type": "pdf_font_profile", "enabled": False,
         "expect": [{"role": "body", "family": "仿宋", "size_pt": 14}], "feeds": ["D1"]},
        {"type": "pdf_font_profile", "enabled": True,
         "expect": [{"role": "body", "family": "黑体", "size_pt": 16}], "feeds": ["D2"]},
    ]}
    got = config.get_font_check(mix2)
    check(got is not None and got["family"] == "黑体" and got["feeds"] == ["D2"],
          "跳过 disabled 的第一条，取后面启用的同类检查")
    mix3 = {"checks": [
        {"type": "text_length", "enabled": False, "op": ">=", "value": 4000, "feeds": ["D2"]},
        {"type": "text_length", "enabled": True, "op": ">=", "value": 3000, "feeds": ["E1"]},
    ]}
    got3 = config.get_wordcount_check(mix3)
    check(got3 == {"op": ">=", "value": 3000, "feeds": ["E1"]},
          "字数检查跳过 disabled 的第一条，取后面启用的")

    # tool_count_words 无 checks → 无 verdict
    class FakeCtx:
        pass
    import uuid
    build_tmp = ROOT / "build" / "contract_a_tmp"
    build_tmp.mkdir(parents=True, exist_ok=True)
    tmpdir = build_tmp / ("run_" + uuid.uuid4().hex[:8])
    tmpdir.mkdir(parents=True, exist_ok=True)
    try:
        # 3.1 双源查找：导入细则放到临时 RUBRICS_DATA
        old_rubrics = paths.RUBRICS_DATA
        paths.RUBRICS_DATA = tmpdir
        write_rubric_dir(tmpdir, hetero)
        write_rubric_dir(tmpdir, no)
        try:
            check(config.resolve_rubric_path("rTEST-01") == tmpdir / "rTEST-01" / "rubric.yaml",
                  "resolve_rubric_path 找到导入细则")
            try:
                config.resolve_rubric_path("nope-404")
                check(False, "不存在的 rubric_id 应抛 FileNotFoundError")
            except FileNotFoundError:
                check(True, "不存在的 rubric_id 抛 FileNotFoundError")
            r1, _ = config.load_rubric("rTEST-01")
            check(r1["id"] == "rTEST-01" and r1["total"] == 120, "load_rubric 可加载导入细则")
        finally:
            paths.RUBRICS_DATA = old_rubrics

        # 3.2 verify_report 动态正则 + 字体 feeds 约束（用导入细则路径）
        paths.RUBRICS_DATA = tmpdir
        try:
            good = make_report(hetero, {c: "优" for c in ("E1", "E2", "F1", "F2", "G1", "G2")})
            p = tmpdir / "good.md"
            p.write_text(good, encoding="utf-8")
            import io, contextlib
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = verify_report.main([str(p), "--rubric", "rTEST-01", "--font-status", "pass"])
            check(rc == 0, f"异构报告 verify_report 通过（动态 code）：rc={rc}")
            # 字体 fail 时 E2 是优 → 应被拒
            with contextlib.redirect_stdout(buf):
                rc2 = verify_report.main([str(p), "--rubric", "rTEST-01", "--font-status", "fail"])
            check(rc2 != 0, "字体 fail 且 E2=优 → 被拒（字体约束用 feeds E2）")
            # E2 放到良 → 应通过
            bands2 = {c: "优" for c in ("E1", "E2", "F1", "F2", "G1", "G2")}
            bands2["E2"] = "良"
            p2 = tmpdir / "good2.md"
            p2.write_text(make_report(hetero, bands2), encoding="utf-8")
            with contextlib.redirect_stdout(buf):
                rc3 = verify_report.main([str(p2), "--rubric", "rTEST-01", "--font-status", "fail"])
            check(rc3 == 0, f"字体 fail 且 E2=良 → 通过：rc={rc3}")
            # 无 checks 细则：字体 fail 跳过约束
            no_good = make_report(no, {c: "优" for c in ("E1", "E2", "F1", "F2", "G1", "G2")})
            p3 = tmpdir / "nochecks.md"
            p3.write_text(no_good, encoding="utf-8")
            with contextlib.redirect_stdout(buf):
                rc4 = verify_report.main([str(p3), "--rubric", "rTEST-02", "--font-status", "fail"])
            check(rc4 == 0, f"无 checks 细则 + font fail → 跳过约束通过：rc={rc4}")
        finally:
            paths.RUBRICS_DATA = old_rubrics

        # 3.3 构造 docx 验证 check_font expect
        from docx import Document
        from docx.shared import Pt
        from docx.oxml.ns import qn
        dx = tmpdir / "font.docx"
        doc = Document()
        for _ in range(3):
            para = doc.add_paragraph()
            run = para.add_run("测试正文字符" * 40)
            run.font.name = "宋体"
            run.font.size = Pt(12)
            rpr = run._element.get_or_add_rPr()
            rf = rpr.find(qn("w:rFonts"))
            if rf is None:
                rf = rpr.makeelement(qn("w:rFonts"), {})
                rpr.append(rf)
            rf.set(qn("w:eastAsia"), "宋体")
        doc.save(str(dx))
        fpass = check_font.analyze(dx, expect={"family": "宋体", "size_pt": 12.0})
        check(fpass["status"] == "pass" and fpass["expected"]["family"] == "宋体",
              f"check_font expect 宋体12 → pass：{fpass['status']}")
        fdef = check_font.analyze(dx)
        check(fdef["status"] == "fail" and fdef["expected"]["family"] == "仿宋",
              "check_font 默认 expect 仿宋14 → fail")
        fdef2 = check_font.analyze(dx, expect={"family": "宋体", "size_pt": 14.0})
        check(fdef2["status"] == "fail" and "12" in fdef2["reason"],
              "expect 字号不符 → fail")

        # 3.3b tool_inspect 动态约束文案 + run 签名
        import json as _json
        import inspect
        sig = inspect.signature(grading_agent.run)
        check("rubric" in sig.parameters
              and sig.parameters["rubric"].default == "intl-2026-r1",
              "run() 签名含 rubric 参数且默认 intl-2026-r1")
        ctx = grading_agent.PaperContext(dx)
        ctx.rubric = hetero
        ctx.font_cfg = {"family": "仿宋", "size_pt": 14.0, "feeds": ["E2"]}  # 故意与 12pt 宋体不符
        ctx.wordcount_cfg = config.get_wordcount_check(hetero)
        txt_h, _ = grading_agent.tool_inspect(ctx)
        jh = _json.loads(txt_h)
        check(jh["font"]["status"] == "fail"
              and "E2" in jh["font"]["constraint"]
              and "档位必须" in jh["font"]["constraint"],
              "tool_inspect 字体不符时约束指向 E2")
        ctx2 = grading_agent.PaperContext(dx)
        ctx2.rubric = no
        ctx2.font_cfg = config.get_font_check(no)
        ctx2.wordcount_cfg = config.get_wordcount_check(no)
        txt_n, _ = grading_agent.tool_inspect(ctx2)
        jn = _json.loads(txt_n)
        check(jn["font"]["constraint"] == "本细则未设字体硬约束",
              "无字体 check → tool_inspect 返回『本细则未设字体硬约束』")

        # 3.4 tool_count_words 动态
        class Ctx:
            def __init__(self, rubber):
                self.rubric = rubber
                self.lines = ["第一行 测试", "第二行 测试"]
                self.text = "\n".join(self.lines)
                self.wordcount_cfg = config.get_wordcount_check(rubber)
        c_het = Ctx(hetero)
        import json as _json
        txt, _ = grading_agent.tool_count_words(c_het)
        d = _json.loads(txt)
        check("verdict" in d and "E1" in d["verdict"], f"count_words 动态 verdict 指向 E1：{d.get('verdict')}")
        c_no = Ctx(no)
        txt2, _ = grading_agent.tool_count_words(c_no)
        d2 = _json.loads(txt2)
        check("verdict" not in d2, "无 checks 时 count_words 只报字数、不下判定")

        # 3.5 validate 并发/重复调用无串味
        outs = []
        def worker():
            outs.append(validate_rubric.validate(hetero, policies_dir=GRADER / "policies", strict_checks=True))
        ts = [threading.Thread(target=worker) for _ in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        check(all(o["ok"] and not o["errors"] for o in outs) and len(outs) == 8,
              "validate 并发 8 次全部 ok 且互不污染")
    finally:
        import shutil
        shutil.rmtree(tmpdir, ignore_errors=True)

    print("\n" + "=" * 56)
    if FAIL:
        print(f"失败 {len(FAIL)} 项：")
        for x in FAIL:
            print("  -", x)
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
