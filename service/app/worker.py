# -*- coding: utf-8 -*-
"""worker：把 agent 判分链路接进状态机。

两种角色：
  normalize_pending  串行处理 `gated` 队伍 —— **只做文件可读性检查**，不解压、不渲染、不花钱
                     （渲染与抽图由 agent 内部按需完成）
  worker_loop        并发认领 `converted` 队伍 → 调 agent 循环 → 校验 → 出 PDF → `done`
                     （单篇 2–4 分钟，实测稳定并发 20）

三条纪律：
  1. **每个 worker 用独立数据库连接** —— sqlite3 连接不能跨线程共享；
  2. **失败必须显式落库** —— `fail(stage=...)` 记录失败发生在哪一步，重试才能回到正确位置；
  3. **只有 ok 才出分** —— 其余状态一律「无分 + 原因」，状态落 `invalid` / `failed`。

进度：agent 是黑盒长调用，服务端按「步数与 token」显示（返回后一次性写入）。
"""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import db, pipeline, repo, reports

_RLOCK = threading.Lock()


def log(msg: str) -> None:
    with _RLOCK:
        print(msg, flush=True)


# ── 归一化（轻量：只验可读性）──────────────────────────────────────────
def normalize_pending(conn, batch_id: str, actor: str = "normalizer",
                      limit: int | None = None) -> dict:
    """把 `gated` 推进到 `converted`。

    换 agent 链路后这里刻意做得很轻：**不再预渲染图片、不抽图、不算字数**。
    唯一目的是在花钱之前确认「文件找得到、格式可解析」。
    """
    rows = repo.list_teams(conn, batch_id, status="gated")
    if limit:
        rows = rows[:limit]
    ok = failed = 0
    for r in rows:
        code = r["code"]
        try:
            src = pipeline.paths.resolve(r["source_path"]) if r["source_path"] else None
            if src is None or not src.exists():
                raise FileNotFoundError(f"源文件不存在：{r['source_path']}")
            suffix = src.suffix.lower()
            if suffix == ".doc":
                # 老式二进制 .doc 解析不了。按接入说明映射为 invalid（界面提示补交），
                # 而不是 failed——这是材料问题，不是系统故障。
                repo.mark(conn, batch_id, code, "invalid", actor,
                          error="老式 .doc 无法解析，需参赛队补交 PDF 或 docx")
                log(f"  [无效] {code} .doc 需补交 PDF")
                failed += 1
                continue
            if suffix not in (".pdf", ".docx"):
                raise ValueError(f"不支持的格式 {suffix}（需 pdf / docx）")
            repo.mark(conn, batch_id, code, "converted", actor)
            log(f"  [归一化] {code} {suffix:<6} 就绪（不预渲染，交给 agent）")
            ok += 1
        except Exception as e:  # noqa: BLE001
            msg = f"{type(e).__name__}: {e}"
            repo.fail(conn, batch_id, code, msg, actor, stage="normalize")
            log(f"  [归一化失败] {code} {msg}")
            failed += 1
    return {"ok": ok, "failed": failed}


# ── 单篇判分 ────────────────────────────────────────────────────────────
def grade_team(conn, batch_id: str, team, ctx: dict, worker_id: str) -> dict:
    """对已认领的一支队伍跑 agent 链路，并按 status 落库。"""
    code, school = team["code"], team["school"]
    src = pipeline.paths.resolve(team["source_path"])
    wd = pipeline.work_dir(batch_id, code)

    res = pipeline.grade(src, label=code, rubric=ctx.get("rubric_id") or pipeline.DEFAULT_RUBRIC)
    status = res.get("status")
    note = (res.get("note") or "").strip()
    payload = json.dumps(res, ensure_ascii=False, default=str)
    common = dict(
        tokens=res.get("tokens") or 0,
        secs=round(float(res.get("elapsed_s") or 0), 1),
        steps=res.get("steps"),
        usd=(res.get("billing") or {}).get("usd_peak"),
        font_status=res.get("font_status"),
        result_json=payload,
    )

    # ① 无分：按归类决定「是参赛队的问题」还是「我们的问题」
    if not pipeline.has_score(res):
        kind = pipeline.classify(res)
        reason = pipeline.no_score_reason(res)
        if kind == pipeline.K_MATERIAL:
            # 只有 agent 明确说「材料无法解析」才算材料问题，进人工队列等参赛队补交
            repo.mark(conn, batch_id, code, "invalid", worker_id, error=reason, **common)
            log(f"  [无效] {code} {note[:40]}")
            return {"code": code, "status": kind, "total": None}
        # 其余都是基础设施问题：记 failed 且**可重试**，绝不让参赛队背锅
        stage = {"infra": "network", "verify": "verify"}.get(kind, "agent")
        repo.fail(conn, batch_id, code, f"[{kind}] {reason}", worker_id,
                  stage=stage, **common)
        log(f"  [无分] {code} {kind}｜{reason[:60]}")
        return {"code": code, "status": kind, "total": None}

    # ② 有分：graded → normalized → verified → rendered → done
    total = res["total"]
    md = Path(res["report_path"])
    repo.mark(conn, batch_id, code, "graded", worker_id, total=total, **common)
    repo.mark(conn, batch_id, code, "normalized", worker_id)

    okv, errs, total2 = pipeline.verify(md, res.get("font_status"), ctx["rubric_id"])
    if not okv:
        repo.fail(conn, batch_id, code, "二次校验未通过：" + "；".join(errs[:3]),
                  worker_id, stage="verify")
        log(f"  [校验失败] {code} {errs[:2]}")
        return {"code": code, "status": "verify_failed", "total": total}

    repo.mark(conn, batch_id, code, "verified", worker_id, verify="pass",
              total=total2 if total2 is not None else total)
    # 渲染给人类看的 PDF：补表头（队号/单位/作品名/总分/日期）、去掉机器用的 META 行
    md_text = md.read_text(encoding="utf-8")
    human = reports.md_for_human(md_text, code=code, school=school or "",
                                 total=total2 if total2 is not None else total,
                                 date=(res.get("started_at") or "")[:10])
    pdf = pipeline.render_pdf(md, wd / f"{code}.评分报告.pdf", text=human)
    repo.mark(conn, batch_id, code, "rendered", worker_id)
    repo.mark(conn, batch_id, code, "done", worker_id)
    # 重新批改 = 新的 AI 报告；旧的人工复核版作废（需重新复核）
    try:
        repo.clear_manual(conn, batch_id, code, actor=worker_id, reason="regrade")
    except Exception:  # noqa: BLE001
        pass

    log(f"  [完成] {code} {school[:10]:<12} {total:g} 分  "
        f"{res.get('steps')}步 {res.get('tokens', 0) // 1000}k tok "
        f"${(res.get('billing') or {}).get('usd_peak', 0):.3f} "
        f"{common['secs']:.0f}s")
    return {"code": code, "status": status, "total": total, "pdf": str(pdf)}


