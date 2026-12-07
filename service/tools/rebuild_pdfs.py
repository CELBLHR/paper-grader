# -*- coding: utf-8 -*-
"""从已归档的 report.md 重建报告 PDF（不调用模型、零成本）。

用途：PDF 丢失时修复；也用于把 agent 归档里的报告批量导出成 PDF。
渲染时会**补人类可读的表头**（队号/参赛单位/作品名称/总分/日期）并去掉机器用的 META 行。

用法：
    python tools/rebuild_pdfs.py                # 只重建缺失的
    python tools/rebuild_pdfs.py --force        # 全部重渲染（改了表头样式后用这个）
    python tools/rebuild_pdfs.py b20261207-02 --force   # 指定批次
"""
import sys
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE))
from app import db, pipeline, repo, reports  # noqa: E402


def main(argv):
    force = "--force" in argv
    args = [a for a in argv if not a.startswith("--")]
    only_batch = args[0] if args else None

    total = rebuilt = skipped = failed = 0
    db_file = pipeline.paths.SERVICE_DATA / "grader.db"
    if not db_file.exists():
        print(f"没有数据库：{db_file}")
        return 1
    conn = db.connect(db_file)
    try:
        for b in repo.list_batches(conn, limit=200):
            if only_batch and b["id"] != only_batch:
                continue
            for t in repo.list_teams(conn, b["id"]):
                total += 1
                code = t["code"]
                pdf = reports.pdf_path(b["id"], code)
                if pdf.exists() and not force:
                    skipped += 1
                    continue
                md = reports.md_path_of(t)
                if not md or not Path(md).exists():
                    print(f"  [跳过] {b['id']}/{code}：没有 report.md，无法重建")
                    failed += 1
                    continue
                try:
                    human = reports.md_for_human(
                        Path(md).read_text(encoding="utf-8"),
                        code=code, school=t["school"] or "", total=t["total"],
                        date=(t["updated_at"] or "")[:10])
                    pipeline.render_pdf(Path(md), pdf, text=human)
                    print(f"  [重建] {b['id']}/{code}  {pdf.stat().st_size} 字节")
                    rebuilt += 1
                except Exception as e:  # noqa: BLE001
                    print(f"  [失败] {b['id']}/{code}：{type(e).__name__}: {e}")
                    failed += 1
    finally:
        conn.close()
    print(f"\n共 {total} 队：已有 {skipped}，重建 {rebuilt}，无法重建 {failed}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
