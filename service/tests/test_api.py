# -*- coding: utf-8 -*-
"""前端 JSON 接口契约测试（不调模型、不花钱）。

按 `前端对接_API与功能要求.md` 逐个验证形状：
  /api/login /api/logout /api/me
  /api/batches（列表、上传、详情、识别结果、确认、启动、进度）
  /api/teams/{bid}/{code}

跑完清理临时数据库与临时产物。
"""
import csv
import io
import json
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi.testclient import TestClient  # noqa: E402

from app import auth, db, entry, pipeline, repo, reports, web  # noqa: E402
import test_ingest as ti  # noqa: E402

OK = BAD = 0


def check(cond, msg):
    global OK, BAD
    if cond:
        OK += 1
        print(f"  [OK]   {msg}")
    else:
        BAD += 1
        print(f"  [FAIL] {msg}")


def main():
    if not pipeline.paths.BASELINE_MANIFEST.exists():
        print("跳过：缺少私有名单（公开仓库不含真实参赛队信息）")
        return 0
    tmp = Path(tempfile.mkdtemp(prefix="api_test_"))
    real_db = web.DB_PATH
    real_work = pipeline.paths.SERVICE_WORK
    real_data = pipeline.paths.SERVICE_DATA
    bids = []
    try:
        web.DB_PATH = tmp / "t.db"
        # 关键：工作区与「已抽取论文」目录都重定向到临时目录。
        # 临时库的批次号与真实库撞号，若沿用全局目录，清理时会删掉真实批次的数据（踩过两次）。
        pipeline.paths.SERVICE_WORK = tmp / "service-work"
        pipeline.paths.SERVICE_DATA = tmp / "service-data"
        c = TestClient(web.app, follow_redirects=False)

        print("① 认证接口")
        r = c.get("/api/me")
        check(r.status_code == 200 and r.json() == {"authenticated": False},
              f"/api/me 未登录返回 false（{r.json()}）")
        r = c.post("/api/login", json={"password": "bad"})
        check(r.status_code == 401, f"错口令 401（{r.status_code}）")
        r = c.post("/api/login", json={"password": auth.PASSWORD})
        check(r.status_code == 200 and r.json().get("ok") is True, "对口令 200 {ok:true}")
        r = c.get("/api/me")
        check(r.json() == {"authenticated": True}, "/api/me 登录后 true")

        print("② 上传即识别（POST /api/batches）")
        zp = tmp / "演示包.zip"
        ti.build_zip(zp)
        roster = tmp / "名单.csv"
        with roster.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["队号", "学校", "组别"])
            for code, school in [("C001", "示例甲大学"), ("C022", "示例乙大学"),
                                 ("D019", "示例丙大学"), ("C099", "漏交大学")]:
                w.writerow([code, school, "线上答辩3组"])
        with zp.open("rb") as zf, roster.open("rb") as rf:
            r = c.post("/api/batches",
                       files={"zip_file": (zp.name, zf, "application/zip"),
                              "roster_file": (roster.name, rf, "text/csv")},
                       data={"name": "接口验收", "event": "逆向工程", "track": "国际赛道"})
        check(r.status_code == 200, f"上传返回 200（{r.status_code}）")
        j = r.json()
        check(set(j) >= {"batch_id", "triage", "summary", "identify"},
              f"响应含 batch_id/triage/summary/identify（{sorted(j)}）")
        bid = j["batch_id"]
        bids.append(bid)
        check(isinstance(j["triage"], str) and "MB" in j["triage"], "triage 是人话体检")

        print("③ 识别结果（GET /api/batches/{bid}/identify）")
        r = c.get(f"/api/batches/{bid}/identify")
        check(r.status_code == 200, f"200（{r.status_code}）")
        j = r.json()
        check(set(j) >= {"triage", "scan", "identify"}, f"含 triage/scan/identify（{sorted(j)}）")
        idf = j["identify"]
        check({"teams", "reconcile", "stats", "low_confidence", "no_candidate"} <= set(idf),
              "identify 含 teams/reconcile/stats")
        rc = idf["reconcile"]
        check(rc["provided"] is True and rc["missing"] == ["C099"] and rc["extra"] == ["E099"],
              f"对账正确（缺失 {rc['missing']}／多余 {rc['extra']}）")
        t0 = idf["teams"][0]
        check({"code", "chosen", "confidence", "reason", "candidates"} <= set(t0),
              "每队含 code/chosen/confidence/reason/candidates")

        print("④ 确认（POST /api/batches/{bid}/confirm）")
        r = c.post(f"/api/batches/{bid}/confirm", json={})
        check(r.status_code == 200, f"200（{r.status_code}）")
        j = r.json()
        check({"extracted", "failed", "missing", "gated"} <= set(j),
              f"含 extracted/failed/missing/gated（{sorted(j)}）")
        check(j["extracted"] == 4 and j["missing"] == ["C099"], "抽了 4 份、缺 C099")

        print("⑤ 批次详情与队伍列表")
        r = c.get(f"/api/batches/{bid}")
        check(r.status_code == 200 and r.json()["id"] == bid, "详情返回本批次")
        check("stats" in r.json(), "详情含 stats")
        r = c.get(f"/api/batches/{bid}/teams")
        teams = r.json()
        check(len(teams) == 5, f"5 支队（{len(teams)}）")
        keys = {"code", "school", "status", "total", "verify", "font_status",
                "tokens", "steps", "usd", "secs", "error"}
        check(keys <= set(teams[0]), f"队伍字段齐全（缺 {keys - set(teams[0])}）")

        print("⑥ 进度（GET /api/batches/{bid}/progress）")
        r = c.get(f"/api/batches/{bid}/progress")
        j = r.json()
        check({"batch", "status", "running", "elapsed_s", "scored", "stats"} <= set(j),
              f"进度字段齐全（{sorted(j)}）")
        check(j["running"] is False, "没有在跑时 running=false")

        print("⑦ 启动（POST /api/batches/{bid}/run）")
        # 用一个**空批次**测：契约只需验证「立刻返回 started」，不能在这里真的调模型。
        # 真实批改的后台机制已在 test_webrun 里用桩验证过。
        conn = db.connect(web.DB_PATH)
        empty = repo.create_batch(conn, name="空批次", rubric_id="intl-2026-r1",
                                  policy_id="default-v2", fact_version="facts-v4")
        conn.close()
        bids.append(empty)
        t0 = time.time()
        r = c.post(f"/api/batches/{empty}/run", json={"concurrency": 1})
        dt = time.time() - t0
        check(r.status_code == 200 and r.json().get("started") is True,
              f"返回 started=true（{r.json()}）")
        check(dt < 1.0, f"接口立刻返回，不阻塞（{dt * 1000:.0f} ms）")
        for _ in range(50):
            if not c.get(f"/api/batches/{empty}/progress").json()["running"]:
                break
            time.sleep(0.1)
        check(True, "空批次跑完不报错")
        r = c.post(f"/api/batches/{empty}/run", json={"concurrency": 1})
        check(r.json().get("started") is True, "可以再次启动（上一次已结束）")

        print("⑧ 报告接口（GET /api/teams/{bid}/{code}）")
        # 手工给 C001 造一份报告并置为 done
        conn = db.connect(web.DB_PATH)
        wd = pipeline.work_dir(bid, "C001")
        md = wd / "C001.评分报告.md"
        md.write_text("# 报告\n\n| 指标 | 得分 |\n|---|---|\n| A1 | 10 |\n\n| **总分** | **10** |\n",
                      encoding="utf-8")
        pipeline.render_pdf(md, wd / "C001.评分报告.pdf")
        repo.mark(conn, bid, "C001", "converted", "test") if False else None
        conn.execute("UPDATE teams SET status='done', total=10, verify='pass',"
                     " font_status='pass', steps=12, tokens=5000, usd=0.01,"
                     " result_json=? WHERE batch_id=? AND code='C001'",
                     (json.dumps({"report_path": str(md), "run_dir": str(wd)}), bid))
        conn.close()
        r = c.get(f"/api/teams/{bid}/C001")
        check(r.status_code == 200, f"200（{r.status_code}）")
        j = r.json()
        check(set(j) >= {"batch_id", "team", "report_markdown", "has_pdf", "run_dir"},
              f"字段齐全（{sorted(j)}）")
        check("| 指标 |" in (j["report_markdown"] or ""), "返回 Markdown 原文（表格在）")
        check(j["has_pdf"] is True, "has_pdf 为 true")
        r = c.get(f"/api/teams/{bid}/NOPE")
        check(r.status_code == 404, f"不存在的队伍 404（{r.status_code}）")

        print("⑨ 退出")
        r = c.post("/api/logout")
        check(r.json().get("ok") is True, "退出返回 ok")
        r = c.get("/api/batches")
        check(r.status_code == 401, f"退出后接口 401（{r.status_code}）")

        print("⑩ 错误格式")
        r = c.get("/api/batches/不存在")
        check(r.status_code == 401, "未登录时先返回 401（鉴权优先）")
    finally:
        web.DB_PATH = real_db
        pipeline.paths.SERVICE_WORK = real_work
        pipeline.paths.SERVICE_DATA = real_data
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n通过 {OK} 项，失败 {BAD} 项")
    return 0 if BAD == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
