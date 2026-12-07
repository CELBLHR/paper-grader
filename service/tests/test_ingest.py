# -*- coding: utf-8 -*-
"""入口链路自测：摄取 → 识别 → 对账 → 选择性抽取。

造一个「模拟主办方交付」的 zip：3 支真实队伍 + 垃圾文件 + 无关大件 + 一份多出来的报告，
再配一份故意漏一队的名单，验证：
  1. 清单化不落地、垃圾与无关件被过滤；
  2. 每队都能选对主报告，且给出理由；
  3. 对账能同时报出「缺失」和「多余」；
  4. 只抽取选中的文件，磁盘上不出现全量解压。

用法：python tests/test_ingest.py
"""
import csv
import json
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE))
from app import identify, ingest  # noqa: E402  （导入 app 时已把 config/ 加进 sys.path）
import paths  # noqa: E402

OK = BAD = 0


def check(cond, msg):
    global OK, BAD
    if cond:
        OK += 1
        print(f"  [OK]   {msg}")
    else:
        BAD += 1
        print(f"  [FAIL] {msg}")


def real_paper(code: str) -> Path:
    for line in paths.BASELINE_MANIFEST.read_text(encoding="utf-8").splitlines():
        if line.strip() and json.loads(line)["team"][:4] == code:
            p = Path(json.loads(line)["report_path"])
            return paths.resolve(p)
    raise KeyError(code)


MANIFEST_HINT = ("跳过：缺少私有名单 data/inputs/第三批/baseline/batch_manifest.jsonl\n"
                 "      公开仓库刻意不含真实参赛队信息；要跑这个测试请把名单放回该路径。")


def build_zip(dst: Path) -> list:
    """按第三批的真实目录形态打一个包。第三列是占位大小（None 表示用真实文件）。"""
    plan = [
        ("线上答辩3组/C001示例甲大学/技术报告.pdf", real_paper("C001"), None),
        ("线上答辩3组/C022示例乙大学/示例乙大学/附件1 技术报告模板.docx", real_paper("C022"), None),
        ("线下答辩2组/D019示例丙大学/附件1 技术报告 (1).docx", real_paper("D019"), None),
        # 夹杂项：同队的仿真报告、答辩 PPT、垃圾
        ("线上答辩3组/C001示例甲大学/附件3 仿真分析报告.pdf", None, 3072),
        ("线上答辩3组/C001示例甲大学/答辩PPT.pptx", None, 5 * 1048576),   # 无关大件
        ("线上答辩3组/C022示例乙大学/~$临时锁文件.docx", None, 512),
        ("__MACOSX/线上答辩3组/._技术报告.pdf", None, 512),
        # 名单里没有的一队（验证「多余」）
        ("线上答辩4组/E099多余大学/技术报告.pdf", real_paper("E004"), None),
    ]
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        for name, src, size in plan:
            if src is not None and Path(src).exists():
                z.write(src, name)
            else:
                z.writestr(name, b"x" * (size or 2048))
    return [p[0] for p in plan]


def main():
    if not paths.BASELINE_MANIFEST.exists():
        print(MANIFEST_HINT)
        return 0
    tmp = Path(tempfile.mkdtemp(prefix="ingest_test_"))
    try:
        zp = tmp / "第三批模拟.zip"
        print("① 造包")
        made = build_zip(zp)
        print(f"     写入 {len(made)} 个条目，{zp.stat().st_size/1048576:.1f} MB")

        print("② 清单化（不解压）")
        scan = ingest.scan_zip(zp)
        print("     " + ingest.triage_line(scan))
        check(scan["report_entries"] == 5, f"过滤后剩 5 份可批改报告（实际 {scan['report_entries']}）")
        check(scan["anomalies"]["junk"] >= 2, f"垃圾文件被过滤（{scan['anomalies']['junk']} 个）")
        check(scan["anomalies"]["unsupported"] >= 1, f"无关大件被跳过（{scan['anomalies']['unsupported']} 个）")
        check(scan["size_mb"] > 0, "体检给出包体积")

        print("③ 名单与识别")
        roster_path = tmp / "名单.csv"
        with roster_path.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["队号", "学校", "组别"])
            w.writerow(["C001", "示例甲大学", "线上答辩3组"])
            w.writerow(["C022", "示例乙大学", "线上答辩3组"])
            w.writerow(["D019", "示例丙大学", "线下答辩2组"])
            w.writerow(["C099", "漏交大学", "线上答辩3组"])      # 故意漏一队
        roster = identify.load_roster(roster_path)
        check(len(roster) == 4, f"名单读到 4 条（实际 {len(roster)}）")

        res = identify.identify(scan, roster)
        print("     " + identify.summary_text(res, scan).replace("\n", "\n     "))
        check(res["stats"]["teams_identified"] == 4, f"识别到 4 队（实际 {res['stats']['teams_identified']}）")
        by_code = {t["code"]: t for t in res["teams"]}
        check(by_code["C001"]["chosen_name"] == "技术报告.pdf", "C001 选对主报告（不是仿真报告/PPT）")
        check(by_code["C022"]["ext"] == ".docx", "C022 选到 docx")
        check(by_code["E099"]["chosen"].endswith(".pdf"), "名单外的队也能被识别出来")
        rc = res["reconcile"]
        check(rc["provided"] and not rc["ok"], "对账判为不通过")
        check(rc["missing"] == ["C099"], f"缺失项只有 C099（实际 {rc['missing']}）")
        check(rc["extra"] == ["E099"], f"多余项只有 E099（实际 {rc['extra']}）")

        print("④ 选择性抽取（只抽选中的）")
        wanted = [{"path": t["chosen"], "name": t["chosen_name"]} for t in res["teams"]]
        dest = tmp / "work"
        done = ingest.extract_selected(zp, wanted, dest)
        files = [p for p in dest.rglob("*") if p.is_file()]
        check(len(done) == 4 and all(d["ok"] for d in done), f"4 个条目全部抽取成功")
        check(len(files) == 4, f"磁盘上只有 4 个文件，未全量解压（实际 {len(files)}）")
        total_mb = sum(p.stat().st_size for p in files) / 1048576
        check(total_mb < scan["total_uncompressed_mb"],
              f"抽取 {total_mb:.1f} MB < 解压后总量 {scan['total_uncompressed_mb']} MB（确实没全量解压）")

        print("⑤ 中文文件名乱码修正（单元）")
        garbled = "技术报告.pdf".encode("gbk").decode("cp437")

        class FakeInfo:
            filename = garbled
            flag_bits = 0
        check(ingest._fix_name(FakeInfo()) == "技术报告.pdf", "GBK 文件名被正确反解")

        print("⑥ 防 zip slip（单元）")
        for evil in ["../../etc/passwd", "C:/Windows/system32/x.txt", "/abs/path.pdf", "a/../../b.pdf"]:
            rel = ingest._safe_relpath(evil)
            check(".." not in rel.parts and not str(rel).startswith(("/", "\\")),
                  f"{evil!r} → {rel}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n通过 {OK} 项，失败 {BAD} 项")
    return 0 if BAD == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
