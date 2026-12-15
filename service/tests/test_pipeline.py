# -*- coding: utf-8 -*-
"""管线级回归：服务侧对 agent 判分链路的全部依赖点。

**不调用模型、不花 token。**用桩函数替换 `grading_agent.run`，验证：
  1. agent 模块可导入、`run` 签名符合预期
  2. `pipeline.grade()` 的超预算逐级升级逻辑（500k → 1000k → 1500k）与 `infra_error` 重试
  3. `has_score()` 的铁律：只有 status==ok 且有分才算有分
  4. `no_score_reason()` 给得出人话原因
  5. `verify()` 能校验一份真实报告（从细则动态生成）
  6. `render_pdf()` 能出有效 PDF

用法：python tests/test_pipeline.py
"""
import shutil
import sys
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE))
from app import pipeline  # noqa: E402

OK = BAD = 0
TAG = "selftest"


def check(cond, msg):
    global OK, BAD
    if cond:
        OK += 1
        print(f"  [OK]   {msg}")
    else:
        BAD += 1
        print(f"  [FAIL] {msg}")


def fake_res(status="ok", total=88.0, **kw):
    base = {"status": status, "total": None, "note": "", "steps": 34, "calls": 30,
            "tokens": 208_000, "elapsed_s": 150.0,
            "billing": {"usd_peak": 0.083},
            "font_status": "pass", "report_path": None, "trace_path": None,
            "run_dir": None, "run_id": "r1", "config_hash": "x"}
    base.update(kw)
    if status == "ok" and "total" not in kw:
        base["total"] = total
    return base


