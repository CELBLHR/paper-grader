# -*- coding: utf-8 -*-
"""命令行：初始化数据库、跑一遍状态机演示、看统计。

用法（在 service 目录下）：
    python -m app.cli init
    python -m app.cli demo
    python -m app.cli stats <batch_id>
"""
import sys
from pathlib import Path

from . import db, repo, state

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "config"))
import paths

DB_PATH = paths.SERVICE_DATA / "grader.db"


def cmd_init():
    db.reset(DB_PATH)
    conn = db.connect(DB_PATH)
    conn.close()
    print(f"已初始化：{DB_PATH}")


def cmd_stats(batch_id):
    conn = db.connect(DB_PATH)
    b = repo.get_batch(conn, batch_id)
    if not b:
        print(f"批次不存在：{batch_id}")
        return 1
    s = repo.stats(conn, batch_id)
    print(f"{b['id']}  {b['name']}  细则={b['rubric_id']}  事实={b['fact_version']}")
    print(f"  队伍 {s['total']}｜完成 {s['done']}｜待处理 {s['pending']}｜需人工 {s['needs_human']}")
    for k, v in sorted(s["by_status"].items(), key=lambda x: -x[1]):
        print(f"    {k:<12}{state.label(k):<8}{v:>3}")
    conn.close()
    return 0


