# -*- coding: utf-8 -*-
"""评分细则导入自测：不调模型（桩替代），走真实路由/数据库/文件。

覆盖：
  ① v3 → v4 旧库迁移无损（rubrics 表建好、历史批次还在）
  ② 内置细则登记 + 列表/详情形状（RubricSummary / RubricDetail）
  ③ 导入（文本层）→ draft、ID 规则 rYYYYMMDD-NN、四份落盘文件
  ④ 错误回灌自修：首轮不通过 → 第二轮通过（trace 记录 attempts=2）
  ⑤ 白名单越界：非白名单 check 被判错且不能入库
  ⑥ 轻量纠偏：改区间/改 checks → 实时重校验；停用的 check 不进摘要
  ⑦ 状态机：active↔archived；active 不可改；draft 不能停用
  ⑧ 删除保护：内置不可删；被批次引用不可删；未引用 draft 可删（目录一起删）
  ⑨ 接口：未登录 401、原 PDF 直链、批次创建校验 rubric 存在且 active
  ⑩ rubric 透传：pipeline.grade 把 rubric 传给 agent
"""
import copy
import json
import sys
import tempfile
import uuid
import zipfile
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE))
from fastapi.testclient import TestClient  # noqa: E402

from app import auth, db, pipeline, repo, rubrics, web  # noqa: E402

OK = BAD = 0


def check(cond, msg):
    global OK, BAD
    if cond:
        OK += 1
        print(f"  [OK]   {msg}")
    else:
        BAD += 1
        print(f"  [FAIL] {msg}")


# ── 样例数据 ────────────────────────────────────────────────────────────
def valid_doc():
    bands = {"优": [8, 10], "良": [5, 7], "中": [2, 4], "差": [0, 1]}
    def crit(name):
        return {"优": f"{name}做得很好", "良": f"{name}基本达标",
                "中": f"{name}有较多问题", "差": f"{name}不达标"}
    return {
        "event": "测试赛事",
        "track": "测试赛区",
        "doc_type": "技术报告",
        "edition": "2026",
        "total": 30,
        "structure": {
            "bands": ["优", "良", "中", "差"],
            "score_integer": True,
            "groups": [
                {"code": "A", "name": "技术方案", "full": 20, "members": ["A1", "A2"]},
                {"code": "B", "name": "文本规范", "full": 10, "members": ["B1"]},
            ],
            "indicators": [
                {"code": "A1", "group": "A", "name": "方案完整性", "full": 10, "bands": copy.deepcopy(bands)},
                {"code": "A2", "group": "A", "name": "数据支撑", "full": 10, "bands": copy.deepcopy(bands)},
                {"code": "B1", "group": "B", "name": "行文规范", "full": 10, "bands": copy.deepcopy(bands)},
            ],
        },
        "criteria": {"A1": crit("方案"), "A2": crit("数据"), "B1": crit("行文")},
        "checks": [
            {"id": "body_wordcount", "type": "text_length", "desc": "正文≥4000字",
             "target": "body", "op": ">=", "value": 4000, "feeds": ["B1"]},
            {"id": "font_profile", "type": "pdf_font_profile", "desc": "正文仿宋四号",
             "expect": [{"role": "body", "family": "仿宋", "size_pt": 14, "label": "四号"}],
             "feeds": ["A1"]},
        ],
        "review": {"unmapped_rules": [
            {"indicator": "B1", "rule": "1 倍行间距", "reason": "暂无程序硬核验工具，由 AI 语义/视觉把握"}]},
    }


def stub_chat(payload, calls=None):
    def _c(messages, max_tokens=0, timeout=0):
        if calls is not None:
            calls.append(messages)
        return {"content": json.dumps(payload, ensure_ascii=False),
                "usage": {"total_tokens": 100}, "model": "stub", "elapsed_s": 0.01}
    return _c


