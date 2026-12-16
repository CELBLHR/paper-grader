# -*- coding: utf-8 -*-
"""仓储层：所有对数据库的读写都从这里走。

三条硬保证：
  1. **状态流转必须合法** —— 每个写操作都过 `state.require()`；
  2. **每次变更都留痕** —— 同时写一条 events；
  3. **幂等** —— 重复投放同一批队伍不会重复插入；重复确认不会重复流转。
"""

import json
import sqlite3
from datetime import datetime, timedelta, timezone

from . import state


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ago(seconds: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat(timespec="seconds")


def _event(conn, batch_id, code, action, frm=None, to=None, actor=None, payload=None) -> None:
    conn.execute(
        "INSERT INTO events(batch_id, code, action, from_status, to_status, actor, payload, created_at)"
        " VALUES(?,?,?,?,?,?,?,?)",
        (batch_id, code, action, frm, to, actor,
         json.dumps(payload, ensure_ascii=False) if payload is not None else None, now()),
    )


# ── 批次 ────────────────────────────────────────────────────────────────
def create_batch(conn, *, name, rubric_id, policy_id, fact_version,
                 event=None, track=None, image_budget=None, notes=None,
                 batch_id=None) -> str:
    """新建批次。默认按「当天日期 + 自增」编号：b20261126-01。

    batch_id 显式给出时按指定值创建（用于从磁盘重建台账），已存在则报错。
    """
    if batch_id:
        if conn.execute("SELECT 1 FROM batches WHERE id=?", (batch_id,)).fetchone():
            raise KeyError(f"批次已存在：{batch_id}")
        bid = batch_id
    else:
        day = datetime.now(timezone.utc).strftime("%Y%m%d")
        prefix = f"b{day}-"
        row = conn.execute(
            "SELECT id FROM batches WHERE id LIKE ? ORDER BY id DESC LIMIT 1", (prefix + "%",)
        ).fetchone()
        seq = int(row["id"].rsplit("-", 1)[1]) + 1 if row else 1
        bid = f"{prefix}{seq:02d}"
    ts = now()
    conn.execute(
        "INSERT INTO batches(id, name, event, track, rubric_id, policy_id, fact_version,"
        " image_budget, status, notes, created_at, updated_at)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (bid, name, event, track, rubric_id, policy_id, fact_version,
         image_budget, "created", notes, ts, ts),
    )
    _event(conn, bid, None, "batch.create", to="created", payload={"name": name})
    return bid


def get_batch(conn, batch_id) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM batches WHERE id=?", (batch_id,)).fetchone()


def list_batches(conn, limit=50):
    return conn.execute(
        "SELECT * FROM batches ORDER BY created_at DESC LIMIT ?", (limit,)
    ).fetchall()


def set_batch_status(conn, batch_id, to_status, actor=None) -> None:
    cur = conn.execute("SELECT status FROM batches WHERE id=?", (batch_id,)).fetchone()
    if cur is None:
        raise KeyError(batch_id)
    conn.execute("UPDATE batches SET status=?, updated_at=? WHERE id=?", (to_status, now(), batch_id))
    _event(conn, batch_id, None, "batch.status", cur["status"], to_status, actor)


# ── 队伍 ────────────────────────────────────────────────────────────────
def add_teams(conn, batch_id, teams) -> dict:
    """批量投放队伍。已存在的 (batch_id, code) 不会被覆盖——幂等。"""
    ts = now()
    inserted = skipped = 0
    for t in teams:
        cur = conn.execute(
            "INSERT OR IGNORE INTO teams(batch_id, code, school, source_path, source_type,"
            " selected_file, status, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (batch_id, t["code"], t.get("school"), t.get("source_path"), t.get("source_type"),
             t.get("selected_file"), "discovered", ts, ts),
        )
        if cur.rowcount:
            inserted += 1
        else:
            skipped += 1
    _event(conn, batch_id, None, "teams.add", payload={"inserted": inserted, "skipped": skipped})
    return {"inserted": inserted, "skipped": skipped}


def confirm_gate(conn, batch_id, actor=None) -> int:
    """人审确认：把本批所有 discovered 推到 gated。返回流转数。"""
    ts = now()
    rows = conn.execute(
        "SELECT code FROM teams WHERE batch_id=? AND status='discovered'", (batch_id,)
    ).fetchall()
    for r in rows:
        state.require("discovered", "gated")
        conn.execute(
            "UPDATE teams SET status='gated', updated_at=? WHERE batch_id=? AND code=?",
            (ts, batch_id, r["code"]),
        )
        _event(conn, batch_id, r["code"], "team.status", "discovered", "gated", actor)
    if rows:
        set_batch_status(conn, batch_id, "gated", actor)
    return len(rows)