def cmd_demo():
    """状态机自检。**必须用独立数据库**——它内部会 reset，
    绝不能碰真实台账（曾因此误清过一次生产数据）。"""
    demo_db = DB_PATH.with_name("demo.db")
    db.reset(demo_db)
    conn = db.connect(demo_db)
    ok, bad = 0, 0

    def check(cond, msg):
        nonlocal ok, bad
        if cond:
            ok += 1
            print(f"  [OK]   {msg}")
        else:
            bad += 1
            print(f"  [FAIL] {msg}")

    print("① 建批次")
    bid = repo.create_batch(conn, name="演示批次 · 线上答辩3组", event="逆向工程与创新设计",
                            track="国际赛道", rubric_id="intl-2026-r1",
                            policy_id="default-v2", fact_version="facts-v4")
    print(f"     batch_id = {bid}")

    print("② 投放队伍（含重复投放的幂等检验）")
    teams = [{"code": "C001", "school": "示例甲大学", "source_type": "pdf"},
             {"code": "C002", "school": "示例丁大学", "source_type": "pdf"},
             {"code": "C003", "school": "示例戊大学", "source_type": "docx"}]
    r1 = repo.add_teams(conn, bid, teams)
    r2 = repo.add_teams(conn, bid, teams)   # 重复
    check(r1["inserted"] == 3, f"首次投放插入 3 条（实际 {r1['inserted']}）")
    check(r2["inserted"] == 0 and r2["skipped"] == 3,
          f"重复投放被跳过（inserted={r2['inserted']}, skipped={r2['skipped']}）")

    print("③ 人审确认（gate）")
    n = repo.confirm_gate(conn, bid, actor="王老师")
    check(n == 3, f"3 队 discovered→gated（实际 {n}）")
    check(repo.confirm_gate(conn, bid, "王老师") == 0, "重复确认不产生流转（幂等）")

    print("④ 归一化：gated→converted")
    for t in teams:
        repo.mark(conn, bid, t["code"], "converted", actor="normalizer")

    def walk_to_done(code):
        repo.mark(conn, bid, code, "graded", actor="w1", total=78.0, band="良好",
                  tokens=34000, secs=74.0)
        repo.mark(conn, bid, code, "normalized", actor="w1")
        repo.mark(conn, bid, code, "verified", actor="w1", verify="pass", font_status="pass")
        repo.mark(conn, bid, code, "rendered", actor="w1")
        repo.mark(conn, bid, code, "done", actor="w1")

    print("⑤ 认领 + 走完批改主线")
    claimed = repo.claim_next(conn, bid, worker_id="w1")
    check(claimed is not None and claimed["code"] == "C001", "按队号顺序认领到 C001")
    check(claimed["worker_id"] == "w1", "认领写入了 worker_id")
    check(claimed["attempts"] == 1, "attempts 自增到 1")

    walk_to_done("C001")                       # C001 已在上一步认领

    c2 = repo.claim_next(conn, bid, worker_id="w1")
    check(c2 is not None and c2["code"] == "C002", "接着认领到 C002")
    repo.mark(conn, bid, "C002", "graded", actor="w1")   # 停在 graded，留给第⑦步

    c3 = repo.claim_next(conn, bid, worker_id="w1")
    check(c3 is not None and c3["code"] == "C003", "接着认领到 C003")
    walk_to_done("C003")

    s = repo.stats(conn, bid)
    check(s["done"] == 2, f"2 队 done（实际 {s['done']}）")

    print("⑥ 人工改分：done→edited→verified（改完必须重新校验）")
    repo.mark(conn, bid, "C001", "edited", actor="王老师",
              payload={"item": "D1", "old": 8, "new": 9, "reason": "格式实际符合"})
    row = conn.execute("SELECT status FROM teams WHERE batch_id=? AND code=?",
                       (bid, "C001")).fetchone()
    check(row["status"] == "edited", "C001 处于 edited（尚未重新校验）")
    repo.mark(conn, bid, "C001", "verified", actor="系统", verify="pass")
    check(conn.execute("SELECT status FROM teams WHERE batch_id=? AND code=?",
                       (bid, "C001")).fetchone()["status"] == "verified", "重新校验后回 verified")

    print("⑦ 批改失败与重试")
    changed = repo.fail(conn, bid, "C002", "HTTP 400 图片过大", actor="w1")
    check(changed, "fail() 返回已改变状态")
    row = conn.execute("SELECT status, attempts, error FROM teams WHERE batch_id=? AND code=?",
                       (bid, "C002")).fetchone()
    check(row["status"] == "failed", f"C002 进入 failed（实际 {row['status']}）")
    check(row["attempts"] >= 2, f"attempts 累积到 {row['attempts']}")
    check(repo.reset_failed(conn, bid, actor="王老师") == 1, "重试：failed→converted")

    print("⑧ 非法流转必须被拒绝")
    try:
        repo.mark(conn, bid, "C003", "converted", actor="x")
        check(False, "done→converted 应当被拒绝，但没有")
    except state.TransitionError as e:
        check(True, f"拒绝 done→converted（{e}）")

    print("⑨ 僵死认领回收")
    conn.execute("UPDATE teams SET status='converted', worker_id='wX',"
                 " claimed_at='2020-01-01T00:00:00+00:00', claimed_from='converted'"
                 " WHERE batch_id=? AND code='C002'", (bid,))
    rec = repo.reclaim_stale(conn, bid)
    check(rec["reclaimed"] == 1, f"回收 1 条僵死认领（实际 {rec['reclaimed']}）")

    print("⑩ 审计流水")
    ev = repo.recent_events(conn, bid, limit=100)
    check(len(ev) >= 20, f"产生 {len(ev)} 条事件")
    kinds = {e["action"] for e in ev}
    check({"batch.create", "teams.add", "team.status", "team.fail", "team.claim"} <= kinds,
          "关键动作都有留痕")

    print()
    s = repo.stats(conn, bid)
    print(f"最终：{s['total']} 队｜完成 {s['done']}｜待处理 {s['pending']}｜需人工 {s['needs_human']}")
    print(f"状态分布：{s['by_status']}")
    conn.close()
    print(f"\n通过 {ok} 项，失败 {bad} 项")
    return 0 if bad == 0 else 1


def cmd_seed(codes=None):
    """从基线名单里挑几支真实队伍，建一个可跑的小批次（用于验证 worker）。"""
    import json

    if not paths.BASELINE_MANIFEST.exists():
        print(f"基线名单不存在：{paths.BASELINE_MANIFEST}")
        return 1
    want = [c.strip().upper() for c in (codes or "C001,C022").split(",") if c.strip()]
    rows = []
    for line in paths.BASELINE_MANIFEST.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if r["team"][:4].upper() in want:
            rows.append(r)
    if not rows:
        print(f"基线里找不到：{want}")
        return 1

    conn = db.connect(DB_PATH)
    bid = repo.create_batch(conn, name=f"worker 验证批（{len(rows)} 队）",
                            event="逆向工程与创新设计", track="国际赛道",
                            rubric_id="intl-2026-r1", policy_id="default-v2",
                            fact_version="facts-v4", notes="seed 自基线名单")
    repo.add_teams(conn, bid, [
        {"code": r["team"][:4], "school": (r["team"][4:] or r["school"]),
         "source_path": r["report_path"],
         "source_type": r["report_type"], "selected_file": Path(r["report_path"]).name}
        for r in rows])
    repo.confirm_gate(conn, bid, actor="seed")
    print(f"已建批次 {bid}，{len(rows)} 队待批改")
    for r in rows:
        print(f"  {r['team'][:4]}  {r['school'][:14]:<16} {r['report_type']:<4} 历史 {r['total']}")
    conn.close()
    return bid


