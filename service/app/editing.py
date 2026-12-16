# -*- coding: utf-8 -*-
"""评分报告的人工复核（结构化覆盖）。

设计：
  · 老师只改两块：
      一、二级指标明细表 → 得分 / 档位 / 核心依据 / 主要扣分点 / 改进建议
      三～七          → 纯文本
      二、分数汇总     → **不手填**，由明细表重算（等级 = 下属二级之和，总分 = 全部二级之和）
  · AI 原始 report.md **永不覆盖**；人工覆盖存 teams.manual_json，渲染时由
    「AI md + override」合成。
  · 保存前用 `verify_report` 硬校验（区间 / 加和 / 总分 / 整数 / 字体档位约束），
    和自动批改同一个门禁——不过不给存。
  · 恢复 AI 原判 = 清掉 override，用 AI md 重新出 PDF。
"""

import json
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import paths
from . import reports

sys.path.insert(0, str(paths.GRADER_CORE))
import config as core_config  # noqa: E402

# 文本上限（2026-12-15 定稿：明细表三列各 150 字；三~七各 1500 字）
MAX_CELL = 150
MAX_SECTION = 1500
MAX_REVIEWER = 50
MAX_NOTE = 200

# 三级小节：编号 → 键；标题由原报告里的标题行决定
SEC_KEYS = ("3", "4", "5", "6", "7")
NUM2KEY = {"一": "1", "二": "2", "三": "3", "四": "4", "五": "5", "六": "6", "七": "7"}
KEY2LABEL = {"3": "主要优点", "4": "关键扣分点", "5": "改进建议", "6": "总体评价", "7": "最终结论"}

_H2_RE = re.compile(r"^##\s*([一二三四五六七])\s*、\s*(.*?)\s*$")
_ITEM_RE = re.compile(r"^([A-Za-z]+\d+)\s*(.*)$")
_NUM_RE = re.compile(r"^\*{0,2}\s*(\d+(?:\.\d+)?)\s*\*{0,2}$")
_META_TOTAL_RE = re.compile(r"(META\|[^\n]*?total=)(\d+(?:\.\d+)?)")
_CONCLUSION_TOTAL_RE = re.compile(
    r"最终得分\s*[:：]?\s*\*{0,2}\s*(\d+(?:\.\d+)?)\s*/\s*(\d+)\s*\*{0,2}")