def mark(conn, batch_id, code, to_status, actor=None, payload=None, **fields) -> None:
    """合法流转 + 落库 + 留痕。fields 里的列会被一并更新（如 total/verify/tokens）。"""
    row = conn.execute(
        "SELECT status FROM teams WHERE batch_id=? AND code=?", (batch_id, code)
    ).fetchone()
    if row is None:
        raise KeyError(f"{batch_id}/{code}")
    frm = row["status"]
    state.require(frm, to_status)

    sets = ["status=?", "updated_at=?"]
    vals = [to_status, now()]
    for k, v in fields.items():
        sets.append(f"{k}=?")
        vals.append(v)
    if to_status not in state.WORKING:
        sets += ["worker_id=NULL", "claimed_at=NULL", "claimed_from=NULL"]
    vals += [batch_id, code]
    conn.execute(f"UPDATE teams SET {', '.join(sets)} WHERE batch_id=? AND code=?", vals)
    _event(conn, batch_id, code, "team.status", frm, to_status, actor, payload)


def set_manual(conn, batch_id, code, manual_json, reviewer, at, total, actor=None) -> None:
    """保存人工复核覆盖 + 新总分，并留痕。"""
    conn.execute(
        "UPDATE teams SET manual_json=?, manual_by=?, manual_at=?, total=?, verify='pass',"
        " updated_at=? WHERE batch_id=? AND code=?",
        (manual_json, reviewer, at, total, now(), batch_id, code),
    )
    _event(conn, batch_id, code, "report.manual",
           payload={"reviewer": reviewer, "total": total}, actor=actor)


def clear_manual(conn, batch_id, code, actor=None, reason=None, total=None) -> bool:
    """清除人工覆盖（恢复 AI 原判 / 重跑重评）。返回之前是否有过人工版。"""
    row = conn.execute(
        "SELECT manual_json FROM teams WHERE batch_id=? AND code=?", (batch_id, code)
    ).fetchone()
    if row is None:
        return False
    had = bool(row["manual_json"])
    sets = ["manual_json=NULL", "manual_by=NULL", "manual_at=NULL", "updated_at=?"]
    vals = [now()]
    if total is not None:
        sets.append("total=?")
        vals.append(total)
    vals += [batch_id, code]
    conn.execute(f"UPDATE teams SET {', '.join(sets)} WHERE batch_id=? AND code=?", vals)
    if had:
        _event(conn, batch_id, code, "report.reset", payload={"reason": reason or "manual"},
               actor=actor)
    return had


def fail(conn, batch_id, code, error, actor=None, stage=None, **fields) -> bool:
    """把队伍标为失败。返回是否真的改变了状态。

    stage 记录失败发生在哪一步（normalize / grade / agent / verify），
    `reset_failed` 据此决定重试回到哪里。fields 里的列会一并写入（如 tokens/usd/result_json）。

    只有当前状态允许 → failed 时才改状态；已 done/verified 这类状态只记录错误
    （不能因为一次下游报错就把出过结果的队伍打回失败）。
    """
    row = conn.execute(
        "SELECT status, attempts FROM teams WHERE batch_id=? AND code=?", (batch_id, code)
    ).fetchone()
    if row is None:
        raise KeyError(f"{batch_id}/{code}")
    attempts = (row["attempts"] or 0) + 1
    changed = state.can_transition(row["status"], "failed")
    extra_sets = "".join(f", {k}=?" for k in fields)
    extra_vals = list(fields.values())
    if changed:
        conn.execute(
            "UPDATE teams SET status='failed', attempts=?, error=?, failed_stage=?, worker_id=NULL,"
            " claimed_at=NULL, claimed_from=NULL, updated_at=?" + extra_sets +
            " WHERE batch_id=? AND code=?",
            (attempts, error, stage or "grade", now(), *extra_vals, batch_id, code),
        )
        _event(conn, batch_id, code, "team.fail", row["status"], "failed", actor,
               {"error": error, "attempts": attempts, "stage": stage})
    else:
        conn.execute(
            "UPDATE teams SET attempts=?, error=?, updated_at=?" + extra_sets +
            " WHERE batch_id=? AND code=?",
            (attempts, error, now(), *extra_vals, batch_id, code),
        )
        _event(conn, batch_id, code, "team.error", row["status"], row["status"], actor,
               {"error": error, "attempts": attempts})
    return changed