def main():
    if not pipeline.paths.BASELINE_MANIFEST.exists():
        print("跳过：缺少私有名单（公开仓库不含真实参赛队信息）")
        return 0
    wd = pipeline.work_dir(TAG, "C001")
    calls = []
    real_run = None
    try:
        print("① agent 模块")
        import inspect

        import grading_agent as ga
        sig = inspect.signature(ga.run)
        params = set(sig.parameters)
        check({"paper", "max_steps", "max_tokens", "max_images", "label"} <= params,
              f"run 签名含必要参数（{len(params)} 个）")
        check(hasattr(ga, "verify"), "grading_agent.verify 可用")
        check(pipeline.BASE_TOKENS == 500_000
              and pipeline.RETRY_BUDGETS == (1_000_000, 1_500_000)
              and pipeline.RETRY_TOKENS == 1_500_000,
              "预算常量 500k / (1000k, 1500k)")

        print("② grade() 的超预算逐级升预算（用桩，不花钱）")
        real_run = ga.run

        def stub_one_up(paper, **kw):
            calls.append(kw.get("max_tokens"))
            if len(calls) == 1:
                return fake_res(status="over_budget", note="超预算")
            return fake_res(status="ok", **{"total": 77.0})

        ga.run = stub_one_up
        r = pipeline.grade(Path("x.pdf"), label="C001")
        check(calls == [500_000, 1_000_000], f"超支升到 1000k 成功即停（实际 {calls}）")
        check(r["status"] == "ok" and r["total"] == 77.0, "二档重试后拿到分数")
        check(r.get("retried_budget") == 1_000_000, "结果里标了 retried_budget=1000k")

        calls.clear()

        def stub_two_up(paper, **kw):
            calls.append(kw.get("max_tokens"))
            if len(calls) <= 2:
                return fake_res(status="over_budget", note="超预算")
            return fake_res(status="ok", **{"total": 81.0})

        ga.run = stub_two_up
        r = pipeline.grade(Path("x.pdf"), label="C001")
        check(calls == [500_000, 1_000_000, 1_500_000],
              f"连续超支依次用 500k、1000k、1500k 重试（实际 {calls}）")
        check(r["status"] == "ok" and r["total"] == 81.0, "三档重试后拿到分数")
        check(r.get("retried_budget") == 1_500_000, "结果里标了 retried_budget=1500k")

        calls.clear()

        def stub_all_over(paper, **kw):
            calls.append(kw.get("max_tokens"))
            return fake_res(status="over_budget", note="仍超预算")

        ga.run = stub_all_over
        r = pipeline.grade(Path("x.pdf"), label="C001")
        check(calls == [500_000, 1_000_000, 1_500_000],
              f"三档全超后停止，不再无限加码（实际 {calls}）")
        check(pipeline.has_score(r) is False and r["status"] == "over_budget",
              "三档仍超预算时保持 over_budget 无分")

        calls.clear()

        def stub_ok(paper, **kw):
            calls.append(kw.get("max_tokens"))
            return fake_res()

        ga.run = stub_ok
        pipeline.grade(Path("x.pdf"), label="C001")
        check(calls == [500_000], "正常情况只调一次 500k（不升档）")

        print("③ 无分铁律")
        check(pipeline.has_score(fake_res()) is True, "ok 且有分 → 有分")
        check(pipeline.INFRA_ERROR in pipeline.NO_SCORE_STATUSES, "infra_error 已纳入 NO_SCORE_STATUSES")
        for st in pipeline.NO_SCORE_STATUSES:
            check(pipeline.has_score(fake_res(status=st)) is False, f"{st} → 无分")
        check(pipeline.has_score({"status": "ok", "total": None}) is False,
              "ok 但 total 为空 → 无分（不允许用 0 填充）")
        for st in pipeline.NO_SCORE_STATUSES:
            reason = pipeline.no_score_reason(fake_res(status=st, note="细节"))
            check("细节" in reason and len(reason) > 6, f"{st} 的原因是人话：{reason[:24]}")

        print("③ 失败归类（我们的故障不能看起来像参赛队的问题）")
        cases = [
            ({"status": "ok", "total": 88}, pipeline.K_OK),
            ({"status": "infra_error", "note": "连续网络失败：URLError"}, pipeline.K_INFRA),
            ({"status": "infra_error", "note": "模型连续 4 步未调用工具"}, pipeline.K_INFRA),
            ({"status": "invalid", "note": "材料无法解析：docx 无法解析"}, pipeline.K_MATERIAL),
            ({"status": "invalid", "note": "连续网络失败：URLError: SSL UNEXPECTED_EOF"}, pipeline.K_INFRA),
            ({"status": "invalid", "note": "连续调用失败：HTTP 500"}, pipeline.K_INFRA),
            ({"status": "over_budget", "note": "超预算"}, pipeline.K_BUDGET),
            ({"status": "failed_verify", "note": "总分不符"}, pipeline.K_VERIFY),
            ({"status": "degraded", "note": "工具失败"}, pipeline.K_DEGRADED),
        ]
        for res, want in cases:
            got = pipeline.classify(res)
            check(got == want, f"{res['status']}:{res.get('note', '')[:16]} → {got}")
        for infra in (
            {"status": "infra_error", "note": "连续调用失败：HTTP 502"},
            {"status": "invalid",
             "note": "连续网络失败：URLError: <urlopen error [SSL: UNEXPECTED_EOF_WHILE_READING]"},
        ):
            reason = pipeline.no_score_reason(infra)
            check("网络" in reason and "补交" not in reason,
                  f"网络故障({infra['status']})的原因里不出现「补交 PDF」：{reason[:40]}")

        print("③.5 基础设施故障（infra_error）自动同预算重跑一次（用桩）")
        calls.clear()

        def stub_flaky_new(paper, **kw):
            calls.append(kw.get("max_tokens"))
            if len(calls) == 1:
                return {"status": "infra_error",
                        "note": "连续网络失败：URLError: SSL UNEXPECTED_EOF", "total": None}
            return fake_res(status="ok", total=66.0)

        ga.run = stub_flaky_new
        r = pipeline.grade(Path("x.pdf"), label="C001")
        check(calls == [500_000, 500_000], f"infra_error 同预算重跑一次（实际 {calls}）")
        check(r["status"] == "ok" and r.get("retried_infra") is True, "重跑成功并标了 retried_infra")

        calls.clear()

        def stub_flaky_then_over(paper, **kw):
            calls.append(kw.get("max_tokens"))
            if len(calls) == 1:
                return {"status": "infra_error", "note": "连续调用失败：HTTP 500", "total": None}
            if len(calls) == 2:
                return fake_res(status="over_budget", note="超预算")
            return fake_res(status="ok", total=79.0)

        ga.run = stub_flaky_then_over
        r = pipeline.grade(Path("x.pdf"), label="C001")
        check(calls == [500_000, 500_000, 1_000_000],
              f"infra_error 重试后遇超支继续升档（实际 {calls}）")
        check(r["status"] == "ok" and r.get("retried_infra") is True
              and r.get("retried_budget") == 1_000_000,
              "同时记录 retried_infra 与 retried_budget")

        print("③.6 材料问题不重跑（重跑也没用，白花钱）")
        calls.clear()

        def stub_material(paper, **kw):
            calls.append(kw.get("max_tokens"))
            return {"status": "invalid", "note": "材料无法解析：docx 损坏", "total": None}

        ga.run = stub_material
        pipeline.grade(Path("x.pdf"), label="C001")
        check(calls == [500_000], f"材料问题只调一次（实际 {calls}）")

        ga.run = real_run
        real_run = None

        print("④ verify() 与 render_pdf()")
        md = wd / "selftest.评分报告.md"
        md.write_text(sample_report(pipeline.DEFAULT_RUBRIC), encoding="utf-8")
        okv, errs, total = pipeline.verify(md, "pass")
        check(okv, f"合规报告二次校验通过（总分 {total}）" + ("" if okv else f"：{errs[:2]}"))
        pdf = pipeline.render_pdf(md, wd / "selftest.评分报告.pdf")
        check(pdf.exists() and pdf.stat().st_size > 1000, f"PDF 已生成（{pdf.stat().st_size} 字节）")
        import pymupdf
        d = pymupdf.open(pdf)
        check(d.page_count >= 1, f"PDF 页数 {d.page_count}")
        d.close()
    finally:
        if real_run is not None:
            import grading_agent as ga
            ga.run = real_run
        shutil.rmtree(pipeline.paths.SERVICE_WORK / TAG, ignore_errors=True)

    print(f"\n通过 {OK} 项，失败 {BAD} 项")
    return 0 if BAD == 0 else 1


def sample_report(rubric_id: str):
    """从细则里生成一份结构合法、分数自洽的最小报告。"""
    import yaml
    p = pipeline.paths.GRADER / "rubrics" / f"{rubric_id}.yaml"
    r = yaml.safe_load(p.read_text(encoding="utf-8"))
    rows, total = "", 0
    for it in r["structure"]["indicators"]:
        score = it["bands"]["优"][1]
        total += score
        rows += f"| {it['code']} {it['name']} | {score} | {it['full']} | 优 | 测试 |\n"
    return f"""# 《技术报告》评分报告

## 一、二级指标评分明细表

| 指标 | 得分 | 满分 | 档位 | 依据 |
|---|---|---|---|---|
{rows}

| **总分** | **{total}** | **{r['total']}** |

## 二、分散点

略。
"""


if __name__ == "__main__":
    sys.exit(main())