class EditError(ValueError):
    """复核输入不合法 / 校验失败（调用方转 400）。"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_rubric_dict(rubric_id: str) -> dict:
    r, _p = core_config.load_rubric(rubric_id or "intl-2026-r1")
    return r


# ── 解析 ────────────────────────────────────────────────────────────────
def _cells(line: str):
    s = line.strip()
    if not s.startswith("|"):
        return None
    inner = s[1:]
    if inner.endswith("|"):
        inner = inner[:-1]
    return [c.strip() for c in inner.split("|")]


def _num(s):
    m = _NUM_RE.match((s or "").strip())
    return float(m.group(1)) if m else None


def _fmt(x) -> str:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return str(x)
    if f == int(f):
        return str(int(f))
    return f"{f:g}"


def _parse_sections(lines):
    """返回 {key: {"title","text"}}，只取 3~7 节（1/2 是表格）。

    注意：末尾的 META|... 行**不算进第 7 节正文**（那是机器用的元信息，
    展示/编辑都不该看到它）。磁盘上的原 md 不受影响。
    """
    out = {}
    cur = None
    buf = []
    cur_title = ""
    for ln in lines:
        m = _H2_RE.match(ln)
        if m:
            if cur in SEC_KEYS:
                out[cur] = {"title": cur_title, "text": "\n".join(buf).strip()}
            cur = NUM2KEY.get(m.group(1))
            cur_title = m.group(2) if cur in SEC_KEYS else ""
            buf = []
            continue
        if cur in SEC_KEYS:
            if ln.strip().startswith("META|"):
                continue
            buf.append(ln)
    if cur in SEC_KEYS:
        out[cur] = {"title": cur_title, "text": "\n".join(buf).strip()}
    return out


def _parse_total(md: str):
    for ln in md.splitlines():
        cells = _cells(ln)
        if cells and len(cells) == 3 and "总分" in cells[0]:
            n = _num(cells[2])
            if n is not None:
                return n
    return None


def parse_report(md: str) -> dict:
    """把报告 md 解析成结构化（明细表 + 三~七文本 + 总分）。"""
    lines = md.splitlines()
    items = []
    for ln in lines:
        cells = _cells(ln)
        if not cells or len(cells) != 7:
            continue
        m = _ITEM_RE.match(cells[0])
        if not m:
            continue
        full, score = _num(cells[1]), _num(cells[2])
        if full is None or score is None:
            continue
        items.append({
            "code": m.group(1).upper(),
            "name": m.group(2).strip(),
            "full": full,
            "score": score,
            "band": cells[3].strip(),
            "evidence": cells[4].strip(),
            "deduction": cells[5].strip(),
            "advice": cells[6].strip(),
        })
    return {"items": items, "sections": _parse_sections(lines), "total": _parse_total(md)}


# ── 当前生效值（AI + override）───────────────────────────────────────────
def effective(ai_md: str, override: dict | None) -> dict:
    """AI 报告 + 人工覆盖 → 当前生效的明细项与三~七文本。"""
    parsed = parse_report(ai_md)
    ov_items = (override or {}).get("items") or {}
    items = []
    for it in parsed["items"]:
        cur = dict(it)
        o = ov_items.get(it["code"]) if isinstance(ov_items, dict) else None
        if isinstance(o, dict):
            for k in ("score", "band", "evidence", "deduction", "advice"):
                if k in o and o[k] is not None:
                    cur[k] = o[k]
        items.append(cur)
    sections = {k: v["text"] for k, v in parsed["sections"].items()}
    ov_sec = (override or {}).get("sections") or {}
    if isinstance(ov_sec, dict):
        for k in SEC_KEYS:
            if isinstance(ov_sec.get(k), str):
                sections[k] = ov_sec[k]
    return {"items": items, "sections": sections, "total": parsed["total"],
            "parsed": parsed}


def _group_sums(items, rubric):
    score = {}
    for it in items:
        try:
            score[it["code"]] = float(it["score"])
        except (TypeError, ValueError):
            score[it["code"]] = 0.0
    groups = {}
    for g in (rubric.get("structure") or {}).get("groups") or []:
        groups[g["code"]] = sum(score.get(m, 0.0) for m in g.get("members") or [])
    total = sum(groups.values()) if groups else sum(score.values())
    return groups, total


# ── 重写 md ─────────────────────────────────────────────────────────────
def _sync_conclusion(md: str, old_total, new_total) -> str:
    """七里的“最终得分：**旧/100**”——只在它仍等于原总分时自动换成新总分。"""
    def _repl(m):
        num = m.group(1)
        try:
            same = old_total is not None and abs(float(num) - float(old_total)) < 1e-9
        except (TypeError, ValueError):
            same = False
        return m.group(0).replace(num, _fmt(new_total)) if same else m.group(0)
    return _CONCLUSION_TOTAL_RE.sub(_repl, md)


def rebuild_md(ai_md: str, eff: dict, rubric: dict) -> tuple[str, float]:
    """把生效值写回 md（明细表 / 汇总表 / 总分），返回 (新 md, 新总分)。"""
    lines = ai_md.splitlines()
    by_code = {it["code"]: it for it in eff["items"]}
    rubric_inds = {i["code"]: i for i in (rubric.get("structure") or {}).get("indicators") or []}
    groups_sum, total = _group_sums(eff["items"], rubric)

    out = []
    total_written = False
    for ln in lines:
        cells = _cells(ln)
        # 明细表行（7 列）
        if cells and len(cells) == 7:
            m = _ITEM_RE.match(cells[0])
            if m and m.group(1).upper() in by_code:
                it = by_code[m.group(1).upper()]
                full = rubric_inds.get(it["code"], {}).get("full", it["full"])
                name = it.get("name") or rubric_inds.get(it["code"], {}).get("name", "")
                new_cells = [
                    f'{it["code"]} {name}'.strip(),
                    _fmt(full), _fmt(it["score"]), it.get("band") or "",
                    (it.get("evidence") or "").replace("|", "｜").replace("\n", " "),
                    (it.get("deduction") or "").replace("|", "｜").replace("\n", " "),
                    (it.get("advice") or "").replace("|", "｜").replace("\n", " "),
                ]
                out.append("| " + " | ".join(new_cells) + " |")
                continue
        # 汇总表（3 列）
        if cells and len(cells) == 3 and _num(cells[1]) is not None and _num(cells[2]) is not None:
            if "总分" in cells[0]:
                out.append(f"| **总分** | **{_fmt(rubric.get('total', 100))}** | **{_fmt(total)}** |")
                total_written = True
                continue
            m = re.match(r"^\*{0,2}\s*([A-Za-z]+)\b", cells[0])
            if m and m.group(1) in groups_sum:
                out.append(f"| {cells[0]} | {cells[1]} | {_fmt(groups_sum[m.group(1)])} |")
                continue
        out.append(ln)

    md = "\n".join(out)
    if not total_written:
        raise EditError("报告里没有「总分」行，无法重写汇总表")
    # META 行总分
    md = _META_TOTAL_RE.sub(lambda m: m.group(1) + _fmt(total), md)
    return md, total


def apply_sections(md: str, sections: dict) -> str:
    """替换 3~7 节正文（标题行保留）。sections: {key: text}。"""
    if not sections:
        return md
    lines = md.splitlines()
    out = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        m = _H2_RE.match(ln)
        key = NUM2KEY.get(m.group(1)) if m else None
        out.append(ln)
        i += 1
        if key in SEC_KEYS and key in sections:
            while i < len(lines) and not lines[i].startswith("## ") \
                    and not lines[i].strip().startswith("META|"):
                i += 1
            while out and out[-1] == "":
                out.pop()
            out.append("")
            out.append(sections[key].strip())
            out.append("")
    return "\n".join(out)


# ── 校验 ────────────────────────────────────────────────────────────────
def validate_md(md_text: str, rubric_id: str, font_status: str | None = None):
    """用 pipeline.verify（verify_report）对 md 文本做硬校验。返回 (ok, errors, total)。"""
    from . import pipeline
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "report.md"
        p.write_text(md_text, encoding="utf-8")
        return pipeline.verify(p, font_status, rubric_id)


# ── 输入归一化（合并到当前生效值）────────────────────────────────────────
def merge_payload(ai_md: str, override: dict | None, payload: dict, rubric: dict) -> dict:
    """把 PUT 请求合并到当前生效值上并做类型/长度校验；返回新的 override 字典（不含 at）。"""
    if not isinstance(payload, dict):
        raise EditError("请求体必须是 JSON 对象")
    eff = effective(ai_md, override)
    errors = []

    reviewer = payload.get("reviewer", (override or {}).get("reviewer", "") or "")
    if not isinstance(reviewer, str):
        errors.append("reviewer 必须是字符串")
        reviewer = ""
    reviewer = reviewer.strip()
    if len(reviewer) > MAX_REVIEWER:
        errors.append(f"复核人不能超过 {MAX_REVIEWER} 字")

    note = payload.get("note", (override or {}).get("note", "") or "")
    if not isinstance(note, str):
        errors.append("note 必须是字符串")
        note = ""
    note = note.strip()
    if len(note) > MAX_NOTE:
        errors.append(f"复核说明不能超过 {MAX_NOTE} 字")

    inds = {i["code"]: i for i in (rubric.get("structure") or {}).get("indicators") or []}
    bands = list((rubric.get("structure") or {}).get("bands") or [])
    items_by_code = {it["code"]: it for it in eff["items"]}

    raw_items = payload.get("items")
    if raw_items is None:
        raw_items = []
    if isinstance(raw_items, dict):
        raw_items = [{"code": k, **v} for k, v in raw_items.items() if isinstance(v, dict)]
    if not isinstance(raw_items, list):
        raise EditError("items 必须是数组")
    for ri in raw_items:
        if not isinstance(ri, dict):
            errors.append("items 的每一项必须是对象")
            continue
        code = str(ri.get("code") or "").strip().upper()
        if not code:
            errors.append("items 里有缺少 code 的项")
            continue
        if code not in inds:
            errors.append(f"未知指标 {code}")
            continue
        cur = items_by_code.get(code)
        if cur is None:
            errors.append(f"报告里找不到指标 {code}")
            continue
        if "score" in ri and ri["score"] is not None:
            v = ri["score"]
            if isinstance(v, bool) or not isinstance(v, (int, float, str)):
                errors.append(f"{code} 的得分不是数字")
            else:
                try:
                    fv = float(v)
                except (TypeError, ValueError):
                    errors.append(f"{code} 的得分不是数字")
                else:
                    cur["score"] = fv
        if "band" in ri and ri["band"] is not None:
            b = str(ri["band"]).strip()
            if b not in bands:
                errors.append(f"{code} 的档位 {b!r} 不在细则档位 {bands} 里")
            else:
                cur["band"] = b
        for k in ("evidence", "deduction", "advice"):
            if k in ri and ri[k] is not None:
                if not isinstance(ri[k], str):
                    errors.append(f"{code} 的 {k} 必须是字符串")
                    continue
                txt = ri[k].strip()
                if len(txt) > MAX_CELL:
                    errors.append(f"{code} 的 {k} 超过 {MAX_CELL} 字（{len(txt)}）")
                cur[k] = txt

    sections = dict(eff["sections"])
    raw_sec = payload.get("sections")
    if raw_sec is not None:
        if not isinstance(raw_sec, dict):
            raise EditError("sections 必须是对象 {编号: 文本}")
        for k, v in raw_sec.items():
            key = str(k)
            if key not in SEC_KEYS:
                errors.append(f"未知小节 {key}")
                continue
            if not isinstance(v, str):
                errors.append(f"第 {key} 节必须是文本")
                continue
            txt = v.strip()
            if len(txt) > MAX_SECTION:
                errors.append(f"第 {key} 节超过 {MAX_SECTION} 字（{len(txt)}）")
            sections[key] = txt

    if errors:
        raise EditError("；".join(errors[:20]))
    return {
        "reviewer": reviewer,
        "note": note,
        "items": {it["code"]: {
            "score": it["score"], "band": it["band"],
            "evidence": it["evidence"], "deduction": it["deduction"], "advice": it["advice"],
        } for it in eff["items"]},
        "sections": sections,
    }


def section_texts(md: str) -> dict:
    """从 md 里取 3~7 节正文文本（{key: text}）。"""
    return {k: v["text"] for k, v in _parse_sections(md.splitlines()).items()}


def compose(ai_md: str, override: dict, rubric: dict,
            prev_total=None) -> tuple[str, float]:
    """AI md + 完整 override（来自 merge_payload）→ (编辑后的 md, 新总分)。

    prev_total：修改前的生效总分（用于判断“七”里那句旧的最终得分是否要自动跟随）。
    不传则退回 AI 原总分。
    """
    eff = effective(ai_md, override)
    old_total = prev_total if prev_total is not None else eff.get("total")
    md, total = rebuild_md(ai_md, eff, rubric)
    # 先套三~七文本（含老师可能改过的），再同步结论里的旧总分
    md = apply_sections(md, override.get("sections") or {})
    md = _sync_conclusion(md, old_total, total)
    return md, total


def human_markdown(ai_md: str, override: dict | None, rubric: dict, team,
                   total=None) -> str:
    """合成给人看的报告 md（有 override 用人工版）。"""
    code = team["code"] if "code" in team.keys() else ""
    school = team["school"] if "school" in team.keys() else ""
    if override:
        md, new_total = compose(ai_md, override, rubric)
        return reports.md_for_human(
            md, code=code, school=school or "",
            total=new_total, date=(team["updated_at"] or "")[:10] if "updated_at" in team.keys() else "",
            reviewer=override.get("reviewer", "") or "",
            reviewed_at=override.get("at", "") or "")
    return reports.md_for_human(
        ai_md, code=code, school=school or "",
        total=total if total is not None else (team["total"] if "total" in team.keys() else None),
        date=(team["updated_at"] or "")[:10] if "updated_at" in team.keys() else "")


def structured(ai_md: str, override: dict | None, rubric: dict | None) -> dict:
    """给前端的结构化当前值：明细项 + 三~七 + 总分。"""
    eff = effective(ai_md, override)
    inds = {i["code"]: i for i in ((rubric or {}).get("structure") or {}).get("indicators") or []}
    items = []
    for it in eff["items"]:
        rind = inds.get(it["code"], {})
        items.append({
            "code": it["code"],
            "name": it.get("name") or rind.get("name", ""),
            "full": rind.get("full", it.get("full")),
            "bands": rind.get("bands") or {},
            "score": it["score"],
            "band": it["band"],
            "evidence": it.get("evidence", ""),
            "deduction": it.get("deduction", ""),
            "advice": it.get("advice", ""),
        })
    total = eff["total"]
    if rubric is not None and eff["items"]:
        _g, t = _group_sums(eff["items"], rubric)
        total = t
    sections = {}
    parsed_titles = eff["parsed"]["sections"]
    for k in SEC_KEYS:
        sections[k] = {
            "title": parsed_titles.get(k, {}).get("title") or KEY2LABEL.get(k, ""),
            "text": eff["sections"].get(k, ""),
        }
    return {"items": items, "total": total if total is not None else 0,
            "sections": sections}


def ai_struct(ai_md: str) -> dict:
    """AI 原判（对照用）：明细含三段原文文本 + 三~七文本。

    始终来自 AI 原报告 md，不受人工复核影响；三段文本没有时给空字符串。
    """
    p = parse_report(ai_md)
    meta = reports.parse_meta(ai_md)
    items = {}
    for it in p["items"]:
        items[it["code"]] = {
            "score": it["score"],
            "band": it["band"],
            "evidence": it.get("evidence") or "",
            "deduction": it.get("deduction") or "",
            "advice": it.get("advice") or "",
        }
    sections = {}
    for k in SEC_KEYS:
        sec = p["sections"].get(k) or {}
        sections[k] = {
            "title": sec.get("title") or KEY2LABEL.get(k, ""),
            "text": sec.get("text") or "",
        }
    return {"total": p["total"], "title": (meta.get("title") or None),
            "items": items, "sections": sections}


# ── 轻量读取：列表接口要的 title / ai_total（按文件 mtime 缓存）──────────
_BRIEF_CACHE: dict[str, tuple[int, dict]] = {}


def ai_brief(md_path) -> dict:
    """从 AI 原报告 md 里取 {title, ai_total}。无文件时两项都是 None。

    列表接口每队都要它；读过的文件按 (路径, mtime) 缓存，文件不变不重读。
    """
    empty = {"title": None, "ai_total": None}
    try:
        if md_path is None:
            return empty
        p = Path(md_path)
        if not p.exists():
            return empty
        mtime = p.stat().st_mtime_ns
        key = str(p)
        hit = _BRIEF_CACHE.get(key)
        if hit and hit[0] == mtime:
            return hit[1]
        md = p.read_text(encoding="utf-8")
        meta = reports.parse_meta(md)
        parsed = parse_report(md)
        out = {"title": (meta.get("title") or None), "ai_total": parsed["total"]}
        _BRIEF_CACHE[key] = (mtime, out)
        return out
    except Exception:  # noqa: BLE001
        return empty


def scored_at(conn, team) -> str | None:
    """AI 出分时间（ISO 8601 UTC）。不随人工复核 / reset 改变。

    优先取事件表里 team.status → done 的时间；老批次（重建库时没写事件）
    回退到 result_json.started_at + elapsed_s（本机时区 → UTC）。
    """
    try:
        ev = conn.execute(
            "SELECT created_at FROM events WHERE batch_id=? AND code=?"
            " AND action='team.status' AND to_status='done'"
            " ORDER BY id DESC LIMIT 1",
            (team["batch_id"], team["code"])).fetchone()
    except Exception:  # noqa: BLE001
        ev = None
    if ev is not None and ev["created_at"]:
        return ev["created_at"]
    try:
        rj = json.loads(team["result_json"] or "{}")
    except Exception:  # noqa: BLE001
        rj = {}
    started = rj.get("started_at")
    if not started:
        return None
    try:
        dt = datetime.fromisoformat(str(started).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.astimezone()           # naive → 按本机时区解释
        try:
            from datetime import timedelta
            dt = dt + timedelta(seconds=float(rj.get("elapsed_s") or 0))
        except (TypeError, ValueError):
            pass
        return dt.astimezone(timezone.utc).isoformat(timespec="seconds")
    except Exception:  # noqa: BLE001
        return None