# ── 认领（并发安全）──────────────────────────────────────────────────────
def claim_next(conn, batch_id, worker_id, lease_s=1800, from_states=("converted",)):
    """原子认领一个待处理队伍；没有可认领的返回 None。

    from_states 决定认领哪些状态：批改 worker 只认 `converted`；
    崩溃恢复由 `reclaim_stale` 把它退回 `claimed_from`（也就是 `converted`）后重新认领。
    """
    cutoff = _ago(lease_s)
    placeholders = ",".join("?" * len(from_states))
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute(
            f"SELECT code, status, attempts FROM teams"
            f" WHERE batch_id=? AND status IN ({placeholders})"
            f"   AND (worker_id IS NULL OR claimed_at < ?)"
            f" ORDER BY code LIMIT 1",
            (batch_id, *from_states, cutoff),
        ).fetchone()
        if row is None:
            conn.execute("COMMIT")
            return None
        conn.execute(
            "UPDATE teams SET worker_id=?, claimed_at=?, claimed_from=?, attempts=attempts+1,"
            " updated_at=? WHERE batch_id=? AND code=?",
            (worker_id, now(), row["status"], now(), batch_id, row["code"]),
        )
        _event(conn, batch_id, row["code"], "team.claim", row["status"], row["status"], worker_id,
               {"attempts": row["attempts"] + 1})
        fetched = conn.execute(
            "SELECT * FROM teams WHERE batch_id=? AND code=?", (batch_id, row["code"])
        ).fetchone()
        conn.execute("COMMIT")
        return fetched
    except Exception:
        conn.execute("ROLLBACK")
        raise


def reclaim_stale(conn, batch_id=None, lease_s=1800) -> dict:
    """回收僵死认领：把超时未更新且停在中间状态的队伍退回认领前的状态。"""
    cutoff = _ago(lease_s)
    sql = ("SELECT batch_id, code, status, claimed_from, worker_id FROM teams"
           " WHERE claimed_at < ? AND worker_id IS NOT NULL AND status IN"
           " ('converted','graded','normalized','rendered')")
    args = [cutoff]
    if batch_id:
        sql += " AND batch_id=?"
        args.append(batch_id)
    rows = conn.execute(sql, args).fetchall()
    for r in rows:
        back = r["claimed_from"] or "converted"
        conn.execute(
            "UPDATE teams SET status=?, worker_id=NULL, claimed_at=NULL, claimed_from=NULL,"
            " error=?, updated_at=? WHERE batch_id=? AND code=?",
            (back, f"认领超时（worker={r['worker_id']}），已回退到 {back}", now(),
             r["batch_id"], r["code"]),
        )
        _event(conn, r["batch_id"], r["code"], "team.reclaim", r["status"], back)
    return {"reclaimed": len(rows)}


# ── 查询 ────────────────────────────────────────────────────────────────
def stats(conn, batch_id) -> dict:
    rows = conn.execute(
        "SELECT status, COUNT(*) n FROM teams WHERE batch_id=? GROUP BY status", (batch_id,)
    ).fetchall()
    by_status = {r["status"]: r["n"] for r in rows}
    total = sum(by_status.values())
    done = by_status.get("done", 0) + by_status.get("edited", 0)
    return {
        "total": total,
        "by_status": by_status,
        "done": done,
        "needs_human": sum(by_status.get(s, 0) for s in state.NEEDS_HUMAN),
        "pending": total - done - sum(by_status.get(s, 0) for s in state.NEEDS_HUMAN),
    }


def list_teams(conn, batch_id, status=None, limit=500):
    if status:
        return conn.execute(
            "SELECT * FROM teams WHERE batch_id=? AND status=? ORDER BY code LIMIT ?",
            (batch_id, status, limit),
        ).fetchall()
    return conn.execute(
        "SELECT * FROM teams WHERE batch_id=? ORDER BY code LIMIT ?", (batch_id, limit)
    ).fetchall()


def recent_events(conn, batch_id, limit=50):
    return conn.execute(
        "SELECT * FROM events WHERE batch_id=? ORDER BY id DESC LIMIT ?", (batch_id, limit)
    ).fetchall()


def delete_batch(conn, batch_id) -> dict:
    """删掉一个批次及其队伍与事件（只删库记录，不动磁盘上的报告文件）。

    用途：清理测试批次；以后「批次归档/删除」也会用到。
    """
    n_teams = conn.execute("SELECT COUNT(*) c FROM teams WHERE batch_id=?",
                           (batch_id,)).fetchone()["c"]
    n_events = conn.execute("SELECT COUNT(*) c FROM events WHERE batch_id=?",
                            (batch_id,)).fetchone()["c"]
    conn.execute("DELETE FROM events WHERE batch_id=?", (batch_id,))
    conn.execute("DELETE FROM teams WHERE batch_id=?", (batch_id,))
    conn.execute("DELETE FROM batches WHERE id=?", (batch_id,))
    return {"teams": n_teams, "events": n_events}


def reset_failed(conn, batch_id, actor=None) -> int:
    """把 failed 退回可重试的状态。按失败阶段路由：

    - 归一化失败（failed_stage=normalize）→ 退回 `gated`，重新渲染/抽取
    - 批改失败（failed_stage=grade）      → 退回 `converted`，产物还在，直接重批
    """
    rows = conn.execute(
        "SELECT code, failed_stage FROM teams WHERE batch_id=? AND status='failed'", (batch_id,)
    ).fetchall()
    for r in rows:
        back = "gated" if (r["failed_stage"] or "").startswith("normalize") else "converted"
        mark(conn, batch_id, r["code"], back, actor,
             {"reason": "手动重试", "from_stage": r["failed_stage"]})
    return len(rows)
