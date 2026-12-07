# -*- coding: utf-8 -*-
"""造一个「模拟主办方交付」的测试包，用来在本地把整条链路跑一遍。

按第三批的真实目录形态打包，并故意掺入几类脏东西，好让上传入口的过滤与对账都有东西可看：
  · 同队的仿真报告 / 答辩 PPT（应被识别层排除）
  · Word 锁文件 ~$xxx.docx 与 __MACOSX（应被当成垃圾过滤）
  · 混进一支名单里没有的队（应在对账里报「多余」）
  · 名单里放一支包里没有的队（应在对账里报「缺失」）

用法：
    python tools/make_demo_zip.py                        # 默认 C001、C022、D019
    python tools/make_demo_zip.py --codes C001,C022 --out D:\\demo
"""
import argparse
import csv
import json
import sys
import zipfile
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE))
import app  # noqa: E402,F401  （导入 app 会把 config/ 加入 sys.path）
import paths  # noqa: E402

DEFAULT_CODES = ["C001", "C022", "D019"]
# 额外的「名单里没有」的队，用来演示对账报多余
EXTRA_CODE = "E004"
MISSING_CODE = ("C099", "漏交大学")     # 只在名单里出现


def load_baseline() -> dict:
    rows = {}
    for line in paths.BASELINE_MANIFEST.read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            rows[r["team"][:4]] = r
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--codes", default=",".join(DEFAULT_CODES),
                    help="要打进包的队号，逗号分隔")
    ap.add_argument("--out", default="", help="输出目录，默认 项目根/build/demo")
    ap.add_argument("--no-extra", action="store_true", help="不掺入名单外的队")
    a = ap.parse_args()

    codes = [c.strip().upper() for c in a.codes.split(",") if c.strip()]
    base = load_baseline()
    out = Path(a.out) if a.out else paths.PROJECT_ROOT / "build" / "demo"
    out.mkdir(parents=True, exist_ok=True)

    plan = []
    roster = []
    for code in codes:
        r = base.get(code)
        if not r:
            print(f"  ! 基线名单里没有 {code}，跳过")
            continue
        src = paths.resolve(r["report_path"])
        if not src.exists():
            print(f"  ! 源文件不存在：{src}")
            continue
        school = r["team"][4:] or r["school"]
        group = "线上答辩3组"
        # 真实形态：组/队号+学校/报告
        plan.append((f"{group}/{code}{school}/{src.name}", src))
        # 同队的夹杂项
        plan.append((f"{group}/{code}{school}/附件3 仿真分析报告.pdf", None, 3072))
        plan.append((f"{group}/{code}{school}/答辩PPT.pptx", None, 3 * 1048576))
        plan.append((f"{group}/{code}{school}/~$临时锁文件.docx", None, 512))
        roster.append((code, school, group))

    if not a.no_extra:
        r = base.get(EXTRA_CODE)
        if r and paths.resolve(r["report_path"]).exists():
            src = paths.resolve(r["report_path"])
            plan.append((f"线上答辩4组/{EXTRA_CODE}{r['team'][4:]}/技术报告.pdf", src))
            print(f"  + 掺入名单外的 {EXTRA_CODE}（用于演示对账报「多余」）")

    plan.append(("__MACOSX/线上答辩3组/._技术报告.pdf", None, 512))
    roster.append((MISSING_CODE[0], MISSING_CODE[1], "线上答辩3组"))

    zp = out / "演示安装包.zip"
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
        for item in plan:
            name, src = item[0], item[1]
            size = item[2] if len(item) > 2 else None
            if src is not None:
                z.write(src, name)
            else:
                z.writestr(name, b"x" * (size or 2048))

    rp = out / "演示名单.csv"
    with rp.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["队号", "学校", "组别"])
        w.writerows(roster)

    print()
    print(f"安装包：{zp}  （{zp.stat().st_size / 1048576:.1f} MB，{len(plan)} 个条目）")
    print(f"名单  ：{rp}  （{len(roster)} 队）")
    if not a.no_extra:
        print(f"预期：识别 {len(codes) + 1} 队；对账报「缺失 {MISSING_CODE[0]}」「多余 {EXTRA_CODE}」")
    else:
        print(f"预期：识别 {len(codes)} 队；对账报「缺失 {MISSING_CODE[0]}」")
    return 0


if __name__ == "__main__":
    sys.exit(main())