def cmd_run(batch_id, concurrency=20, limit=None):
    from . import worker

    conn = db.connect(DB_PATH)
    repo.set_batch_status(conn, batch_id, "running", actor="cli")
    conn.close()
    try:
        res = worker.run_batch(batch_id, concurrency=concurrency, db_path=DB_PATH,
                               grade_limit=limit)
    finally:
        conn = db.connect(DB_PATH)
        repo.set_batch_status(conn, batch_id, "finished", actor="cli")
        conn.close()
    s = res["stats"]
    print()
    print(f"出分 {res['done']}｜无效 {res['invalid']}｜失败 {res['failed']}")
    print(f"批次状态：{s['total']} 队｜完成 {s['done']}｜待处理 {s['pending']}｜需人工 {s['needs_human']}")
    print(f"分布：{s['by_status']}")
    # invalid 是材料问题、不是系统故障，不该让整批返回非零
    return 0 if res["failed"] == 0 else 1


def cmd_ingest(zip_path, roster=None, name=None):
    from . import entry

    conn = db.connect(DB_PATH)
    try:
        r = entry.stage(conn, name=name or Path(zip_path).stem,
                        zip_path=zip_path, roster_path=roster)
    finally:
        conn.close()
    print(r["triage"])
    print()
    print(r["summary"])
    print()
    print(f"批次 {r['batch_id']} 已识别，**等待确认**（确认前不占用磁盘、不烧模型钱）")
    print(f"  确认：python -m app.cli confirm {r['batch_id']}")
    print(f"  改选：python -m app.cli confirm {r['batch_id']} --set C001=<zip内路径>")
    return 0


def cmd_confirm(batch_id, sets=None):
    from . import entry

    overrides = {}
    for s in (sets or []):
        if "=" not in s:
            print(f"改选格式应为 队号=zip内路径，收到：{s}")
            return 2
        code, path = s.split("=", 1)
        overrides[code.strip().upper()] = path.strip()

    conn = db.connect(DB_PATH)
    try:
        c = entry.confirm(conn, batch_id, overrides=overrides or None)
    finally:
        conn.close()
    print(f"抽取 {c['extracted']} 份｜失败 {c['failed']}｜缺失 {len(c['missing'])}"
          f"｜进入待批改 {c['gated']} 队")
    if c["missing"]:
        print("  缺失（进人工队列）：" + "、".join(c["missing"]))
    print(f"  落地目录：{c['papers_dir']}（共 {c['bytes'] / 1048576:.1f} MB）")
    print(f"  开始批改：python -m app.cli run {batch_id}")
    return 0


def cmd_delete_batch(batch_id, keep_files=False, yes=False):
    """删除一个批次（库记录 + 磁盘产物）。运维清理用。"""
    from . import storage

    conn = db.connect(DB_PATH)
    try:
        b = repo.get_batch(conn, batch_id)
        if not b:
            print(f"批次不存在：{batch_id}")
            return 1
        teams = repo.list_teams(conn, batch_id)
        print(f"批次 {batch_id} {b['name']}  状态={b['status']}  {len(teams)} 队")
        for t in teams:
            print(f"  {t['code']:6} {t['status']:<10} 分={t['total']}")
        if not yes:
            print("\n（未删除。确认要删请加 --yes）")
            return 0
        r = repo.delete_batch(conn, batch_id)
    finally:
        conn.close()

    freed = 0.0
    if not keep_files:
        import shutil
        from pathlib import Path
        for p in (storage.paths.SERVICE_DATA / "batches" / batch_id,
                  storage.paths.SERVICE_WORK / batch_id):
            if p.exists():
                n, bts = storage._size(p)
                shutil.rmtree(p, ignore_errors=True)
                freed += bts / 2 ** 30
    print(f"已删除：队伍 {r['teams']} 条、事件 {r['events']} 条"
          + (f"，释放 {freed:.2f} GB" if freed else ""))
    return 0


