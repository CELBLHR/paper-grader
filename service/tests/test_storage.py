# -*- coding: utf-8 -*-
"""存储准入与清理机制自测（不联网、不动真实数据）。

覆盖：
  ① 声明大小超限 → 413
  ② 磁盘余量不足 → 507
  ③ 留存演算：只有超期的才进清单
  ④ 默认不删除；确认后才删
  ⑤ 安全护栏：已知根目录之外的路径绝不删
  ⑥ 孤儿目录识别
"""
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE))
from app import settings, storage  # noqa: E402
import paths  # noqa: E402  （导入 app 时已把 config/ 加入 sys.path）

OK = BAD = 0


def check(cond, msg):
    global OK, BAD
    if cond:
        OK += 1
        print(f"  [OK]   {msg}")
    else:
        BAD += 1
        print(f"  [FAIL] {msg}")


def age(p: Path, hours: float):
    t = time.time() - hours * 3600
    os.utime(p, (t, t))


def main():
    tmp = Path(tempfile.mkdtemp(prefix="storage_test_"))
    real_data, real_out = paths.SERVICE_DATA, paths.GRADER_OUT
    real_zip_h, real_imgs = settings.KEEP_ZIP_HOURS, settings.KEEP_IMAGES_DAYS
    real_papers = settings.KEEP_PAPERS_BATCHES
    try:
        paths.SERVICE_DATA = tmp / "service-data"
        paths.GRADER_OUT = tmp / "grader-out"
        (paths.SERVICE_DATA / "uploads").mkdir(parents=True)
        (paths.SERVICE_DATA / "batches").mkdir(parents=True)
        (paths.GRADER_OUT / "agent" / "runs").mkdir(parents=True)

        print("① 声明大小上限")
        try:
            storage.check_declared_size(int(5 * 1024 ** 3))
            check(False, "5 GB 应当被拒绝")
        except storage.StorageError as e:
            check(e.code == 413, f"5 GB → 413（{e.code}）")
            check("分批" in str(e) or "上限" in str(e), f"话术可操作：{str(e)[:40]}")
        try:
            storage.check_declared_size(int(0.5 * 1024 ** 3))
            check(True, "0.5 GB 放行")
        except storage.StorageError:
            check(False, "0.5 GB 不该被拒")

        print("② 磁盘余量（把阈值调到不可能满足）")
        old_min = settings.MIN_FREE_BYTES
        try:
            settings.MIN_FREE_BYTES = 10 ** 18
            try:
                storage.ensure_capacity(1024)
                check(False, "应当报空间不足")
            except storage.StorageError as e:
                check(e.code == 507, f"507（{e.code}）")
                check("清理" in str(e), f"提示怎么处理：{str(e)[:44]}")
        finally:
            settings.MIN_FREE_BYTES = old_min

        print("③ 留存演算")
        settings.KEEP_ZIP_HOURS, settings.KEEP_IMAGES_DAYS = 24, 7
        settings.KEEP_PAPERS_BATCHES = 1
        # 新的包（不该删）与旧的包（该删）
        new_zip = paths.SERVICE_DATA / "uploads" / "new"
        old_zip = paths.SERVICE_DATA / "uploads" / "old"
        for d in (new_zip, old_zip):
            d.mkdir()
            (d / "pkg.zip").write_bytes(b"x" * 1024)
        age(old_zip, 48)
        # 两个批次的 papers，新的保留、旧的删
        for name, h in (("b-new", 1), ("b-old", 100)):
            p = paths.SERVICE_DATA / "batches" / name / "papers"
            p.mkdir(parents=True)
            (p / "r.pdf").write_bytes(b"y" * 512)
            age(paths.SERVICE_DATA / "batches" / name, h)
        # agent 图片：旧的新各一个
        for name, h in (("fresh", 1), ("stale", 24 * 30)):
            d = paths.GRADER_OUT / "agent" / "runs" / "C001" / name
            (d / "images").mkdir(parents=True)
            (d / "images" / "p1.jpg").write_bytes(b"z" * 2048)
            (d / "trace.jsonl").write_text("{}", encoding="utf-8")
            age(d, h)
            age(d / "images", h)      # 判龄看的是 images 目录本身

        pl = storage.plan()
        kinds = {(i["kind"], Path(i["path"]).name) for i in pl["items"]}
        check(("zip", "old") in kinds, "超期原始包进清单")
        check(("zip", "new") not in kinds, "未超期原始包不进清单")
        check(("papers", "papers") in kinds, "旧批次的抽取报告进清单")
        check(("images", "images") in kinds, "超期图片进清单")
        check(pl["count"] >= 3, f"共 {pl['count']} 项待清理")

        print("④ 默认不删，确认后才删")
        r = storage.apply(pl, confirm=False)
        check(r.get("applied") is False, "未确认时不执行")
        check(old_zip.exists(), "未确认时文件还在")
        r = storage.apply(pl, confirm=True)
        check(r.get("applied") is True and r["removed"] >= 3,
              f"确认后删除 {r.get('removed')} 项，释放 {r.get('freed_gb')} GB")
        check(not old_zip.exists(), "超期原始包已删")
        check(new_zip.exists(), "未超期原始包保留")
        trace = paths.GRADER_OUT / "agent" / "runs" / "C001" / "stale" / "trace.jsonl"
        check(trace.exists(), "图片删了但 trace 保留（证据不丢）")
        check(storage.CLEANUP_LOG.exists(), f"审计日志已写：{storage.CLEANUP_LOG.name}")

        print("⑤ 安全护栏：根目录外不删")
        outside = tmp / "outside.txt"
        outside.write_text("important", encoding="utf-8")
        evil = {"at": "", "count": 1, "free_gb": 0,
                "items": [{"kind": "evil", "path": str(outside), "bytes": 9,
                           "files": 1, "why": "测试越界"}]}
        storage.apply(evil, confirm=True)
        check(outside.exists(), "工程目录外的文件没有被删")

        print("⑥ 孤儿目录")
        orphan = paths.SERVICE_DATA / "batches" / "b-not-in-db" / "papers"
        orphan.mkdir(parents=True)
        (orphan / "x.pdf").write_bytes(b"o" * 256)
        found = storage.orphans(["b-new", "b-old"])
        names = {Path(i["path"]).name for i in found}
        check("b-not-in-db" in names, f"识别出孤儿目录（{sorted(names)}）")
        check(all("b-new" != n for n in names), "库里有记录的批次不算孤儿")

        print("⑦ 用量统计")
        u = storage.usage()
        check("disk" in u and u["disk"]["total_gb"] > 0, "给出磁盘信息")
        check(u["total"]["gb"] >= 0, f"合计 {u['total']['gb']} GB")
    finally:
        paths.SERVICE_DATA, paths.GRADER_OUT = real_data, real_out
        settings.KEEP_ZIP_HOURS, settings.KEEP_IMAGES_DAYS = real_zip_h, real_imgs
        settings.KEEP_PAPERS_BATCHES = real_papers
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"\n通过 {OK} 项，失败 {BAD} 项")
    return 0 if BAD == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
