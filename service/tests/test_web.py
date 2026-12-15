# -*- coding: utf-8 -*-
"""HTTP 层集成验收（打真实服务）：登录 → 上传 → 识别页 → 确认 → 看板。

需要服务已在跑：
    python -m uvicorn app.web:app --port 8765
然后：
    python tests/test_web.py

服务没起时自动跳过（返回 0），可当烟雾测试。
"""
import csv
import shutil
import sys
import tempfile
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import requests  # noqa: E402
import test_ingest as ti  # noqa: E402

from app import auth  # noqa: E402
import paths  # noqa: E402

BASE = "http://127.0.0.1:8765"
OK = BAD = 0
S = requests.Session()


def check(cond, msg):
    global OK, BAD
    if cond:
        OK += 1
        print(f"  [OK]   {msg}")
    else:
        BAD += 1
        print(f"  [FAIL] {msg}")


def main():
    if not paths.BASELINE_MANIFEST.exists():
        print("跳过：缺少私有名单（公开仓库不含真实参赛队信息）")
        return 0
    try:
        requests.get(BASE + "/healthz", timeout=3)
    except Exception:  # noqa: BLE001
        print("服务未启动，跳过")
        return 0

    print("① 登录门禁")
    r = S.get(BASE + "/", timeout=10, allow_redirects=False)
    check(r.status_code in (302, 303) and "/login" in r.headers.get("location", ""),
          f"未登录访问首页被跳转到登录（{r.status_code}）")
    r = S.post(BASE + "/login", data={"password": auth.PASSWORD, "next": "/"}, timeout=10)
    check(r.status_code == 200, "登录成功并进入首页")
    check("批次" in r.text, "首页正常渲染")

    tmp = Path(tempfile.mkdtemp(prefix="web_test_"))
    bid = None
    try:
        zp = tmp / "第三批模拟.zip"
        ti.build_zip(zp)
        roster = tmp / "名单.csv"
        with roster.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["队号", "学校", "组别"])
            for c, s in [("C001", "示例甲大学"), ("C022", "示例乙大学"),
                         ("D019", "示例丙大学"), ("C099", "漏交大学")]:
                w.writerow([c, s, "线上答辩3组"])

        print("② 上传（multipart）")
        # 上传必须选一个「已启用」的细则（内置细则可能被停用）；从接口取当前的 active
        r = S.get(BASE + "/api/rubrics?status=active", timeout=20)
        active = r.json() if r.status_code == 200 else []
        if not active:
            print("跳过：当前没有已启用的评分细则（请先在评分细则页确认一份）")
            return 0
        active_rid = active[0]["id"]
        with zp.open("rb") as zf, roster.open("rb") as rf:
            r = S.post(BASE + "/batches",
                       files={"zip_file": (zp.name, zf, "application/zip"),
                              "roster_file": (roster.name, rf, "text/csv")},
                       data={"name": "HTTP 验收批次", "event": "逆向工程与创新设计",
                             "track": "国际赛道", "rubric_id": active_rid},
                       timeout=180)
        check(r.status_code == 200, f"上传后跟着重定向拿到识别页（{r.status_code}）")
        check("/identify" in r.url, f"落到识别页（{r.url}）")
        bid = r.url.split("/batches/")[1].split("/")[0]
        html = r.text
        check("识别结果" in html, "页面标题正确")
        check("对账不通过" in html, "对账不通过被醒目提示")
        check("C099" in html and "E099" in html, "缺失与多余都出现在页面上")
        check("conf high" in html, "识别表带置信度标签")

        print("③ 确认（表单提交）")
        r2 = S.post(f"{BASE}/batches/{bid}/confirm", data={}, timeout=180)
        check(r2.status_code == 200, f"确认后跳到看板（{r2.status_code}）")
        check(r2.url.split(BASE)[1] == f"/batches/{bid}", f"落在 /batches/{bid}")
        check("完成" in r2.text and "待处理" in r2.text, "看板显示统计")

        print("④ 数据一致性")
        teams = S.get(f"{BASE}/api/batches/{bid}/teams", timeout=20).json()
        codes = {t["code"] for t in teams}
        check(codes == {"C001", "C022", "D019", "E099", "C099"},
              f"建了 5 条队记录（{sorted(codes)}）")
        st = {t["code"]: t["status"] for t in teams}
        check(st["C099"] == "missing", "C099 是 missing")
        check(st["C001"] == "gated", "C001 进入 gated")

        print("⑤ 列表页与报告页")
        rl = S.get(BASE + "/", timeout=20)
        check(bid in rl.text, "批次出现在列表页")
        rp = S.get(f"{BASE}/teams/{bid}/C001", timeout=20)
        check(rp.status_code == 200, f"未出分的队伍也能打开报告页（{rp.status_code}）")
        check("还没有可显示的报告" in rp.text, "并给出明确提示而不是报错")

        print("⑥ 错误处理")
        r3 = S.post(f"{BASE}/batches", files={}, data={}, timeout=20)
        check(r3.status_code in (400, 422), f"不传文件返回 {r3.status_code}（不是 500）")
        r4 = S.get(f"{BASE}/batches/不存在的批次", timeout=20)
        check(r4.status_code == 404, f"不存在的批次返回 404（实际 {r4.status_code}）")
        r5 = S.get(f"{BASE}/teams/{bid}/不存在", timeout=20)
        check(r5.status_code == 404, f"不存在的队伍返回 404（实际 {r5.status_code}）")
    finally:
        # 收尾：删掉本次在真实库里建的批次，避免污染
        try:
            from app import cli, db, repo
            if bid:
                conn = db.connect(cli.DB_PATH)
                repo.delete_batch(conn, bid)
                conn.close()
                print(f"  （已清理测试批次 {bid}）")
        except Exception as e:  # noqa: BLE001
            print(f"  （清理批次失败：{e}）")
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n通过 {OK} 项，失败 {BAD} 项")
    return 0 if BAD == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
