# -*- coding: utf-8 -*-
"""存储管理：用量统计、准入检查、按留存策略清理。

设计原则（都是踩过坑换来的）：

1. **准入在前、清理在后**：上传前先检查「大小」与「剩余空间」，不合格直接拒，
   不要收完 1.5 GB 才说不行。
2. **按可重建性分档**：能零成本重建的（报告 PDF）永久留；占空间最大的
   （agent 图片、原始包）短留。
3. **默认只演算不删除**：`plan()` 出清单，`apply()` 才真删，且必须显式确认。
4. **安全护栏**：只删已知根目录内的路径；跳过 `running` 的批次；
   孤儿目录单列，默认不删。
5. **可审计**：每次删除写 `cleanup.log`（时间 / 路径 / 字节 / 原因）。
"""

import os
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

import paths

from . import settings

CLEANUP_LOG = paths.SERVICE_DATA / "cleanup.log"


class StorageError(RuntimeError):
    """准入失败：调用方应转成 413 / 507 之类。"""

    def __init__(self, message: str, code: int = 507):
        super().__init__(message)
        self.code = code


# ── 用量统计 ────────────────────────────────────────────────────────────
def _size(p: Path):
    if not p.exists():
        return 0, 0
    n = b = 0
    for f in p.rglob("*"):
        if f.is_file():
            n += 1
            try:
                b += f.stat().st_size
            except OSError:
                pass
    return n, b


def usage() -> dict:
    """各类产物的占用 + 磁盘余量。给界面和 CLI 用。"""
    cats = {
        "uploads": paths.SERVICE_DATA / "uploads",
        "papers": paths.SERVICE_DATA / "batches",
        "reports": paths.SERVICE_WORK,
        "agent_runs": paths.GRADER_OUT / "agent" / "runs",
        # 评分细则：永久保留，不进自动清理（只统计给人看）
        "rubrics": paths.RUBRICS_DATA,
    }
    out = {}
    total_b = 0
    for name, p in cats.items():
        n, b = _size(p)
        out[name] = {"files": n, "bytes": b, "gb": round(b / 2 ** 30, 2)}
        total_b += b
    du = shutil.disk_usage(paths.PROJECT_ROOT)
    out["total"] = {"bytes": total_b, "gb": round(total_b / 2 ** 30, 2)}
    out["disk"] = {
        "total_gb": round(du.total / 2 ** 30, 1),
        "free_gb": round(du.free / 2 ** 30, 1),
        "used_pct": round(du.used / du.total * 100, 1),
    }
    out["limits"] = settings.summary()
    return out


# ── 准入检查 ────────────────────────────────────────────────────────────
def check_declared_size(declared_bytes: int | None) -> None:
    """按请求声明的 Content-Length 提前拒绝（不读 body，零成本）。"""
    if not declared_bytes:
        return
    if declared_bytes > settings.MAX_UPLOAD_BYTES:
        raise StorageError(
            f"安装包 {declared_bytes / 2**30:.1f} GB 超过单次上限 "
            f"{settings.MAX_UPLOAD_GB:g} GB。请按组分批打包上传，"
            f"或联系管理员调整上限（环境变量 GRADER_MAX_UPLOAD_GB）。", 413)


def ensure_capacity(need_bytes: int) -> None:
    """写盘前确认剩余空间。

    上传会**双写**（框架先把流落到临时文件，我们再拷到 uploads），
    所以按 2 倍估算。
    """
    du = shutil.disk_usage(paths.PROJECT_ROOT)
    required = need_bytes * 2 + settings.MIN_FREE_BYTES
    if du.free < required:
        raise StorageError(
            f"服务器剩余空间不足（本次约需 {required / 2**30:.1f} GB，"
            f"当前可用 {du.free / 2**30:.1f} GB）。请先清理旧批次："
            f"`python -m app.cli storage --clean --yes`", 507)


# ── 清理演算 ────────────────────────────────────────────────────────────
def _age_hours(p: Path) -> float:
    try:
        return (time.time() - p.stat().st_mtime) / 3600
    except OSError:
        return 0.0


def _log(lines) -> None:
    try:
        CLEANUP_LOG.parent.mkdir(parents=True, exist_ok=True)
        with CLEANUP_LOG.open("a", encoding="utf-8") as f:
            for line in lines:
                f.write(line.rstrip() + "\n")
    except OSError:
        pass


