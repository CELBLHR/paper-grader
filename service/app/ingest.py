# -*- coding: utf-8 -*-
"""摄取层：把主办方给的 zip 变成「一份可审的文件清单」，并只抽取选中的文件。

核心原则：**全程不解压全量。**
  1. 只读 zip 中央目录 → 秒级拿到全量清单（5–6 GB 的包也不解压）；
  2. 识别层在清单上工作（见 identify.py）；
  3. 人确认后，只抽取被选中的那 N 个条目（通常约 840 MB）。

已知的坑（都在这里处理）：
  · 中文文件名：Windows 压的 zip 常用 GBK，zipfile 会按 cp437 解出乱码 → 反解回 GBK
  · 加密包：只检测并提示，本期不解压
  · 垃圾文件：__MACOSX / .DS_Store / Thumbs.db / ~$xxx.docx
  · 路径穿越：条目含 `..` 或绝对路径 → 抽取时清洗，防 zip slip
  · 超长路径：Windows 260 字符限制 → 抽出时改短名
"""

import re
import zipfile
from pathlib import Path

# 可批改的报告类型
REPORT_EXTS = {".pdf", ".docx", ".doc"}
# 明确与本任务无关的大件
IGNORE_EXTS = {".pptx", ".ppt", ".xlsx", ".xls", ".mp4", ".mov", ".avi", ".zip",
               ".rar", ".7z", ".dwg", ".step", ".stp", ".igs", ".iges", ".exe",
               ".psd", ".ai", ".skp", ".prt", ".sldprt"}
JUNK_NAMES = re.compile(
    r"(^__MACOSX/|/\.DS_Store$|/Thumbs\.db$|/~\$|^\.DS_Store$|/desktop\.ini$)", re.I)


def _fix_name(info: zipfile.ZipInfo) -> str:
    """修中文文件名乱码：未置 UTF-8 标志位的条目，zipfile 按 cp437 解码。"""
    name = info.filename
    if info.flag_bits & 0x800:      # 已声明 UTF-8
        return name
    try:
        return name.encode("cp437").decode("gbk")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return name


def scan_zip(zip_path: Path) -> dict:
    """只读中央目录，返回清单 + 输入体检结果。不写磁盘。"""
    zp = Path(zip_path)
    entries = []
    anomalies = {"encrypted": [], "junk": 0, "zero_byte": 0,
                 "unsupported": 0, "long_path": [], "nonascii_fixed": 0}
    total_uncompressed = 0
    with zipfile.ZipFile(zp) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            total_uncompressed += info.file_size
            raw = info.filename
            name = _fix_name(info)
            if name != raw:
                anomalies["nonascii_fixed"] += 1
            if JUNK_NAMES.search(name):
                anomalies["junk"] += 1
                continue
            ext = Path(name).suffix.lower()
            if ext in IGNORE_EXTS:
                anomalies["unsupported"] += 1
                continue
            if info.flag_bits & 0x1:
                anomalies["encrypted"].append(name)
            if info.file_size == 0:
                anomalies["zero_byte"] += 1
            if len(name) > 240:
                anomalies["long_path"].append(name)
            entries.append({
                "path": name,
                "name": Path(name).name,
                "ext": ext,
                "size": info.file_size,
                "crc": info.CRC,
                "is_report_type": ext in REPORT_EXTS,
            })

    if zipfile.is_zipfile(zp) is False:
        raise ValueError(f"不是有效的 zip：{zp.name}")

    report_entries = [e for e in entries if e["is_report_type"]]
    return {
        "zip": zp.name,
        "size_mb": round(zp.stat().st_size / 1048576, 1),
        "total_uncompressed_mb": round(total_uncompressed / 1048576, 1),
        "total_entries": len(entries),
        "report_entries": len(report_entries),
        "report_size_mb": round(sum(e["size"] for e in report_entries) / 1048576, 1),
        "exts": _ext_histogram(entries),
        "anomalies": anomalies,
        "entries": entries,
        "encrypted": bool(anomalies["encrypted"]),
    }


def _ext_histogram(entries) -> dict:
    hist = {}
    for e in entries:
        hist[e["ext"] or "(无后缀)"] = hist.get(e["ext"] or "(无后缀)", 0) + 1
    return dict(sorted(hist.items(), key=lambda kv: -kv[1]))


def _safe_relpath(name: str) -> Path:
    """防 zip slip：去掉盘符、开头的分隔符、所有 `..`。"""
    p = name.replace("\\", "/")
    p = re.sub(r"^[A-Za-z]:", "", p).lstrip("/")
    parts = [x for x in p.split("/") if x not in ("", ".", "..")]
    return Path(*parts) if parts else Path("unnamed")


def extract_selected(zip_path: Path, wanted: list[dict], dest: Path) -> list[dict]:
    """只抽取指定条目。wanted 元素需含 path；返回抽取结果（含落盘路径）。"""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    done = []
    with zipfile.ZipFile(zip_path) as z:
        by_name = {_fix_name(i): i for i in z.infolist()}
        for w in wanted:
            info = by_name.get(w["path"])
            if info is None:
                done.append({**w, "ok": False, "error": "条目不存在"})
                continue
            rel = _safe_relpath(w["path"])
            if len(str(rel)) > 240:                     # 超长路径改短名
                rel = Path(*rel.parts[:2], rel.name[:80]) if len(rel.parts) > 2 else Path(rel.name[:80])
            out = dest / rel
            try:
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(z.read(info))
                done.append({**w, "ok": True, "local_path": str(out),
                             "size": out.stat().st_size})
            except Exception as e:  # noqa: BLE001
                done.append({**w, "ok": False, "error": f"{type(e).__name__}: {e}"})
    return done


def triage_line(scan: dict) -> str:
    """一句话体检结论，给审批人看。"""
    a = scan["anomalies"]
    bits = [f"{scan['total_entries']} 个文件 / {scan['size_mb']} MB",
            f"解压后约 {scan['total_uncompressed_mb']} MB",
            f"其中可批改报告 {scan['report_entries']} 份（{scan['report_size_mb']} MB，"
            f"节省 {round(100 - 100 * scan['report_size_mb'] / max(scan['total_uncompressed_mb'], 0.1))}%）"]
    if scan["encrypted"]:
        bits.append(f"⚠ 加密条目 {len(a['encrypted'])} 个，本期不解压")
    if a["junk"]:
        bits.append(f"已过滤垃圾 {a['junk']}")
    if a["unsupported"]:
        bits.append(f"已跳过无关大件 {a['unsupported']}")
    if a["zero_byte"]:
        bits.append(f"零字节 {a['zero_byte']}")
    if a["long_path"]:
        bits.append(f"超长路径 {len(a['long_path'])}（抽取时改短名）")
    if a["nonascii_fixed"]:
        bits.append(f"中文名修正 {a['nonascii_fixed']}")
    return "；".join(bits)