def make_pdf(tmp: Path) -> bytes:
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page()
    for i in range(12):
        page.insert_text((50, 60 + i * 18),
                         f"技术报告评分细则 第{i + 1}条 优：完整说明 良：基本完整", fontname="china-s", fontsize=10)
    raw = doc.tobytes()
    doc.close()
    return raw


def tiny_zip(tmp: Path) -> Path:
    zp = tmp / "小包.zip"
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("线上答辩3组/C001示例甲大学/技术报告.pdf",
                   b"%PDF-1.4\n% stub\n%%EOF\n")
    return zp


def tiny_roster(tmp: Path) -> Path:
    p = tmp / "名单.csv"
    p.write_text("队号,学校,组别\nC001,示例甲大学,线上答辩3组\n", encoding="utf-8-sig")
    return p


def main():
    tmp = Path(tempfile.mkdtemp(prefix="rubrics_test_"))
    real = {
        "db": web.DB_PATH,
        "work": pipeline.paths.SERVICE_WORK,
        "data": pipeline.paths.SERVICE_DATA,
        "out": pipeline.paths.GRADER_OUT,
        "rubrics": pipeline.paths.RUBRICS_DATA,
    }
    try:
        web.DB_PATH = tmp / "t.db"
        pipeline.paths.SERVICE_WORK = tmp / "service-work"
        pipeline.paths.SERVICE_DATA = tmp / "service-data"
        pipeline.paths.GRADER_OUT = tmp / "grader-out"
        pipeline.paths.RUBRICS_DATA = tmp / "rubrics"

        # ① v3 → v4 迁移 ────────────────────────────────────────────────
        print("① v3 → v4 旧库迁移")
        import sqlite3
        old_db = tmp / "old.db"
        c0 = sqlite3.connect(old_db)
        c0.executescript(db.DDL)
        c0.execute("DROP TABLE rubrics")                 # 模拟 v3 没这张表
        c0.execute("INSERT OR REPLACE INTO schema_meta(key,value) VALUES('version','3')")
        c0.execute("INSERT INTO batches(id,name,rubric_id,policy_id,fact_version,status,"
                   "created_at,updated_at) VALUES('b20260101-01','历史批次','intl-2026-r1',"
                   "'default-v2','facts-v4','finished','2026-01-01','2026-01-01')")
        c0.commit()
        c0.close()
        conn = db.connect(old_db)
        ver = conn.execute("SELECT value FROM schema_meta WHERE key='version'").fetchone()["value"]
        check(ver == str(db.SCHEMA_VERSION), f"版本号 3 → {db.SCHEMA_VERSION}（现 {ver}）")
        tables = {r["name"] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        check("rubrics" in tables, "rubrics 表已建")
        b = conn.execute("SELECT name FROM batches WHERE id='b20260101-01'").fetchone()
        check(b is not None and b["name"] == "历史批次", "历史批次数据无损")
        conn.close()

        # ② 内置细则登记 + 列表/详情 ─────────────────────────────────────
        print("② 内置细则登记")
        conn = db.connect(web.DB_PATH)
        added = rubrics.sync_builtin(conn)
        check(added >= 1, f"登记内置细则 {added} 条")
        added2 = rubrics.sync_builtin(conn)
        check(added2 == 0, "重复登记幂等（第二次 0 条）")
        row = conn.execute("SELECT * FROM rubrics WHERE id='intl-2026-r1'").fetchone()
        check(row is not None and row["source"] == "builtin" and row["status"] == "active",
              "intl-2026-r1 = builtin / active")
        lst = rubrics.list_summaries(conn, status="active")
        check(any(x["id"] == "intl-2026-r1" for x in lst), "list 含内置细则")
        d0 = rubrics.detail(conn, "intl-2026-r1")
        check({"meta", "rubric", "validation", "unmapped_rules", "available_checks",
               "has_source_pdf", "human_markdown"} <= set(d0), "Detail 字段齐全")
        check(d0["has_source_pdf"] is False, "内置无 source.pdf")
        check([a["type"] for a in d0["available_checks"]] == ["text_length", "pdf_font_profile"],
              "available_checks 仅白名单两类")
        check(all("default_item" in a for a in d0["available_checks"]), "每项带 default_item")
        check(d0["validation"]["ok"] is True, "内置细则校验 ok")
        check(bool(d0["human_markdown"]), "human_markdown 非空")

        # ③ 导入（桩模型）───────────────────────────────────────────────
        print("③ 导入（文本层 + 桩模型）")
        pdf = make_pdf(tmp)
        calls = []
        dA = rubrics.import_pdf(
            conn, pdf, "测试评分细则.pdf",
            {"name": "测试赛区 · 2026 技术报告", "event": "测试赛事", "track": "测试赛区",
             "edition": "2026"}, chat=stub_chat(valid_doc(), calls))
        ridA = dA["meta"]["id"]
        check(ridA.startswith("r") and "-" in ridA, f"ID 规则 rYYYYMMDD-NN（{ridA}）")
        check(dA["meta"]["status"] == "draft", "导入后状态 draft")
        check(dA["meta"]["source"] == "imported", "source=imported")
        check(dA["validation"]["ok"] is True, "桩返回合法 → 校验通过")
        check(dA["meta"]["checks_summary"] == ["正文字数 ≥4000 (B1)", "正文仿宋 14pt (A1)"],
              f"checks_summary 正确（{dA['meta']['checks_summary']}）")
        check(len(dA["unmapped_rules"]) == 1 and dA["unmapped_rules"][0]["indicator"] == "B1",
              "unmapped_rules 透出")
        ddir = pipeline.paths.RUBRICS_DATA / ridA
        check(all((ddir / f).is_file() for f in
                  ("source.pdf", "rubric.yaml", "validation.json", "import_trace.json")),
              "四份文件落盘")
        check(len(calls) == 1, "只调了一次模型")

        # ④ 错误回灌自修 ────────────────────────────────────────────────
        print("④ 错误回灌自修")
        bad = valid_doc()
        bad["structure"]["indicators"][0]["bands"]["良"] = [4, 7]   # 与 优[8,10] 之间有空洞 8
        seq = [bad, valid_doc()]
        calls4 = []

        def chat4(messages, max_tokens=0, timeout=0):
            calls4.append(messages)
            payload = seq[min(len(calls4) - 1, len(seq) - 1)]
            return {"content": json.dumps(payload, ensure_ascii=False),
                    "usage": {"total_tokens": 100}, "model": "stub", "elapsed_s": 0.01}

        dB = rubrics.import_pdf(conn, pdf, "自修测试.pdf", {}, chat=chat4)
        ridB = dB["meta"]["id"]
        check(ridB != ridA, f"新 ID 自增（{ridB}）")
        check(len(calls4) == 2, f"第一次不通过 → 第二次重试（调用 {len(calls4)} 次）")
        sent = calls4[-1]
        feedback = sent[-1]["content"] if isinstance(sent[-1]["content"], str) else ""
        check("空洞" in feedback or "校验" in feedback, "重试消息里带上了校验错误")
        trace = json.loads((pipeline.paths.RUBRICS_DATA / ridB / "import_trace.json")
                           .read_text(encoding="utf-8"))
        check(trace["attempts"] == 2, f"trace attempts=2（实 {trace['attempts']}）")
        check(dB["validation"]["ok"] is True, "自修后校验通过")

        # ⑤ 白名单越界 ──────────────────────────────────────────────────
        print("⑤ 白名单越界")
        bad2 = valid_doc()
        bad2["checks"].append({"id": "page_num", "type": "page_count", "op": ">=", "value": 3,
                               "feeds": ["B1"]})
        dC = rubrics.import_pdf(conn, pdf, "越界测试.pdf", {},
                                chat=stub_chat(bad2))
        ridC = dC["meta"]["id"]
        check(dC["validation"]["ok"] is False, "非白名单 check → 校验不通过")
        check(any("白名单" in e or "尚未实现" in e for e in dC["validation"]["errors"]),
              "错误信息指出白名单")
        check(dC["meta"]["status"] == "draft", "失败仍落成 draft 供人看")

        # ⑥ 轻量纠偏 + ⑦ 状态机（走 API）──────────────────────────────
        print("⑥ 轻量纠偏 / ⑦ 状态机（API）")
        c = TestClient(web.app, follow_redirects=False)
        r = c.get("/api/rubrics")
        check(r.status_code == 401, f"未登录 → 401（{r.status_code}）")
        r = c.post("/api/login", json={"password": auth.PASSWORD})
        check(r.status_code == 200, "登录成功")
        r = c.get("/api/rubrics?status=active")
        check(r.status_code == 200 and any(x["id"] == "intl-2026-r1" for x in r.json()),
              "GET /api/rubrics?status=active 含内置")
        r = c.get(f"/api/rubrics/{ridC}")
        check(r.status_code == 200 and r.json()["validation"]["ok"] is False, "GET 详情（越界草案）")

        # 给 A 加一条停用的 check，检查摘要只算启用的
        body = {"checks": copy.deepcopy(valid_doc()["checks"]) + [
            {"id": "off_check", "type": "text_length", "desc": "停用项", "target": "body",
             "op": ">=", "value": 3000, "feeds": ["B1"], "enabled": False}]}
        r = c.put(f"/api/rubrics/{ridA}", json=body)
        check(r.status_code == 200, f"PUT 草案 200（{r.status_code}）")
        check("停用项" not in json.dumps(r.json()["meta"]["checks_summary"], ensure_ascii=False),
              "停用的 check 不进 checks_summary")

        # 改坏区间 → 校验失败；改回 → 通过
        broken = copy.deepcopy(valid_doc()["structure"])
        broken["indicators"][0]["bands"]["良"] = [4, 6]
        r = c.put(f"/api/rubrics/{ridA}", json={"structure": broken})
        check(r.status_code == 200 and r.json()["validation"]["ok"] is False,
              "改出区间空洞 → 校验立刻不通过")
        r = c.put(f"/api/rubrics/{ridA}",
                  json={"structure": valid_doc()["structure"], "total": 30})
        check(r.status_code == 200 and r.json()["validation"]["ok"] is True,
              "改回合法区间 → 校验通过")

        r = c.post(f"/api/rubrics/{ridC}/confirm", json={})
        check(r.status_code == 400, f"校验不通过不能确认入库（{r.status_code}）")
        r = c.post(f"/api/rubrics/{ridC}/archive", json={"archived": True})
        check(r.status_code == 400, f"草案不能停用（{r.status_code}）")

        r = c.post(f"/api/rubrics/{ridA}/confirm", json={})
        check(r.status_code == 200 and r.json()["meta"]["status"] == "active",
              "confirm → active")
        check(r.json()["rubric"].get("immutable") is True, "入库后 YAML immutable=true")
        r = c.put(f"/api/rubrics/{ridA}", json={"name": "改不了"})
        check(r.status_code == 400, f"active 不可修改（{r.status_code}）")
        r = c.post(f"/api/rubrics/{ridA}/archive", json={"archived": True})
        check(r.status_code == 200 and r.json()["status"] == "archived", "active → archived")
        r = c.post(f"/api/rubrics/{ridA}/archive", json={"archived": False})
        check(r.status_code == 200 and r.json()["status"] == "active", "archived → active")

        # 原 PDF 直链
        r = c.get(f"/rubrics/{ridA}/source.pdf")
        check(r.status_code == 200 and r.content[:5] == b"%PDF-", "原 PDF 直链 200 且是 PDF")
        r = c.get(f"/rubrics/{ridA}/source.pdf?dl=1")
        check("attachment" in (r.headers.get("content-disposition") or ""), "?dl=1 走附件下载")

        # ⑧ 删除保护 ────────────────────────────────────────────────────
        print("⑧ 删除保护")
        r = c.delete("/api/rubrics/intl-2026-r1")
        check(r.status_code == 400, f"内置细则不可删（{r.status_code}）")
        r = c.delete(f"/api/rubrics/{ridC}")
        check(r.status_code == 200 and r.json().get("deleted") == ridC, "未引用草案可删")

        # ⑨ 批次创建门禁 ────────────────────────────────────────────────
        print("⑨ 批次创建校验 rubric")
        zp, roster = tiny_zip(tmp), tiny_roster(tmp)
        with zp.open("rb") as zf, roster.open("rb") as rf:
            r = c.post("/api/batches",
                       files={"zip_file": (zp.name, zf, "application/zip"),
                              "roster_file": (roster.name, rf, "text/csv")},
                       data={"name": "细则不存在", "rubric_id": "r20990101-01"})
        check(r.status_code == 400, f"rubric 不存在 → 400（{r.status_code}）")
        with zp.open("rb") as zf, roster.open("rb") as rf:
            r = c.post("/api/batches",
                       files={"zip_file": (zp.name, zf, "application/zip"),
                              "roster_file": (roster.name, rf, "text/csv")},
                       data={"name": "草案细则", "rubric_id": ridB})
        check(r.status_code == 400, f"draft 细则不能被选 → 400（{r.status_code}）")
        with zp.open("rb") as zf, roster.open("rb") as rf:
            r = c.post("/api/batches",
                       files={"zip_file": (zp.name, zf, "application/zip"),
                              "roster_file": (roster.name, rf, "text/csv")},
                       data={"name": "启用细则", "rubric_id": ridA})
        check(r.status_code == 200, f"active 细则可建批 → 200（{r.status_code}）")
        bid = r.json().get("batch_id") if r.status_code == 200 else None
        if bid:
            b = c.get(f"/api/batches/{bid}").json()
            check(b.get("rubric_id") == ridA, "批次记住了 rubric_id")
            r = c.delete(f"/api/rubrics/{ridA}")
            check(r.status_code == 400, f"被批次引用不可删（{r.status_code}）")
            r = c.delete(f"/api/rubrics/{ridB}")
            check(r.status_code == 200, "未引用草案 B 可删")
            ddirB = pipeline.paths.RUBRICS_DATA / ridB
            check(not ddirB.exists(), "删除时目录一并清掉")

        # ⑩ rubric 透传 ─────────────────────────────────────────────────
        print("⑩ rubric 透传给 agent")
        captured = {}

        def fake_run(paper, **kw):
            captured.update(kw)
            return {"status": "invalid", "note": "桩", "steps": 0, "tokens": 0,
                    "billing": {}, "total": None}

        orig_run = pipeline.ga.run
        try:
            pipeline.ga.run = fake_run
            pipeline.grade(Path("x.pdf"), "C001", rubric="r20260101-07")
        finally:
            pipeline.ga.run = orig_run
        check(captured.get("rubric") == "r20260101-07",
              f"ga.run 收到 rubric（{captured.get('rubric')}）")

        # ⑩-b worker 从批次行读 rubric（不是写死默认）
        if bid:
            from app import worker
            got_ctx = {}
            orig_ctx = pipeline.load_ctx

            def fake_ctx(rubric_id=pipeline.DEFAULT_RUBRIC):
                got_ctx["rubric"] = rubric_id
                return {"rubric_id": rubric_id, "engine": "agent"}

            try:
                pipeline.load_ctx = fake_ctx
                worker.run_batch(bid, concurrency=1, db_path=web.DB_PATH, grade_limit=0)
            finally:
                pipeline.load_ctx = orig_ctx
            check(got_ctx.get("rubric") == ridA,
                  f"worker 按批次读取 rubric（{got_ctx.get('rubric')}）")

        conn.close()
    finally:
        web.DB_PATH = real["db"]
        pipeline.paths.SERVICE_WORK = real["work"]
        pipeline.paths.SERVICE_DATA = real["data"]
        pipeline.paths.GRADER_OUT = real["out"]
        pipeline.paths.RUBRICS_DATA = real["rubrics"]
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n通过 {OK} 项，失败 {BAD} 项")
    return 0 if BAD == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
