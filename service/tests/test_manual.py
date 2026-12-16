# -*- coding: utf-8 -*-
"""人工复核（评分报告手动修改）自测。不调模型，走真实路由 + 临时库。

覆盖：
  ① v4 → v5 迁移：teams 加 manual_json/manual_by/manual_at，旧数据无损
  ② 报告接口返回结构化字段（report / ai / rubric / manual）
  ③ 合法修改：改得分 → 总分与汇总表自动重算、AI 原 md 不被改、PDF 重出
  ④ 非法修改：分数越界 / 档位不存在 / 文本超限 → 400 且不落库
  ⑤ 三~七节文本可改；“七”里的旧总分自动跟随
  ⑥ 恢复 AI 原判：清掉覆盖、总分复原
  ⑦ 批次队伍列表带 ·已复核· 标记
"""
import copy
import json
import shutil
import sys
import tempfile
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE))
from fastapi.testclient import TestClient  # noqa: E402

from app import auth, db, editing, pipeline, repo, reports, web  # noqa: E402

OK = BAD = 0


def check(cond, msg):
    global OK, BAD
    if cond:
        OK += 1
        print(f"  [OK]   {msg}")
    else:
        BAD += 1
        print(f"  [FAIL] {msg}")


def sample_md(rubric: dict):
    """按细则生成一份合法的评分报告 md。"""
    st = rubric["structure"]
    bands = st["bands"]
    band = bands[1]                      # 良
    scores = {}
    rows = []
    for ind in st["indicators"]:
        lo, hi = ind["bands"][band]
        score = hi
        scores[ind["code"]] = score
        rows.append(f"| {ind['code']} {ind['name']} | {ind['full']} | {score} | {band} | "
                    f"依据 | 扣分 | 建议 |")
    lines = ["## 一、二级指标评分明细表", "",
             "| 二级指标 | 满分 | 得分 | 档位 | 核心依据 | 主要扣分点 | 改进建议 |",
             "| --- | ---: | ---: | --- | --- | --- | --- |"] + rows + [
             "", "## 二、分数汇总", "",
             "| 一级指标 | 满分 | 得分 |", "| --- | ---: | ---: |"]
    total = 0
    for g in st["groups"]:
        s = sum(scores[m] for m in g["members"] if m in scores)
        total += s
        lines.append(f"| {g['code']} {g['name']} | {g['full']} | {s} |")
    lines += [f"| **总分** | **{rubric['total']}** | **{total}** |", ""]
    lines += ["## 三、主要优点（≤5 条）", "", "1. 原始优点。", "",
              "## 四、关键扣分点（≤5 条）", "", "1. 原始扣分点。", "",
              "## 五、改进建议（≤5 条）", "", "1. 原始建议。", "",
              "## 六、总体评价（简洁）", "", "原始总体评价。", "",
              "## 七、最终结论（含总分）", "", f"最终得分：**{total}/100**。原始结论。", "",
              f"META|title=测试作品|school=示例学校|total={total}"]
    return "\n".join(lines) + "\n", total


