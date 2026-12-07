# -*- coding: utf-8 -*-
"""从磁盘产物重建数据库台账（不调用模型、不花钱）。

什么时候用：数据库丢了/被误清，但 `data/products` 还在。
agent 归档（`grader-out/agent/runs/<队号>/<run_id>/`）里有 `report.md` 与 `summary.json`，
`service-data/batches/<批次>/` 里有 `scan.json` / `identify.json` / 抽好的论文——足够还原。

依据：`summary.json` 里的 `paper` 字段记录了论文落盘路径，
形如 `.../service-data/batches/<批次号>/papers/...`，据此把每次运行归回它的批次。

用法：
    python tools/rebuild_db.py --dry-run     # 先看会重建什么
    python tools/rebuild_db.py
"""
import argparse
import json
import sys
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE))
from app import db, ingest, pipeline, repo, reports  # noqa: E402

KIND_TO_STATUS = {
    pipeline.K_OK: "done",
    pipeline.K_MATERIAL: "invalid",
}


def find_runs():
    """扫描所有 agent 运行，按 (批次号, 队号) 取最新一次。"""
    root = pipeline.paths.GRADER_OUT / "agent" / "runs"
    best = {}
    if not root.exists():
        return best
    for sp in root.glob("*/*/summary.json"):
        try:
            s = json.loads(sp.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        paper = str(s.get("paper") or "")
        parts = Path(paper).parts
        if "batches" not in parts:
            continue                        # 不是服务端批次（例如 grader 侧自己的批量跑）
        i = parts.index("batches")
        if i == 0:
            continue
        bid = parts[i + 1]
        code = sp.parent.parent.name        # runs/<队号>/<run_id>/summary.json
        started = str(s.get("started_at") or "")
        cur = best.get((bid, code))
        if cur is None or started > cur["summary"].get("started_at", ""):
            best[(bid, code)] = {"summary": s, "run_dir": sp.parent, "code": code}
    return best


def batch_meta(bid: str):
    d = pipeline.paths.SERVICE_DATA / "batches" / bid
    scan_p = d / "scan.json"
    scan = json.loads(scan_p.read_text(encoding="utf-8")) if scan_p.exists() else {}
    name = Path(scan.get("zip") or bid).stem
    return d, scan, name


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", default="", help="只重建某个批次号")
    ap.add_argument("--all", action="store_true",
                    help="连「只有识别结果、没有成绩」的批次也重建（默认只重建有成绩的）")
    a = ap.parse_args(argv)

    runs = find_runs()
    by_batch = {}
    for (bid, code), r in runs.items():
        if a.only and bid != a.only:
            continue
        by_batch.setdefault(bid, {})[code] = r

    # 也把只有识别结果、还没批改的批次纳进来
    bdir = pipeline.paths.SERVICE_DATA / "batches"
    pending_batches = {}
    if a.all and bdir.exists():
        for d in bdir.iterdir():
            if not d.is_dir() or d.name in by_batch:
                continue
            if a.only and d.name != a.only:
                continue
            if (d / "identify.json").exists():
                pending_batches[d.name] = {}

    print(f"发现 {len(by_batch)} 个有成绩的批次、{len(pending_batches)} 个仅识别的批次")
    if a.dry_run:
        for bid, teams in sorted(by_batch.items()):
            print(f"  {bid}: {len(teams)} 队有成绩 -> {sorted(teams)}")
        for bid in sorted(pending_batches):
            print(f"  {bid}: 无成绩（只重建识别状态）")
        return 0

    conn = db.connect(pipeline.paths.SERVICE_DATA / "grader.db")
    made_batches = made_teams = made_pdf = 0
    try:
        all_bids = sorted(set(by_batch) | set(pending_batches))
        for bid in all_bids:
            if repo.get_batch(conn, bid):
                print(f"  [跳过] {bid}：库里已存在")
                continue
            d, scan, name = batch_meta(bid)
            ident_p = d / "identify.json"
            ident = json.loads(ident_p.read_text(encoding="utf-8")) if ident_p.exists() else {}
            src_path = scan.get("zip_path")
            repo.create_batch(conn, name=name, rubric_id="intl-2026-r1",
                              policy_id="default-v2", fact_version="facts-v4",
                              batch_id=bid,
                              notes=f"重建自磁盘（原包 {scan.get('zip', '?')}）")
            repo._event(conn, bid, None, "batch.rebuild", to="created",
                        payload={"from": str(d)})
            made_batches += 1

            teams = by_batch.get(bid, {})
            # 识别结果里的队伍清单（含被标 missing 的）
            ident_teams = {t["code"]: t for t in (ident.get("teams") or [])}
            missing_codes = set((ident.get("reconcile") or {}).get("missing") or [])
            # identify.json 可能已被清理；此时用 agent 运行记录里的队号兜底
            all_codes = sorted(set(ident_teams) | set(teams))

            for code in all_codes:
                it = ident_teams.get(code, {})
                school = (it.get("dir") or "")[4:] or (it.get("dir") or "")
                local = (d / "papers" / ingest._safe_relpath(it.get("chosen") or "")
                         if it.get("chosen") else None)
                src = str(local) if (local and local.exists()) else None
                run = teams.get(code)
                if run and not src:
                    # 抽取目录没了，但 summary 里记了当时论文的落盘路径
                    p = Path(str(run["summary"].get("paper") or ""))
                    if p.exists():
                        src = str(p)
                repo.add_teams(conn, bid, [{
                    "code": code, "school": school, "source_path": src,
                    "source_type": (it.get("ext") or Path(src or "").suffix).lstrip(".").lower(),
                    "selected_file": it.get("chosen_name") or (Path(src).name if src else None)}])
                made_teams += 1
                if not run:
                    continue
                s = run["summary"]
                kind = pipeline.classify(s)
                status = KIND_TO_STATUS.get(kind, "failed")
                md = run["run_dir"] / "report.md"
                res = dict(s)
                res["report_path"] = str(md) if md.exists() else None
                res["run_dir"] = str(run["run_dir"])
                conn.execute(
                    "UPDATE teams SET status=?, total=?, verify=?, font_status=?,"
                    " tokens=?, steps=?, usd=?, secs=?, error=?, result_json=?,"
                    " updated_at=? WHERE batch_id=? AND code=?",
                    (status, s.get("total") if status == "done" else None,
                     "pass" if status == "done" else None, s.get("font_status"),
                     s.get("tokens") or 0, s.get("steps"),
                     (s.get("billing") or {}).get("usd_peak"),
                     round(float(s.get("elapsed_s") or 0), 1),
                     None if status == "done" else pipeline.no_score_reason(s),
                     json.dumps(res, ensure_ascii=False, default=str),
                     repo.now(), bid, code))
                if md.exists():
                    pdf = reports.pdf_path(bid, code)
                    if not pdf.exists():
                        human = reports.md_for_human(
                            md.read_text(encoding="utf-8"), code=code, school=school,
                            total=s.get("total"),
                            date=str(s.get("started_at") or "")[:10])
                        pipeline.render_pdf(md, pdf, text=human)
                        made_pdf += 1

            for code in missing_codes:
                if code in ident_teams:
                    continue
                repo.add_teams(conn, bid, [{"code": code, "school": "",
                                            "source_path": None, "source_type": None,
                                            "selected_file": None}])
                repo.mark(conn, bid, code, "missing", "rebuild",
                          payload={"reason": "名单内有、安装包内未找到"})
                made_teams += 1

            repo.set_batch_status(conn, bid, "finished" if teams else "gated", actor="rebuild")
            n_real = conn.execute("SELECT COUNT(*) c FROM teams WHERE batch_id=?",
                                  (bid,)).fetchone()["c"]
            src_note = "识别表" if ident_teams else "agent 运行记录"
            print(f"  [重建] {bid} {name}：{n_real} 队（有成绩 {len(teams)}，队号来自{src_note}）")
    finally:
        conn.close()
    print(f"\n重建批次 {made_batches}，队伍 {made_teams}，PDF {made_pdf}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
