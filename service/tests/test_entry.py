# -*- coding: utf-8 -*-
"""入口编排自测：zip + 名单 → 批次（识别）→ 确认 → 进入 gated。

用临时数据库，不影响主库。
用法：python tests/test_entry.py
"""
import csv
import shutil
import sys
import tempfile
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import db, entry, repo, state  # noqa: E402
import paths  # noqa: E402  （导入 app 时已把 config/ 加入 sys.path）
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
    if not paths.BASELINE_MANIFEST.exists():
        print("跳过：缺少私有名单（公开仓库不含真实参赛队信息）")
        return 0
    tmp = Path(tempfile.mkdtemp(prefix="entry_test_"))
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

        conn = db.connect(tmp / "t.db")

        print("① 第一段：识别（此时不落盘、不建队）")
        r = entry.stage(conn, name="入口自测", zip_path=zp, roster_path=roster)
        bid = r["batch_id"]
        print("     " + r["triage"])
        print("     " + r["summary"].replace("\n", "\n     "))
        b = repo.get_batch(conn, bid)
        check(b["status"] == "identified", f"批次状态 identified（实际 {b['status']}）")
        check(len(repo.list_teams(conn, bid)) == 0, "识别阶段不建 teams（还没确认）")
        papers = entry.batch_dir(bid) / "papers"
        check(not papers.exists() or not any(papers.iterdir()), "识别阶段没有抽取任何文件")
        check((entry.batch_dir(bid) / "scan.json").exists(), "清单已留档 scan.json")
        check((entry.batch_dir(bid) / "identify.json").exists(), "识别结果已留档 identify.json")

        print("② 第二段：确认（抽取 + 建队 + 进 gated）")
        c = entry.confirm(conn, bid, actor="验收")
        print(f"     抽取 {c['extracted']} 份｜失败 {c['failed']}｜缺失 {c['missing']}｜"
              f"进入 gated {c['gated']} 队")
        check(c["extracted"] == 4, f"抽取 4 份（实际 {c['extracted']}）")
        check(c["missing"] == ["C099"], f"漏交队记为 missing（实际 {c['missing']}）")
        files = [p for p in papers.rglob("*") if p.is_file()]
        check(len(files) == 4, f"磁盘上只有 4 份报告（实际 {len(files)}）")

        teams = {t["code"]: t for t in repo.list_teams(conn, bid)}
        check(set(teams) == {"C001", "C022", "D019", "E099", "C099"},
              f"建了 5 条队记录（实际 {sorted(teams)}）")
        check(teams["C099"]["status"] == "missing", "C099 是 missing")
        check(teams["C001"]["status"] == "gated", "C001 进入 gated")
        check(teams["C001"]["source_path"] and Path(teams["C001"]["source_path"]).exists(),
              "C001 的 source_path 指向已落盘文件")
        check(teams["C001"]["school"] == "示例甲大学", f"学校名去掉了队号前缀（{teams['C001']['school']}）")
        check(repo.get_batch(conn, bid)["status"] == "confirmed", "批次进入 confirmed")

        print("③ 确认可选（人工改选）")
        r2 = entry.stage(conn, name="改选自测", zip_path=zp, roster_path=roster)
        bid2 = r2["batch_id"]
        # 故意把 C001 改选成仿真报告
        bad_pick = "线上答辩3组/C001示例甲大学/附件3 仿真分析报告.pdf"
        c2 = entry.confirm(conn, bid2, overrides={"C001": bad_pick}, actor="验收")
        t2 = {t["code"]: t for t in repo.list_teams(conn, bid2)}
        check(t2["C001"]["selected_file"] == "附件3 仿真分析报告.pdf",
              "人工改选生效（允许操作员覆盖识别结果）")
        check(c2["extracted"] == 4, "改选后仍抽取 4 份")

        print("④ 状态机联通：gated 可以被 worker 认领前的状态")
        check(state.can_transition("gated", "converted"), "gated → converted 合法（归一化入口）")
        check(t2["C001"]["status"] == "gated", "改选后仍在 gated，等归一化")

    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n通过 {OK} 项，失败 {BAD} 项")
    return 0 if BAD == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