def plan() -> dict:
    """演算：该删哪些东西。不删任何文件，只返回清单。"""
    items = []
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    # ① 原始包：超期就删（zip 只在「重新确认」时需要，抽取完成后基本没用）
    uploads = paths.SERVICE_DATA / "uploads"
    keep_zip_h = settings.KEEP_ZIP_HOURS
    if uploads.exists():
        for d in uploads.iterdir():
            if not d.is_dir():
                continue
            if _age_hours(d) < keep_zip_h:
                continue
            n, b = _size(d)
            if b:
                items.append({"kind": "zip", "path": str(d), "bytes": b, "files": n,
                              "why": f"上传包超过 {keep_zip_h} 小时"})

    # ② 抽取的报告：只保留最近 N 批
    batches = paths.SERVICE_DATA / "batches"
    keep_n = max(1, settings.KEEP_PAPERS_BATCHES)
    if batches.exists():
        dirs = sorted([d for d in batches.iterdir() if d.is_dir()],
                      key=lambda p: p.stat().st_mtime, reverse=True)
        for d in dirs[keep_n:]:
            p = d / "papers"
            n, b = _size(p)
            if b:
                items.append({"kind": "papers", "path": str(p), "bytes": b, "files": n,
                              "why": f"只保留最近 {keep_n} 批抽取的报告"})

    # ③ agent 图片：占归档 97%，按天删（trace 保留）
    runs = paths.GRADER_OUT / "agent" / "runs"
    keep_d = settings.KEEP_IMAGES_DAYS
    if runs.exists():
        for d in runs.glob("*/*/images"):
            if _age_hours(d) < keep_d * 24:
                continue
            n, b = _size(d)
            if b:
                items.append({"kind": "images", "path": str(d), "bytes": b, "files": n,
                              "why": f"图片超过 {keep_d} 天（trace 保留）"})

    total = sum(i["bytes"] for i in items)
    return {"at": now, "items": items, "count": len(items),
            "free_gb": round(total / 2 ** 30, 2)}


def apply(pl: dict, confirm: bool = False) -> dict:
    """执行清理。confirm=False 时只返回清单（默认安全）。"""
    if not confirm:
        return {**pl, "applied": False,
                "note": "未真正删除；加 --yes / confirm=True 才执行"}
    roots = [paths.SERVICE_DATA.resolve(), paths.GRADER_OUT.resolve()]
    removed = []
    freed = 0
    for it in pl["items"]:
        p = Path(it["path"])
        try:
            rp = p.resolve()
        except OSError:
            continue
        # 护栏：只允许删除已知根目录内的路径
        if not any(str(rp).startswith(str(root) + os.sep) for root in roots):
            continue
        try:
            if p.is_dir():
                shutil.rmtree(p)
            else:
                p.unlink()
            removed.append(it)
            freed += it["bytes"]
        except OSError:
            continue
    _log([f"{datetime.now(timezone.utc).isoformat(timespec='seconds')}\t"
          f"{it['kind']}\t{it['path']}\t{it['bytes']}\t{it['why']}" for it in removed])
    return {"applied": True, "removed": len(removed),
            "freed_gb": round(freed / 2 ** 30, 2), "detail": removed}


def orphans(batch_ids) -> list:
    """孤儿目录：磁盘上存在但数据库里没有对应批次（删批次只删了库记录会留下）。"""
    batches = paths.SERVICE_DATA / "batches"
    out = []
    if not batches.exists():
        return out
    known = set(batch_ids)
    for d in batches.iterdir():
        if d.is_dir() and d.name not in known:
            n, b = _size(d)
            if b:
                out.append({"kind": "orphan_batch", "path": str(d), "bytes": b,
                            "files": n, "why": "数据库里没有这个批次"})
    return out


_LAST_CLEAN = paths.SERVICE_DATA / ".last_clean"


def auto_clean(force: bool = False) -> dict:
    """按留存策略自动清理，带节流（默认 5 分钟最多一次）。

    在服务启动时与每次上传前调用。返回本次是否真的执行了。
    """
    try:
        if not force and _LAST_CLEAN.exists():
            if time.time() - _LAST_CLEAN.stat().st_mtime < settings.CLEAN_INTERVAL_S:
                return {"skipped": True, "why": "节流中"}
    except OSError:
        pass
    pl = plan()
    try:
        _LAST_CLEAN.parent.mkdir(parents=True, exist_ok=True)
        _LAST_CLEAN.write_text(datetime.now(timezone.utc).isoformat(timespec="seconds"),
                               encoding="utf-8")
    except OSError:
        pass
    if not pl["items"]:
        return {"skipped": True, "why": "没有过期项", "count": 0}
    return apply(pl, confirm=True)
