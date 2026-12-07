# -*- coding: utf-8 -*-
"""后台批改的启动/进度机制自测（用桩 runner，不调模型、不花钱）。

验证：
  1. `start_batch_run` 立刻返回，且线程确实在跑
  2. 同一批次重复启动会被拒绝（不会跑两遍、不会重复计费）
  3. 跑完后批次状态变 `finished`
  4. runner 抛异常时批次退回 `confirmed` 并记下错误
  5. 进程重启后遗留的 `running` 状态会被 startup 钩子纠正

用法：python tests/test_webrun.py
"""
import shutil
import sys
import tempfile
import time
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE))
from app import db, repo, web  # noqa: E402

OK = BAD = 0


def check(cond, msg):
    global OK, BAD
    if cond:
        OK += 1
        print(f"  [OK]   {msg}")
    else:
        BAD += 1
        print(f"  [FAIL] {msg}")


def wait_done(bid, timeout=6.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if not web.is_running(bid):
            return True
        time.sleep(0.05)
    return False


def main():
    tmp = Path(tempfile.mkdtemp(prefix="webrun_test_"))
    real_db = web.DB_PATH
    try:
        web.DB_PATH = tmp / "t.db"
        conn = db.connect(web.DB_PATH)
        bid = repo.create_batch(conn, name="后台运行自测", rubric_id="intl-2026-r1",
                               policy_id="default-v2", fact_version="facts-v4")
        conn.close()

        print("① 启动后立刻返回，且真的在跑")
        calls = []

        def slow_runner(batch_id, **kw):
            calls.append(batch_id)
            time.sleep(0.5)
            return {"done": 1, "invalid": 0, "failed": 0}

        t0 = time.time()
        r = web.start_batch_run(bid, 1, runner=slow_runner)
        elapsed = time.time() - t0
        check(r["started"] is True, "第一次启动成功")
        check(elapsed < 0.2, f"启动调用立刻返回（{elapsed * 1000:.0f} ms，不等整批）")
        check(web.is_running(bid) is not None, "运行中标志已置上")

        print("② 重复启动被拒绝（不会跑两遍、不会重复计费）")
        r2 = web.start_batch_run(bid, 1, runner=slow_runner)
        check(r2["started"] is False, f"第二次被拒绝：{r2['reason']}")

        print("③ 跑完后状态变 finished")
        check(wait_done(bid), "后台线程已结束")
        conn = db.connect(web.DB_PATH)
        b = repo.get_batch(conn, bid)
        conn.close()
        check(b["status"] == "finished", f"批次状态 = {b['status']}")
        check(calls == [bid], f"runner 只被调用一次（{calls}）")

        print("④ runner 出错 → 状态退回 confirmed 并记录错误")
        bid2 = None
        conn = db.connect(web.DB_PATH)
        bid2 = repo.create_batch(conn, name="出错自测", rubric_id="intl-2026-r1",
                                 policy_id="default-v2", fact_version="facts-v4")
        conn.close()

        def boom(batch_id, **kw):
            raise RuntimeError("模拟批改炸了")

        web.start_batch_run(bid2, 1, runner=boom)
        check(wait_done(bid2), "出错后线程也结束")
        conn = db.connect(web.DB_PATH)
        b2 = repo.get_batch(conn, bid2)
        conn.close()
        check(b2["status"] == "confirmed", f"状态退回 {b2['status']}（可再次启动）")
        check("模拟批改炸了" in (web._RUNNING.get(bid2, {}).get("error") or ""),
              "错误被记录，界面能显示")

        print("⑤ 重启后遗留的 running 状态被纠正")
        conn = db.connect(web.DB_PATH)
        repo.set_batch_status(conn, bid, "running", actor="test")
        conn.close()
        web._cleanup_stale_runs()
        conn = db.connect(web.DB_PATH)
        b = repo.get_batch(conn, bid)
        conn.close()
        check(b["status"] == "confirmed", f"startup 把 running 纠正为 {b['status']}")
    finally:
        web.DB_PATH = real_db
        web._RUNNING.clear()
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n通过 {OK} 项，失败 {BAD} 项")
    return 0 if BAD == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
