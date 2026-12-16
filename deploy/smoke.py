# -*- coding: utf-8 -*-
"""上线冒烟测试：验证部署是否真的通了。**不调用模型、不花钱。**

跑通说明：服务在跑、登录可用、前端产物可加载、上传/识别/确认整条链路正常。
跑不通会指出卡在哪一步。

用法（在服务器上）：
    python deploy/smoke.py
    python deploy/smoke.py http://127.0.0.1:8000 你的口令
    GRADER_WEB_PASSWORD=xxx python deploy/smoke.py
"""
import io
import os
import sys
import zipfile

import requests

OK = BAD = 0


def check(cond, msg):
    global OK, BAD
    if cond:
        OK += 1
        print(f"  [OK]   {msg}")
    else:
        BAD += 1
        print(f"  [FAIL] {msg}")


def tiny_pack():
    """造一个 2 支队的最小安装包：只验证识别链路，不需要真 PDF 内容。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for code, school in (("C001", "演示大学甲"), ("C002", "演示大学乙")):
            z.writestr(f"线上答辩1组/{code}{school}/技术报告.pdf",
                       b"%PDF-1.4\n% smoked test placeholder\n%%EOF\n")
            z.writestr(f"线上答辩1组/{code}{school}/答辩PPT.pptx", b"x" * 256)
        z.writestr("__MACOSX/._junk.pdf", b"x" * 32)
    buf.seek(0)
    return buf


def roster():
    return ("队号,学校,组别\n"
            "C001,演示大学甲,线上答辩1组\n"
            "C002,演示大学乙,线上答辩1组\n").encode("utf-8-sig")


def main(argv):
    base = (argv[0] if argv else os.environ.get("GRADER_SMOKE_URL")
            or "http://127.0.0.1:8000").rstrip("/")
    pw = (argv[1] if len(argv) > 1 else os.environ.get("GRADER_WEB_PASSWORD") or "")
    print(f"冒烟测试目标：{base}\n")

    s = requests.Session()

    print("① 服务存活")
    try:
        r = s.get(base + "/healthz", timeout=10)
        check(r.status_code == 200 and r.json().get("ok") is True, f"/healthz → {r.text[:60]}")
    except Exception as e:  # noqa: BLE001
        check(False, f"连不上服务：{type(e).__name__}: {e}")
        print("\n结论：服务没起来，先看 journalctl -u grader -n 50")
        return 1

    print("② 前端产物")
    try:
        r = s.get(base + "/app/", timeout=10)
        check(r.status_code == 200 and "<div id=\"root\">" in r.text,
              "/app/ 返回了前端页面")
    except Exception as e:  # noqa: BLE001
        check(False, f"/app/ 打不开：{e}")

    print("③ 登录")
    if not pw:
        check(False, "没有提供口令（参数或环境变量 GRADER_WEB_PASSWORD）")
        return 1
    r = s.post(base + "/api/login", json={"password": pw}, timeout=10)
    check(r.status_code == 200, f"登录 → {r.status_code}")
    r = s.get(base + "/api/me", timeout=10)
    check(r.json().get("authenticated") is True, "/api/me 显示已登录")

    print("④ 评分细则接口（不花模型钱）")
    try:
        r = s.get(base + "/api/rubrics?status=active", timeout=15)
        items = r.json() if r.status_code == 200 else []
        ids = [x.get("id") for x in items] if isinstance(items, list) else []
        check(r.status_code == 200 and "intl-2026-r1" in ids,
              f"/api/rubrics?status=active → {r.status_code}，含内置 intl-2026-r1")
    except Exception as e:  # noqa: BLE001
        check(False, f"/api/rubrics 接口异常：{type(e).__name__}: {e}")

    print("⑤ 上传 + 识别（不调用模型）")
    r = s.post(base + "/api/batches",
               files={"zip_file": ("smoke.zip", tiny_pack(), "application/zip"),
                      "roster_file": ("smoke.csv", roster(), "text/csv")},
               data={"name": "冒烟测试（可删）"}, timeout=120)
    if r.status_code != 200:
        check(False, f"上传失败 {r.status_code}：{r.text[:160]}")
        return 1
    j = r.json()
    bid = j["batch_id"]
    check(True, f"识别成功，批次 {bid}")
    print(f"         体检：{j['triage'][:100]}")
    if not base.startswith("http"):
        pass
    idf = j["identify"]
    check(idf["stats"]["teams_identified"] == 2,
          f"识别出 2 队（实际 {idf['stats']['teams_identified']}）")
    check(idf["reconcile"]["ok"] is True, "对账通过（名单与包一致）")

    print("⑥ 确认（抽取 → 进待批改）")
    r = s.post(f"{base}/api/batches/{bid}/confirm", json={}, timeout=120)
    check(r.status_code == 200, f"确认 → {r.status_code}")
    c = r.json() if r.status_code == 200 else {}
    check(c.get("extracted") == 2, f"抽取 2 份（实际 {c.get('extracted')}）")
    teams = s.get(f"{base}/api/batches/{bid}/teams", timeout=30).json()
    check(len(teams) == 2, f"建了 2 条队记录（实际 {len(teams)}）")

    print()
    print("=" * 56)
    if BAD == 0:
        print(f"全部通过（{OK} 项）。服务可用，可以去浏览器登录了：{base}/app/")
        print(f"\n清理这个测试批次：")
        print(f"  cd /opt/paper_grading/service && "
              f"python -m app.cli delete {bid} --yes")
    else:
        print(f"通过 {OK} 项，失败 {BAD} 项 —— 见上面的 [FAIL]")
    return 0 if BAD == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
