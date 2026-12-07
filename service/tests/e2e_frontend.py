# -*- coding: utf-8 -*-
"""按前端 api/index.ts 的调用顺序，走一遍真实全流程（会真的调模型，约 $0.3）。

用来验证「前端接真后端」这条路径真的通，并留下一个可演示的批次。
"""
import json
import sys
import time
from pathlib import Path

import requests

BASE = "http://127.0.0.1:8765"
DEMO = Path(r"F:\2026_08_10\paper_grading\build\demo")


def main():
    s = requests.Session()
    print("① 登录")
    r = s.post(f"{BASE}/api/login", json={"password": "demo2026"}, timeout=10)
    print("   ", r.status_code, r.json())

    print("② 上传 + 识别（POST /api/batches，multipart）")
    zp, rp = DEMO / "演示安装包.zip", DEMO / "演示名单.csv"
    with zp.open("rb") as zf, rp.open("rb") as rf:
        r = s.post(f"{BASE}/api/batches",
                   files={"zip_file": (zp.name, zf, "application/zip"),
                          "roster_file": (rp.name, rf, "text/csv")},
                   data={"name": "前端联调验收", "event": "逆向工程与创新设计",
                         "track": "国际赛道"},
                   timeout=300)
    j = r.json()
    bid = j["batch_id"]
    print(f"    {r.status_code} 批次 {bid}")
    print(f"    triage: {j['triage'][:70]}")
    rc = j["identify"]["reconcile"]
    print(f"    对账：缺失 {rc['missing']} 多余 {rc['extra']} ok={rc['ok']}")

    print("③ 识别结果（GET /api/batches/{id}/identify）")
    r = s.get(f"{BASE}/api/batches/{bid}/identify", timeout=30)
    j = r.json()
    print(f"    {r.status_code} 识别 {j['identify']['stats']['teams_identified']} 队, "
          f"高置信 {j['identify']['stats']['high']}")

    print("④ 确认（POST /api/batches/{id}/confirm）")
    r = s.post(f"{BASE}/api/batches/{bid}/confirm", json={}, timeout=300)
    print("   ", r.status_code, r.json())

    print("⑤ 开始批改（POST /api/batches/{id}/run）")
    t0 = time.time()
    r = s.post(f"{BASE}/api/batches/{bid}/run", json={"concurrency": 4}, timeout=30)
    print(f"    {r.status_code} {r.json()}｜请求耗时 {time.time() - t0:.2f}s")

    print("⑥ 轮询进度（GET /api/batches/{id}/progress）")
    last = None
    for _ in range(180):
        p = s.get(f"{BASE}/api/batches/{bid}/progress", timeout=30).json()
        line = f"running={p['running']} 已出分 {p['scored']}/{p['stats']['total']}"
        if line != last:
            print(f"    {line}")
            last = line
        if not p["running"]:
            break
        time.sleep(5)

    print("⑦ 队伍与报告")
    teams = s.get(f"{BASE}/api/batches/{bid}/teams", timeout=30).json()
    for t in teams:
        print(f"    {t['code']:6} {t['status']:<10} 分={t['total']} 步={t['steps']} "
              f"tok={t['tokens']} ${t['usd'] or 0:.3f}")
    code = next((t["code"] for t in teams if t["total"]), None)
    if code:
        rep = s.get(f"{BASE}/api/teams/{bid}/{code}", timeout=30).json()
        md = rep["report_markdown"] or ""
        print(f"    报告 {code}: markdown {len(md)} 字符, has_pdf={rep['has_pdf']}, "
              f"含表格={'|' in md}")
        p = s.get(f"{BASE}/teams/{bid}/{code}/report.pdf?dl=1", timeout=60)
        print(f"    PDF 下载: {p.status_code} {len(p.content)} 字节 有效={p.content[:5] == b'%PDF-'}")
    z = s.get(f"{BASE}/batches/{bid}/export.zip", timeout=60)
    x = s.get(f"{BASE}/batches/{bid}/export.xlsx", timeout=60)
    print(f"    export.zip: {z.status_code} {len(z.content)} 字节｜export.xlsx: {x.status_code} {len(x.content)} 字节")

    print(f"\n批次 {bid} 已就绪，前端可直接打开")
    return 0


if __name__ == "__main__":
    sys.exit(main())
