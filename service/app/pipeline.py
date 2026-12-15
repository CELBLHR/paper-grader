# -*- coding: utf-8 -*-
"""判分链路适配层：把「一篇论文 → 一次 agent 循环 → 一份报告」包成服务可调用的函数。

**2026-12-06 起主力链路换成 agent loop**（`grader/agent/`）。
本文件是服务侧唯一与判分实现耦合的地方：
    将来若再换链路（或回退），只改这里，状态机、API、界面都不用动。

只保留三件事：
    grade(paper, label)      调 agent，含「基础设施故障重试 + 超预算逐级升级」
    verify(md, font_status)  agent 内部已校验过，这里做二次校验
    render_pdf(md, pdf)      报告 md → 横向 A4 PDF

被删掉的（agent 内部自己做，服务侧不要再做）：
    预渲染图片 / 抽图落盘 / 拼提示词 / 调模型 / 字体预检
"""

import sys
from pathlib import Path

import paths

# 复用判分内核（报告 PDF 渲染器已内置为 app/pdf_render.py，不再依赖外部 skill 目录）
sys.path.insert(0, str(paths.GRADER_CORE))
sys.path.insert(0, str(paths.GRADER_AGENT))

import grading_agent as ga  # noqa: E402
import verify_report as vr  # noqa: E402

from . import pdf_render as md_to_pdf_rl  # noqa: E402

DEFAULT_RUBRIC = "intl-2026-r1"

# 单篇预算（对齐 grader/agent/run_batch.py，2026-12-07 契约）：
# 默认 500k 覆盖多数重图论文；超预算时按 2× / 3× 逐级升至 1M / 1.5M（覆盖 D006 等 100+ 页长文）。
BASE_TOKENS = 500_000
RETRY_BUDGETS = (1_000_000, 1_500_000)
RETRY_TOKENS = RETRY_BUDGETS[-1]   # 兼容别名：指向最高重试预算档（1.5M）
MAX_STEPS = 100

# agent 返回的 status → 服务端怎么处理
OK = "ok"
INVALID = "invalid"              # 材料无法解析（损坏 docx / .doc），0 步就返回，不花钱
INFRA_ERROR = "infra_error"      # 网络/API 连续失败或模型连续不调工具（我们的问题，可同预算重试）
DEGRADED = "degraded"            # 核心工具失败
OVER_BUDGET = "over_budget"      # 超出计算预算（可逐级升预算重试）
FAILED_VERIFY = "failed_verify"  # 交卷但硬校验不过

# 只有 ok 才有分数。其余一律「无分 + 原因」，不允许用 0 分或估算分填充。
NO_SCORE_STATUSES = {INVALID, INFRA_ERROR, DEGRADED, OVER_BUDGET, FAILED_VERIFY}

# ── 失败归类 ────────────────────────────────────────────────────────────
# 新版 agent 已把网络/接口异常拆为独立 status="infra_error"（见 grading_agent.py:653）。
# 同时保留对旧版 agent 的兼容：早期版本曾把网络故障也标为 invalid，因此仅在
# note 以「材料无法解析」开头时判为材料问题，其余 invalid 仍归为基础设施故障。
MATERIAL_PREFIX = "材料无法解析"

K_OK = "ok"
K_MATERIAL = "material"    # 材料问题 → 该由参赛队补交
K_INFRA = "infra"          # 网络/接口异常 → 我们的问题，可重试
K_BUDGET = "budget"        # 超出预算 → 可加大预算重跑
K_VERIFY = "verify"        # 硬校验未过
K_DEGRADED = "degraded"    # 核心工具失败

KIND_TEXT = {
    K_MATERIAL: "材料无法解析，需参赛队补交 PDF",
    K_INFRA: "网络/接口异常，本次未完成（可重试）",
    K_BUDGET: "超出计算预算，可加大预算重跑",
    K_VERIFY: "硬校验未通过",
    K_DEGRADED: "核心工具失败，需查看 trace",
}


def classify(res: dict) -> str:
    """把 agent 的结果翻译成服务端语义（决定是「参赛队的问题」还是「我们的问题」）。"""
    status = res.get("status")
    note = (res.get("note") or "").strip()
    if status == OK and res.get("total") is not None:
        return K_OK
    if status == INFRA_ERROR:
        return K_INFRA
    if status == OVER_BUDGET:
        return K_BUDGET
    if status == FAILED_VERIFY:
        return K_VERIFY
    if status == DEGRADED:
        return K_DEGRADED
    if status == INVALID:
        return K_MATERIAL if note.startswith(MATERIAL_PREFIX) else K_INFRA
    return K_INFRA


