# -*- coding: utf-8 -*-
"""M1 功能自测：登录门禁 / 报告在线阅读 / 单篇下载 / 整批打包 / 汇总表导出 / 筛选排序。

用 FastAPI TestClient 走真实路由与中间件，**不调模型、不花钱**。
临时数据库 + 临时报告文件，跑完清理。
"""
import io
import json
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE))
from fastapi.testclient import TestClient  # noqa: E402

from app import auth, db, pipeline, repo, web  # noqa: E402

OK = BAD = 0
PASSWORD = auth.PASSWORD


def check(cond, msg):
    global OK, BAD
    if cond:
        OK += 1
        print(f"  [OK]   {msg}")
    else:
        BAD += 1
        print(f"  [FAIL] {msg}")


SAMPLE_MD = """# 《技术报告》评分报告

## 一、二级指标评分明细表

| 指标 | 得分 | 满分 | 档位 | 依据 |
|---|---|---|---|---|
| A1 数据采集 | 10 | 12 | 优 | 方案完整 |
| D1 格式 | 8 | 10 | 良 | 基本规范 |

| **总分** | **18** | **22** |

## 二、分散点

见 p7 图3。
"""


def main():
    tmp = Path(tempfile.mkdtemp(prefix="m1_test_"))
    real_db = web.DB_PATH
    real_work = pipeline.paths.SERVICE_WORK
    try:
        web.DB_PATH = tmp / "t.db"
        # 关键：工作区也必须重定向。临时库的批次号会和真实库撞号，
        # 若沿用全局 SERVICE_WORK，清理时会删掉真实批次的报告文件（踩过）。
        pipeline.paths.SERVICE_WORK = tmp / "service-work"
        conn = db.connect(web.DB_PATH)
        bid = repo.create_batch(conn, name="M1 自测批次", rubric_id="intl-2026-r1",
                                policy_id="default-v2", fact_version="facts-v4")
        repo.add_teams(conn, bid, [
            {"code": "C001", "school": "示例甲大学", "source_type": "pdf"},
            {"code": "C002", "school": "示例丁大学", "source_type": "pdf"},
        ])
        repo.confirm_gate(conn, bid, "test")
        for c in ("C001", "C002"):
            repo.mark(conn, bid, c, "converted", "test")
        # 造一份报告（md + pdf）并把 C001 标成 done
        wd = pipeline.work_dir(bid, "C001")
        md = wd / "C001.评分报告.md"
        md.write_text(SAMPLE_MD, encoding="utf-8")
        pipeline.render_pdf(md, wd / "C001.评分报告.pdf")
        repo.mark(conn, bid, "C001", "graded", "test", total=78, steps=20,
                  tokens=88000, usd=0.018)
        repo.mark(conn, bid, "C001", "normalized", "test")
        repo.mark(conn, bid, "C001", "verified", "test", verify="pass", font_status="pass")
        repo.mark(conn, bid, "C001", "rendered", "test")
        repo.mark(conn, bid, "C001", "done", "test",
                  result_json=json.dumps({"report_path": str(md), "run_dir": str(wd)}))
        conn.close()

        client = TestClient(web.app, follow_redirects=False)

        print("① 未登录被拦住")
        r = client.get("/")
        check(r.status_code == 303 and "/login" in r.headers.get("location", ""),
              f"首页跳登录（{r.status_code} → {r.headers.get('location')}）")
        r = client.get("/api/batches")
        check(r.status_code == 401, f"接口返回 401（{r.status_code}）")
        r = client.get("/healthz")
        check(r.status_code == 200, "健康检查不需要登录")

        print("② 登录")
        r = client.get("/login")
        check(r.status_code == 200 and "口令" in r.text, "登录页可见")
        r = client.post("/login", data={"password": "wrong-xxx", "next": "/"})
        check(r.status_code == 401, f"错口令被拒（{r.status_code}）")
        r = client.post("/login", data={"password": PASSWORD, "next": "/"})
        check(r.status_code == 303, f"对口令通过（{r.status_code}）")
        r = client.get("/")
        check(r.status_code == 200, "登录后首页可访问")

        # 运行期限额对外可见（前端文案用 /api/settings，不能写死 6 GB）
        from app import storage
        r = client.get("/api/settings")
        check(r.status_code == 200 and r.json().get("max_upload_gb") == storage.settings.MAX_UPLOAD_GB,
              f"/api/settings 给出真实上传上限（{r.json().get('max_upload_gb') if r.status_code == 200 else r.status_code}）")
        r = client.get("/batches/new")
        check(r.status_code == 200 and f"{storage.settings.MAX_UPLOAD_GB:g} GB" in r.text,
              "旧新建页显示的是当前上限，不是写死的 6/8 GB")

        print("③ 报告在线阅读")
        r = client.get(f"/teams/{bid}/C001")
        check(r.status_code == 200, f"报告页 200（{r.status_code}）")
        check("<table>" in r.text, "Markdown 表格渲染成 HTML 表格")
        check("数据采集" in r.text and "78" in r.text, "报告正文与总分都在页面上")
        check("下载 PDF" in r.text, "页面上有下载入口")
        r = client.get(f"/teams/{bid}/C002")
        check(r.status_code == 200 and "还没有可显示的报告" in r.text,
              "未出分的队伍给出明确提示，不是空白页")

        print("④ 单篇下载")
        r = client.get(f"/teams/{bid}/C001/report.pdf?dl=1")
        check(r.status_code == 200, f"下载 200（{r.status_code}）")
        check(r.headers.get("content-type") == "application/pdf", "Content-Type 是 PDF")
        check("attachment" in r.headers.get("content-disposition", ""), "是下载而不是内嵌")
        check(r.content[:5] == b"%PDF-", "确实是有效 PDF")
        r = client.get(f"/teams/{bid}/C002/report.pdf")
        check(r.status_code == 404, f"无报告时返回 404（{r.status_code}）")

        print("⑤ 整批打包")
        r = client.get(f"/batches/{bid}/export.zip")
        check(r.status_code == 200, f"zip 200（{r.status_code}）")
        z = zipfile.ZipFile(io.BytesIO(r.content))
        names = z.namelist()
        check(any(n.endswith(".pdf") for n in names), f"含 PDF（{names}）")
        check("汇总表.csv" in names, "含汇总表.csv")
        csv_text = z.read("汇总表.csv").decode("utf-8-sig")
        check("C001" in csv_text and "C002" in csv_text, "汇总表含两支队")

        print("⑥ 汇总表导出（xlsx）")
        r = client.get(f"/batches/{bid}/export.xlsx")
        check(r.status_code == 200, f"xlsx 200（{r.status_code}）")
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(r.content))
        ws = wb.active
        check(ws.max_row == 3, f"表头 + 2 行数据（{ws.max_row} 行）")
        check(ws.cell(row=1, column=1).value == "队号", "表头正确")
        vals = [ws.cell(row=i, column=1).value for i in (2, 3)]
        check(set(vals) == {"C001", "C002"}, f"队号在表里（{vals}）")

        print("⑦ 筛选、搜索、排序")
        # 注意：审计流水区总是显示全量队号，所以判断"这一行在不在"要看行链接
        r = client.get(f"/batches/{bid}?q=示例甲")
        check(f"/teams/{bid}/C001" in r.text and f"/teams/{bid}/C002" not in r.text,
              "按学校搜索生效（表格只剩 C001）")
        r = client.get(f"/batches/{bid}?status=done")
        check(f"/teams/{bid}/C001" in r.text and f"/teams/{bid}/C002" not in r.text,
              "按状态筛选生效（表格只剩 done 的 C001）")
        r = client.get(f"/batches/{bid}?sort=score_desc")
        check(r.status_code == 200, "按分数排序不报错")
        r = client.get(f"/batches/{bid}?q=不存在的队")
        check("共 2 队" in r.text, "无匹配时仍显示总数提示")

        print("⑧ 退出")
        r = client.post("/logout")
        check(r.status_code == 303, "退出跳转")
        r = client.get("/")
        check(r.status_code == 303, "退出后重新被拦住")
    finally:
        web.DB_PATH = real_db
        pipeline.paths.SERVICE_WORK = real_work
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n通过 {OK} 项，失败 {BAD} 项")
    return 0 if BAD == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