def cmd_storage(clean=False, yes=False, orphans=False):
    """存储体检 / 清理。默认只演算，不删任何东西。"""
    from . import storage

    u = storage.usage()
    print("存储占用")
    for k, label in (("uploads", "原始包"), ("papers", "抽取报告"),
                     ("reports", "报告 PDF"), ("agent_runs", "agent 归档"),
                     ("rubrics", "评分细则")):
        print(f"  {label:10} {u[k]['files']:>6} 文件  {u[k]['gb']:>7} GB")
    print(f"  {'合计':10} {'':>6}        {u['total']['gb']:>7} GB")
    print(f"  磁盘：共 {u['disk']['total_gb']} GB，可用 {u['disk']['free_gb']} GB "
          f"（已用 {u['disk']['used_pct']}%）")
    print()
    print("生效阈值")
    for k, v in u["limits"].items():
        print(f"  {k}：{v}")

    if not clean:
        print("\n（只体检。要清理请加 --clean；加 --yes 才真删）")
        return 0

    conn = db.connect(DB_PATH)
    try:
        ids = [b["id"] for b in repo.list_batches(conn, limit=500)]
    finally:
        conn.close()

    pl = storage.plan()
    items = list(pl["items"])
    if orphans:
        extra = storage.orphans(ids)
        items += extra
        pl = {**pl, "items": items, "count": len(items),
              "free_gb": round(sum(i["bytes"] for i in items) / 2 ** 30, 2)}

    if not items:
        print("\n没有可清理的项。")
        return 0

    print(f"\n将清理 {pl['count']} 项，预计释放 {pl['free_gb']} GB：")
    for it in items:
        print(f"  [{it['kind']:12}] {it['bytes'] / 2 ** 20:8.1f} MB  {it['path']}")
        print(f"                原因：{it['why']}")

    r = storage.apply(pl, confirm=yes)
    if r.get("applied"):
        print(f"\n已删除 {r['removed']} 项，释放 {r['freed_gb']} GB。"
              f"审计日志：{storage.CLEANUP_LOG}")
    else:
        print(f"\n{r.get('note')}")
    return 0


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    cmd, rest = argv[0], argv[1:]
    if cmd == "init":
        cmd_init()
        return 0
    if cmd == "demo":
        return cmd_demo()
    if cmd == "ingest":
        if not rest:
            print("用法：python -m app.cli ingest <zip> [--roster 名单.csv] [--name 批次名]")
            return 2
        zp = rest[0]
        roster = rest[rest.index("--roster") + 1] if "--roster" in rest else None
        nm = rest[rest.index("--name") + 1] if "--name" in rest else None
        return cmd_ingest(zp, roster, nm)
    if cmd == "confirm":
        if not rest:
            print("用法：python -m app.cli confirm <batch_id> [--set C001=路径]")
            return 2
        sets = []
        if "--set" in rest:
            i = rest.index("--set") + 1
            sets = rest[i:]
        return cmd_confirm(rest[0], sets)
    if cmd == "seed":
        bid = cmd_seed(rest[0] if rest else None)
        return 0 if isinstance(bid, str) else 1
    if cmd == "run":
        if not rest:
            print("用法：python -m app.cli run <batch_id> [并发数] [--limit N]")
            return 2
        bid = rest[0]
        conc = int(rest[1]) if len(rest) > 1 and rest[1].isdigit() else 20
        lim = None
        if "--limit" in rest:
            lim = int(rest[rest.index("--limit") + 1])
        return cmd_run(bid, conc, lim)
    if cmd == "stats":
        return cmd_stats(rest[0] if rest else "")
    if cmd == "storage":
        return cmd_storage(clean="--clean" in rest, yes="--yes" in rest,
                           orphans="--orphans" in rest)
    if cmd == "delete":
        if not rest:
            print("用法：python -m app.cli delete <batch_id> [--keep-files] [--yes]")
            return 2
        return cmd_delete_batch(rest[0], keep_files="--keep-files" in rest,
                                yes="--yes" in rest)
    print(f"未知命令：{cmd}")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