def worker_loop(batch_id: str, worker_id: str, ctx: dict, db_path) -> dict:
    """一个 worker：不断认领直到没有可认领的。"""
    conn = db.connect(db_path)
    done = invalid = failed = 0
    try:
        while True:
            team = repo.claim_next(conn, batch_id, worker_id)
            if team is None:
                break
            code = team["code"]
            try:
                r = grade_team(conn, batch_id, team, ctx, worker_id)
                if r["status"] == pipeline.K_OK:
                    done += 1
                elif r["status"] == pipeline.K_MATERIAL:
                    invalid += 1          # 材料问题，等参赛队补交
                else:
                    failed += 1           # 网络/预算/校验等，可重试
            except Exception as e:  # noqa: BLE001
                msg = f"{type(e).__name__}: {e}"
                repo.fail(conn, batch_id, code, msg, worker_id, stage="agent")
                log(f"  [失败] {code} {msg[:80]}")
                failed += 1
    finally:
        conn.close()
    return {"done": done, "invalid": invalid, "failed": failed}


def run_batch(batch_id: str, concurrency: int = 20, db_path=None,
              normalize_limit: int | None = None, grade_limit: int | None = None) -> dict:
    """跑一个批次：先串行归一化（只验可读性），再并发跑 agent。"""
    db_path = db_path or (pipeline.paths.SERVICE_DATA / "grader.db")
    conn = db.connect(db_path)

    rec = repo.reclaim_stale(conn, batch_id)
    if rec["reclaimed"]:
        log(f"回收僵死认领 {rec['reclaimed']} 条")

    batch_row = repo.get_batch(conn, batch_id)
    rubric_id = (batch_row["rubric_id"] if batch_row else "") or pipeline.DEFAULT_RUBRIC
    ctx = pipeline.load_ctx(rubric_id)
    tiers = "→".join(f"{b // 1000}k" for b in pipeline.RETRY_BUDGETS)
    log(f"批次 {batch_id}｜链路 agent｜细则 {ctx['rubric_id']}"
        f"｜单篇预算 {pipeline.BASE_TOKENS // 1000}k（超支逐级升至 {tiers}）")

    log("—— 归一化（串行，只验文件可读性）——")
    nres = normalize_pending(conn, batch_id, limit=normalize_limit)
    log(f"归一化完成：就绪 {nres['ok']}，失败 {nres['failed']}")

    stats = repo.stats(conn, batch_id)
    pending = stats["by_status"].get("converted", 0)
    # 注意：`grade_limit=0` 是「只归一化」的合法请求，不能用真值判断
    if grade_limit is not None:
        pending = min(pending, grade_limit)
    log(f"—— 判分（{concurrency} 并发，待批 {pending} 篇，预计 "
        f"{max(1, round(pending * 3 / max(concurrency, 1)))} 分钟）——")
    conn.close()

    results = []
    if pending > 0:
        with ThreadPoolExecutor(max_workers=max(1, concurrency)) as ex:
            futures = [ex.submit(worker_loop, batch_id, f"w{i + 1}", ctx, db_path)
                       for i in range(max(1, concurrency))]
            for f in futures:
                results.append(f.result())
    else:
        log("（待批 0 篇：只做了归一化，未调用模型）")

    conn = db.connect(db_path)
    stats = repo.stats(conn, batch_id)
    conn.close()
    return {"normalize": nres,
            "done": sum(r["done"] for r in results),
            "invalid": sum(r["invalid"] for r in results),
            "failed": sum(r["failed"] for r in results),
            "stats": stats}