def is_infra_failure(res: dict) -> bool:
    return classify(res) == K_INFRA


def load_ctx(rubric_id: str = DEFAULT_RUBRIC) -> dict:
    """服务端需要的静态信息（细则 id 等），不加载细则正文——agent 自己读。"""
    return {"rubric_id": rubric_id, "engine": "agent"}


def work_dir(batch_id: str, code: str) -> Path:
    p = paths.SERVICE_WORK / batch_id / code
    p.mkdir(parents=True, exist_ok=True)
    return p


def grade(paper: Path, label: str, budget: int = BASE_TOKENS,
          max_steps: int = MAX_STEPS, retry_infra: bool = True,
          rubric: str | None = None) -> dict:
    """跑一篇。阻塞调用，单篇约 2–4 分钟，必须在 worker 线程里跑。

    rubric: 批次的评分细则 id；缺省用 DEFAULT_RUBRIC。
    两类重试（顺序与 grader/agent/run_batch.py 对齐）：
      1. **基础设施故障（`infra_error` 等）** → 同预算整篇重跑一次（agent 内部已重试 4 次，
         再失败通常是一次性网络抖动；不重跑会让参赛队平白丢一篇）
      2. **超预算（`over_budget`）** → 按 `RETRY_BUDGETS`（1M → 1.5M）逐级升预算重跑
    结果里会标 `retried_infra` / `retried_budget`，便于界面上看出这篇是重试后成功的。
    """
    rubric = rubric or DEFAULT_RUBRIC
    res = ga.run(paper, label=label, max_tokens=budget, max_steps=max_steps,
                 rubric=rubric, verbose=False)
    retried_infra = False

    if retry_infra and is_infra_failure(res):
        res = ga.run(paper, label=label, max_tokens=budget, max_steps=max_steps,
                     rubric=rubric, verbose=False)
        retried_infra = True

    retried_budget = None
    if res.get("status") == OVER_BUDGET:
        for next_budget in RETRY_BUDGETS:
            if next_budget <= budget:
                continue
            res = ga.run(paper, label=label, max_tokens=next_budget,
                         max_steps=max_steps, rubric=rubric, verbose=False)
            retried_budget = next_budget
            if res.get("status") != OVER_BUDGET:
                break

    if retried_infra:
        res["retried_infra"] = True
    if retried_budget is not None:
        res["retried_budget"] = retried_budget
    return res


def has_score(res: dict) -> bool:
    """铁律的唯一实现：只有 ok 且总分非空才算有分。"""
    return res.get("status") == OK and res.get("total") is not None


def no_score_reason(res: dict) -> str:
    """给界面用的一句话原因（无分时）。按归类选措辞，**不能让我们的故障看起来像参赛队的问题**。"""
    kind = classify(res)
    text = KIND_TEXT.get(kind, res.get("status") or "未知")
    note = (res.get("note") or "").strip()
    return f"{text}｜{note}" if note and note not in text else text


# ── 二次校验与出 PDF ───────────────────────────────────────────────────
def verify(md_path: Path, font_status: str | None,
           rubric_id: str = DEFAULT_RUBRIC):
    """跑硬校验，返回 (是否通过, 错误清单, 总分)。agent 已校验过，这是兜底。"""
    import contextlib
    import io
    args = [str(md_path), "--rubric", rubric_id]
    if font_status:
        args += ["--font-status", font_status]
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = vr.main(args)
    out = buf.getvalue()
    errors = [ln.strip("- ").strip() for ln in out.splitlines() if ln.strip().startswith("- ")]
    total = vr.parse_total(md_path.read_text(encoding="utf-8"))
    return rc == 0, errors, total


def render_pdf(md_path: Path, pdf_path: Path, text: str | None = None) -> Path:
    """报告 md → 横向 A4 PDF。

    text 不为空时用它渲染（调用方通常传入「补了表头、去掉了 META 行」的人类可读版），
    磁盘上的原始 report.md 不会被改动。
    """
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    body = text if text is not None else md_path.read_text(encoding="utf-8")
    items = md_to_pdf_rl.parse_md(body)
    md_to_pdf_rl.build(items, pdf_path)
    return pdf_path