def main():
    tmp = Path(tempfile.mkdtemp(prefix="manual_test_"))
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

        # ① v4 → v5 迁移 ────────────────────────────────────────────────
        print("① v4 → v5 迁移")
        import sqlite3
        old = tmp / "v4.db"
        ddl_v4 = "\n".join(l for l in db.DDL.splitlines()
                           if "manual_json" not in l and "manual_by" not in l
                           and "manual_at" not in l)
        c0 = sqlite3.connect(old)
        c0.executescript(ddl_v4)
        c0.execute("INSERT OR REPLACE INTO schema_meta(key,value) VALUES('version','4')")
        c0.execute("INSERT INTO batches(id,name,rubric_id,policy_id,fact_version,status,"
                   "created_at,updated_at) VALUES('b20260101-01','旧批次','intl-2026-r1',"
                   "'default-v2','facts-v4','finished','2026-01-01','2026-01-01')")
        c0.execute("INSERT INTO teams(batch_id,code,status,total,created_at,updated_at)"
                   " VALUES('b20260101-01','C001','done',77,'2026-01-01','2026-01-01')")
        c0.commit()
        c0.close()
        conn = db.connect(old)
        ver = conn.execute("SELECT value FROM schema_meta WHERE key='version'").fetchone()["value"]
        cols = {r[1] for r in conn.execute("PRAGMA table_info(teams)")}
        check(ver == "5", f"版本 4 → 5（现 {ver}）")
        check({"manual_json", "manual_by", "manual_at"} <= cols, "teams 加了人工复核三列")
        t = conn.execute("SELECT total FROM teams WHERE code='C001'").fetchone()
        check(t is not None and t["total"] == 77, "旧数据无损（队伍总分 77）")
        conn.close()

        # 准备：一个带 AI 报告的队伍 ─────────────────────────────────────
        conn = db.connect(web.DB_PATH)
        rubric = editing.load_rubric_dict("intl-2026-r1")
        md_text, total = sample_md(rubric)
        bid = repo.create_batch(conn, name="人工复核自测", rubric_id="intl-2026-r1",
                                policy_id="default-v2", fact_version="facts-v4")
        repo.add_teams(conn, bid, [{"code": "C001", "school": "示例学校",
                                    "source_type": "pdf"},
                                   {"code": "C002", "school": "无报告学校",
                                    "source_type": "pdf"}])
        repo.confirm_gate(conn, bid, "test")
        wd = pipeline.work_dir(bid, "C001")
        md_path = wd / "C001.评分报告.md"
        md_path.write_text(md_text, encoding="utf-8")
        conn.execute("UPDATE teams SET total=?, verify='pass', font_status='pass'"
                     " WHERE batch_id=? AND code=?", (total, bid, "C001"))
        ai_before = md_path.read_bytes()

        c = TestClient(web.app, follow_redirects=False)
        r = c.post("/api/login", json={"password": auth.PASSWORD})
        check(r.status_code == 200, "登录成功")

        # ② 报告接口结构化字段 ──────────────────────────────────────────
        print("② 报告接口结构化字段")
        r = c.get(f"/api/teams/{bid}/C001")
        check(r.status_code == 200, f"GET 报告 200（{r.status_code}）")
        d = r.json()
        check({"report", "ai", "rubric", "manual"} <= set(d), "含 report/ai/rubric/manual")
        check(len(d["report"]["items"]) == len(rubric["structure"]["indicators"]),
              f"report.items {len(d['report']['items'])} 个指标")
        check(d["report"]["total"] == total, f"当前总分 {total}")
        check(d["ai"]["total"] == total, "ai.total 与当前一致")
        check(d["manual"] is None and d["team"]["reviewed"] is False, "初始未复核")
        check(d["rubric"]["id"] == "intl-2026-r1" and d["rubric"]["bands"],
              "带 rubric（供前端做档位下拉）")
        item0 = d["report"]["items"][0]
        check({"code", "name", "full", "bands", "score", "band", "evidence",
               "deduction", "advice"} <= set(item0), "明细项字段齐全")
        check(d["team"].get("title") == "测试作品", f"team.title 有值（{d['team'].get('title')}）")
        check("scored_at" in d["team"], "team.scored_at 字段存在")
        check(d["team"].get("ai_total") == total, "team.ai_total = AI 原总分")
        ai0 = d["ai"]
        check({"total", "items", "sections"} <= set(ai0 or {}), "ai 含 total/items/sections")
        c0 = item0["code"]
        a0 = (ai0.get("items") or {}).get(c0) or {}
        check({"score", "band", "evidence", "deduction", "advice"} <= set(a0),
              "ai.items 含三段原文文本")
        check(a0.get("evidence") == item0["evidence"], "ai 的 evidence 与当前一致（未复核时）")
        check({"3", "4", "5", "6", "7"} <= set((ai0.get("sections") or {})),
              "ai.sections 含 3~7 节 {title,text}")
        check(all({"title", "text"} <= set(v) for v in ai0["sections"].values()),
              "ai.sections 每节都有 title/text")
        check("META|" not in ai0["sections"]["7"]["text"], "ai.sections['7'] 不含 META 行")
        check("META|" not in d["report"]["sections"]["7"]["text"],
              "report.sections['7'] 也不含 META 行")

        # 无报告队伍：字段为 null 但不报错
        r = c.get(f"/api/teams/{bid}/C002")
        check(r.status_code == 200, f"无报告队伍 GET 200（{r.status_code}）")
        d_none = r.json()
        check(d_none["ai"] is None and d_none["report"] is None, "无报告：ai/report 为 null")
        check(d_none["team"].get("title") is None and d_none["team"].get("ai_total") is None,
              "无报告：title/ai_total 为 null")

        # 找一个可改动的指标（当前档位区间有宽度）
        target = None
        for it in d["report"]["items"]:
            rng = it["bands"].get(it["band"])
            if rng and rng[1] > rng[0]:
                target = it
                break
        check(target is not None, "找到可调分的指标")
        code = target["code"]
        new_score = target["score"] - 1     # 往下降 1 分，仍在本档

        # ③ 合法修改 ───────────────────────────────────────────────────
        print("③ 合法修改（改分数）")
        payload = {"reviewer": "张老师", "note": "复核修正",
                   "items": [{"code": code, "score": new_score}]}
        r = c.put(f"/api/teams/{bid}/C001/report", json=payload)
        check(r.status_code == 200, f"PUT 200（{r.status_code}）")
        d2 = r.json()
        it2 = next(x for x in d2["report"]["items"] if x["code"] == code)
        check(it2["score"] == new_score, f"{code} 得分改为 {new_score}")
        check(d2["report"]["total"] == total - 1, f"总分自动变为 {total - 1}")
        check(d2["team"]["total"] == total - 1, "team.total 已更新")
        check(d2["team"]["reviewed"] is True and d2["manual"]["reviewer"] == "张老师",
              "标记已复核 + 记录复核人")
        check(d2["ai"] == d["ai"], "人工复核后 ai（AI 原判）完全不变")
        check(d2["team"]["ai_total"] == total, "team.ai_total 仍是 AI 原总分")
        check(d2["team"].get("title") == "测试作品", "team.title 不随复核变化")
        check(md_path.read_bytes() == ai_before, "AI 原 report.md 未被改动")
        row = conn.execute("SELECT total, manual_by, manual_json FROM teams"
                           " WHERE batch_id=? AND code=?", (bid, "C001")).fetchone()
        check(row["total"] == total - 1 and row["manual_by"] == "张老师",
              "库里 total / manual_by 落盘")
        check(row["manual_json"] and "items" in json.loads(row["manual_json"]),
              "manual_json 是完整覆盖快照")
        check(reports.pdf_path(bid, "C001").exists(), "PDF 已按人工版重出")
        ev = conn.execute("SELECT COUNT(*) AS n FROM events WHERE action='report.manual'").fetchone()
        check(ev["n"] >= 1, "事件表记了 report.manual")
        # 报告文本里应是新分数
        check(f"| {new_score:g} |" in (d2["report_markdown"] or ""), "人读版 md 里能看到新分数")

        # ④ 非法修改 ───────────────────────────────────────────────────
        print("④ 非法修改被拒")
        r = c.put(f"/api/teams/{bid}/C001/report",
                  json={"items": [{"code": code, "score": 999}]})
        check(r.status_code == 400, f"分数越界 → 400（{r.status_code}）")
        check("不在" in r.text or "硬校验" in r.text, "错误信息说明不合法")

        r = c.put(f"/api/teams/{bid}/C001/report",
                  json={"items": [{"code": code, "band": "不存在档"}]})
        check(r.status_code == 400, f"档位不存在 → 400（{r.status_code}）")

        r = c.put(f"/api/teams/{bid}/C001/report",
                  json={"items": [{"code": code, "evidence": "x" * 151}]})
        check(r.status_code == 400, f"文本 151 字 → 400（{r.status_code}）")
        r = c.put(f"/api/teams/{bid}/C001/report",
                  json={"sections": {"7": "y" * 1501}})
        check(r.status_code == 400, f"小节 1501 字 → 400（{r.status_code}）")
        r = c.put(f"/api/teams/{bid}/C001/report", json={"items": [{"code": "ZZ9", "score": 1}]})
        check(r.status_code == 400, f"未知指标 → 400（{r.status_code}）")

        # 失败后状态没被改坏
        row = conn.execute("SELECT total, manual_json FROM teams WHERE batch_id=? AND code=?",
                           (bid, "C001")).fetchone()
        check(row["total"] == total - 1, "失败请求不改变已保存结果")

        # ⑤ 三~七文本可改 + 旧总分自动跟随 ──────────────────────────────
        print("⑤ 三~七文本 & 结论总分同步")
        r = c.put(f"/api/teams/{bid}/C001/report",
                  json={"sections": {"3": "1. 新的优点文本。",
                                     "4": "1. 新的扣分点。",
                                     "5": "1. 新的改进建议。",
                                     "6": "新的总体评价。",
                                     "7": f"最终得分：**{total - 1}/100**。新的结论。"}})
        check(r.status_code == 200, f"改三~七 200（{r.status_code}）")
        d3 = r.json()
        check("新的优点文本" in d3["report"]["sections"]["3"]["text"], "第 3 节文本已改")
        check("新的结论" in d3["report_markdown"], "第 7 节文本已改")
        # 再改分数（不传 sections），旧的“最终得分”应自动跟随
        payload2 = {"items": [{"code": code, "score": target["score"]}]}   # 改回原分
        r = c.put(f"/api/teams/{bid}/C001/report", json=payload2)
        check(r.status_code == 200, f"改回分数 200（{r.status_code}）")
        d4 = r.json()
        check(d4["report"]["total"] == total, f"总分回到 {total}")
        s7 = d4["report"]["sections"]["7"]["text"]
        check(f"{total}/100" in s7, f"“最终得分”自动跟随新总分（{s7[:30]}…）")

        # ⑥ 恢复 AI 原判 ────────────────────────────────────────────────
        print("⑥ 恢复 AI 原判")
        r = c.post(f"/api/teams/{bid}/C001/report/reset")
        check(r.status_code == 200, f"reset 200（{r.status_code}）")
        d5 = r.json()
        check(d5["manual"] is None and d5["team"]["reviewed"] is False, "人工版已清除")
        check(d5["report"]["total"] == total, f"总分恢复为 AI 原判 {total}")
        check(d5["report"]["sections"]["3"]["text"] == "1. 原始优点。", "第 3 节恢复原文")
        check(md_path.read_bytes() == ai_before, "AI 原件始终未被改")
        ev2 = conn.execute("SELECT COUNT(*) AS n FROM events WHERE action='report.reset'").fetchone()
        check(ev2["n"] >= 1, "事件表记了 report.reset")

        # ⑦ 列表带复核标记 ──────────────────────────────────────────────
        print("⑦ 队伍列表的复核标记")
        c.put(f"/api/teams/{bid}/C001/report", json={"reviewer": "李老师",
                                                      "items": [{"code": code, "score": new_score}]})
        rows2 = c.get(f"/api/batches/{bid}/teams").json()
        t0 = next(x for x in rows2 if x["code"] == "C001")
        check(t0.get("reviewed") is True and t0.get("manual_by") == "李老师",
              "列表里 reviewed=True / manual_by 有值")
        check(t0.get("title") == "测试作品", f"列表 title 有值（{t0.get('title')}）")
        check(t0.get("ai_total") == total, f"列表 ai_total 是 AI 原总分（{t0.get('ai_total')}）")
        check(t0.get("total") == total - 1, "列表 total 是当前生效分（人工后）")
        t_none = next(x for x in rows2 if x["code"] == "C002")
        check(t_none.get("title") is None and t_none.get("ai_total") is None,
              "无报告队伍：列表 title/ai_total 为 None")
        c.post(f"/api/teams/{bid}/C001/report/reset")
        rows3 = c.get(f"/api/batches/{bid}/teams").json()
        t3 = next(x for x in rows3 if x["code"] == "C001")
        check(t3.get("reviewed") is False, "reset 后 reviewed=False")
        check(t3.get("total") == total == t3.get("ai_total"),
              "reset 后 total == ai_total")
        check(t3.get("title") == "测试作品", "reset 后 title 不变")

        conn.close()
    finally:
        web.DB_PATH = real["db"]
        pipeline.paths.SERVICE_WORK = real["work"]
        pipeline.paths.SERVICE_DATA = real["data"]
        pipeline.paths.GRADER_OUT = real["out"]
        pipeline.paths.RUBRICS_DATA = real["rubrics"]
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n通过 {OK} 项，失败 {BAD} 项")
    return 0 if BAD == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
