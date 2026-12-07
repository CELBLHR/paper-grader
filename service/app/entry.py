# -*- coding: utf-8 -*-
"""入口编排：把「一个 zip + 一份名单」变成「一个待批改的批次」。

两段式，中间必须停一次给人看：

    stage(批次名, zip, 名单)
        → 清单化 + 识别 + 对账
        → 落盘 scan.json / identify.json，**批次停在 uploaded**
        → 返回报告（体检 + 识别表 + 对账表）

    confirm(批次, 人工改选)
        → 只抽取选中的文件
        → 建 teams（missing 的标为 missing）
        → 批次进入 gated，可以开始批改

为什么分两段：识别可能错（低置信度、缺报告、多出来的队），
**必须有人在落盘之前看一眼**；而且不确认就不占磁盘、不烧模型钱。
"""

import json
import shutil
from pathlib import Path

import paths

from . import db, identify, ingest, repo


def batch_dir(batch_id: str) -> Path:
    p = paths.SERVICE_DATA / "batches" / batch_id
    p.mkdir(parents=True, exist_ok=True)
    return p


def fresh_batch_dir(batch_id: str) -> Path:
    """新批次必须从空目录开始。

    batch_id 只在**单个数据库内**唯一（b20261127-01 这种）。如果数据库被重建，
    同一个 id 会再次出现——此时磁盘上可能还留着上一轮的抽取文件，
    不清掉就会把旧文件当成本批次的报告（实测踩到过）。
    """
    p = paths.SERVICE_DATA / "batches" / batch_id
    if p.exists():
        shutil.rmtree(p)
    p.mkdir(parents=True, exist_ok=True)
    return p


def _dump(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


# ── 第一段：识别 ────────────────────────────────────────────────────────
def stage(conn, *, name: str, zip_path, roster_path=None,
          rubric_id: str = "intl-2026-r1", policy_id: str = "default-v2",
          fact_version: str = "facts-v4", event=None, track=None) -> dict:
    zp = Path(zip_path)
    if not zp.exists():
        raise FileNotFoundError(f"安装包不存在：{zp}")

    scan = ingest.scan_zip(zp)

    roster = None
    if roster_path:
        roster = identify.load_roster(roster_path)
    res = identify.identify(scan, roster)

    bid = repo.create_batch(conn, name=name, rubric_id=rubric_id, policy_id=policy_id,
                            fact_version=fact_version, event=event, track=track,
                            notes=f"来自 {zp.name}")
    d = fresh_batch_dir(bid)          # 新批次从空目录开始（见 fresh_batch_dir 的说明）
    _dump(d / "scan.json", {**scan, "entries": scan["entries"], "zip_path": str(zp)})
    _dump(d / "identify.json", res)
    if roster:
        _dump(d / "roster.json", roster)
    repo.set_batch_status(conn, bid, "uploaded", actor="ingest")
    repo.set_batch_status(conn, bid, "identified", actor="ingest")

    return {
        "batch_id": bid,
        "zip": str(zp),
        "scan": scan,
        "identify": res,
        "triage": ingest.triage_line(scan),
        "summary": identify.summary_text(res, scan),
        "roster_provided": roster is not None,
        "can_confirm": True,
    }


# ── 第二段：确认并落地 ──────────────────────────────────────────────────
def confirm(conn, batch_id: str, overrides: dict | None = None, actor: str = "操作员") -> dict:
    """确认识别结果：抽取选中文件 → 建 teams → 进 gated。

    overrides: {队号: zip 内路径}，人工改选用。
    """
    d = batch_dir(batch_id)
    scan = _load(d / "scan.json")
    res = _load(d / "identify.json")
    overrides = overrides or {}
    zp = Path(scan.get("zip_path") or scan["zip"])
    if not zp.exists():
        raise FileNotFoundError(f"原始安装包已不存在：{zp}（无法抽取，请重新上传）")

    # 组装最终选择（人工改选优先）
    chosen = {}
    for t in res["teams"]:
        code = t["code"]
        chosen[code] = overrides.get(code) or t["chosen"]
    for code, path in overrides.items():
        if code not in chosen:
            chosen[code] = path

    # 名单里有、包里没找到的队 → 记为 missing（进人工队列，不能让它们消失）
    missing_codes = (res.get("reconcile") or {}).get("missing") or []

    by_path = {e["path"]: e for e in scan["entries"]}
    wanted = [{"path": p, "code": code,
               "name": by_path.get(p, {}).get("name", Path(p).name)}
              for code, p in chosen.items()]
    dest = d / "papers"
    extracted = ingest.extract_selected(zp, wanted, dest)

    ok = [x for x in extracted if x.get("ok")]
    failed = [x for x in extracted if not x.get("ok")]

    conn.execute("BEGIN IMMEDIATE")
    try:
        repo.add_teams(conn, batch_id, [
            {"code": x["code"],
             "school": _school_of(res, x["code"]),
             "source_path": x["local_path"],
             "source_type": Path(x["local_path"]).suffix.lstrip(".").lower(),
             "selected_file": x["name"]}
            for x in ok])
        for x in failed:
            repo.add_teams(conn, batch_id, [
                {"code": x["code"], "school": _school_of(res, x["code"]),
                 "source_path": None, "source_type": None, "selected_file": x["name"]}])
            repo.mark(conn, batch_id, x["code"], "missing", actor,
                      payload={"reason": x.get("error")})
        for code in missing_codes:
            repo.add_teams(conn, batch_id, [
                {"code": code, "school": _school_of(res, code),
                 "source_path": None, "source_type": None, "selected_file": None}])
            repo.mark(conn, batch_id, code, "missing", actor,
                      payload={"reason": "名单内有、安装包内未找到"})
        n = repo.confirm_gate(conn, batch_id, actor)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise

    repo.set_batch_status(conn, batch_id, "confirmed", actor)
    _dump(d / "confirmed.json", {"chosen": chosen, "extracted": extracted})
    return {"batch_id": batch_id, "extracted": len(ok), "failed": len(failed),
            "missing": missing_codes, "gated": n,
            "papers_dir": str(dest), "bytes": sum(x.get("size", 0) for x in ok)}


def _school_of(res: dict, code: str) -> str:
    for t in res["teams"]:
        if t["code"] == code and t.get("dir"):
            return t["dir"][4:] or t["dir"]
    return ""
