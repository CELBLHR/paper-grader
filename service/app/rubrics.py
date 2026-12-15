# -*- coding: utf-8 -*-
"""评分细则导入：PDF → 结构化细则（draft）→ 人确认 → active 锁定。

职责边界：
  · grader 提供纯函数：validate / render_markdown / implemented_specs / 检查器注册表
  · 本模块负责：PDF 取文（无文字层自动走页面视觉）、调模型抽取、错误回灌自修、
    落盘（data/products/rubrics/<id>/）、状态机（draft→active→archived）、
    以及对外 JSON（RubricSummary / RubricDetail）。

设计取舍：
  · 抽取失败（重试耗尽）也落盘成 draft，errors 存在 validation.json 里——人可以看到错在哪，
    改一改再确认；但**只有校验 0 错误才能 active**。
  · active 之后 YAML 永久不可变（immutable: true）。改口径 = 重新导入新 ID，旧细则置 archived。
  · checks 只写白名单（implemented=True）里的类型；未实现的客观条款进 review.unmapped_rules，
    向老师诚实披露，由 Agent 判读。
"""

import base64
import json
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import yaml

import paths

# 复用判分内核（纯函数，不碰内核的编排）
sys.path.insert(0, str(paths.GRADER_CORE))
import check_registry as check_reg  # noqa: E402
import validate_rubric as vr  # noqa: E402
import config as core_config  # noqa: E402

MAX_PDF_BYTES = 20 * 1024 * 1024
MAX_PAGES = 20
MAX_ATTEMPTS = 3          # 首轮 + 2 轮错误回灌自修
MODEL_MAX_TOKENS = 8096
MODEL_TIMEOUT = 240
DEFAULT_POLICY = "default-v2"
DEFAULT_DOC_TYPE = "技术报告"

RID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_DATE_RE = re.compile(r"^r(\d{8})-(\d+)$")

# 白名单类型的展示名（与前端 available_checks 对齐）
CHECK_LABELS = {
    "text_length": "正文字数阈值",
    "pdf_font_profile": "正文字体字号",
}
CHECK_DESCS = {
    "text_length": "按 Word 口径统计正文字数，±15% 死区",
    "pdf_font_profile": "从 PDF/DOCX 提取正文主体字体与字号，扫描件自动 unknown 不扣分",
}


class RubricError(Exception):
    """带 HTTP 语义的错误：调用方转成 HTTPException(e.code, str(e))。"""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


# ── 小工具 ──────────────────────────────────────────────────────────────
def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _today() -> str:
    return time.strftime("%Y-%m-%d")


def _s(v) -> str:
    return (str(v) if v is not None else "").strip()


def _int(v, default=None):
    if isinstance(v, bool):
        return default
    if isinstance(v, (int, float)):
        return int(round(v))
    if isinstance(v, str):
        m = re.search(r"-?\d+", v)
        if m:
            return int(m.group(0))
    return default


def _range(v):
    """把 [lo, hi] / "10-12" / 单值 统一成 [int, int]。"""
    if isinstance(v, (list, tuple)) and len(v) == 2:
        lo, hi = _int(v[0]), _int(v[1])
        if lo is not None and hi is not None:
            return [lo, hi]
    if isinstance(v, str):
        m = re.match(r"\s*(\d+)\s*[-–—~～至]\s*(\d+)\s*$", v)
        if m:
            return [int(m.group(1)), int(m.group(2))]
        n = _int(v)
        if n is not None:
            return [n, n]
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        n = int(v)
        return [n, n]
    return v


# ── 目录与存储 ──────────────────────────────────────────────────────────
def _data_root() -> Path:
    return paths.RUBRICS_DATA


def dir_of(rid: str) -> Path:
    if not RID_RE.match(rid or ""):
        raise RubricError(400, f"非法的细则 ID：{rid!r}")
    return _data_root() / rid


def source_pdf_path(rid: str) -> Path:
    return dir_of(rid) / "source.pdf"


def yaml_path(rid: str, source: str | None = None) -> Path:
    """双源定位：内置优先，其次导入目录。"""
    if source == "builtin" or (source is None and rid in _builtin_ids()):
        return paths.GRADER / "rubrics" / f"{rid}.yaml"
    return dir_of(rid) / "rubric.yaml"


def _builtin_ids() -> set:
    d = paths.GRADER / "rubrics"
    if not d.is_dir():
        return set()
    return {p.stem for p in d.glob("*.yaml")}


def _read_yaml(p: Path) -> dict:
    try:
        r = yaml.safe_load(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise RubricError(404, f"细则文件不存在：{p.name}")
    except Exception as e:  # noqa: BLE001
        raise RubricError(500, f"细则文件解析失败：{type(e).__name__}: {e}")
    if not isinstance(r, dict):
        raise RubricError(500, "细则文件内容不是一个字典")
    return r


def _write_yaml(p: Path, r: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(r, allow_unicode=True, sort_keys=False, width=1000)
    p.write_text(text, encoding="utf-8")


def _write_json(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


# ── ID 生成：rYYYYMMDD-NN ───────────────────────────────────────────────
def next_id(conn) -> str:
    day = time.strftime("%Y%m%d")
    prefix = f"r{day}-"
    used = set()
    try:
        rows = conn.execute("SELECT id FROM rubrics WHERE id LIKE ?", (prefix + "%",)).fetchall()
        for row in rows:
            m = _DATE_RE.match(row["id"])
            if m and m.group(1) == day:
                used.add(int(m.group(2)))
    except Exception:  # noqa: BLE001  表可能还没建（极端情况）
        pass
    root = _data_root()
    if root.is_dir():
        for d in root.iterdir():
            m = _DATE_RE.match(d.name)
            if m and m.group(1) == day:
                used.add(int(m.group(2)))
    return f"{prefix}{max(used) + 1 if used else 1:02d}"


# ── 检查项摘要与展示 ────────────────────────────────────────────────────
def _checks_summary(checks: list) -> list:
    out = []
    for c in checks or []:
        if not isinstance(c, dict) or c.get("enabled") is False:
            continue
        t = c.get("type")
        feeds = ",".join(str(x) for x in (c.get("feeds") or []))
        tail = f" ({feeds})" if feeds else ""
        if t == "text_length":
            op = {"<=": "≤", ">=": "≥"}.get(c.get("op"), c.get("op") or "")
            target = "正文字数" if c.get("target") == "body" else f"{c.get('target') or ''}长度"
            out.append(f"{target} {op}{c.get('value')}{tail}")
        elif t == "pdf_font_profile":
            body = next((e for e in (c.get("expect") or [])
                         if isinstance(e, dict) and e.get("role") == "body"), None)
            if body:
                sp = body.get("size_pt")
                sp_txt = f"{sp:g}" if isinstance(sp, (int, float)) else str(sp or "")
                out.append(f"正文{body.get('family') or ''} {sp_txt}pt{tail}".replace("  ", " "))
            else:
                out.append(f"字体字号{tail}")
        else:
            out.append(f"{c.get('desc') or t}{tail}")
    return out


def _feeds_by_keyword(r: dict, keywords: tuple) -> list:
    """按判据原文里的关键词猜默认 feeds（只用于「一键追加」的模板）。"""
    crit = r.get("criteria") or {}
    found = []
    for ind in (r.get("structure") or {}).get("indicators") or []:
        code = ind.get("code")
        txt = json.dumps(crit.get(code) or {}, ensure_ascii=False)
        if any(k in txt for k in keywords):
            found.append(code)
    return found[:2]


def available_checks(r: dict) -> list:
    """白名单内可一键追加的检查项模板（字段与前端 RubricAvailableCheck 对齐）。"""
    specs = check_reg.implemented_specs()
    wc_feeds = _feeds_by_keyword(r, ("字数", "字以上", "字", "4000"))
    font_feeds = _feeds_by_keyword(r, ("仿宋", "宋体", "黑体", "字体", "字号", "四号", "小四"))
    items = [
        {
            "type": "text_length",
            "label": CHECK_LABELS["text_length"],
            "desc": CHECK_DESCS["text_length"],
            "default_item": {
                "id": "body_wordcount", "type": "text_length",
                "desc": "正文字数 ≥4000", "target": "body", "op": ">=", "value": 4000,
                "feeds": wc_feeds, "enabled": True,
            },
        },
        {
            "type": "pdf_font_profile",
            "label": CHECK_LABELS["pdf_font_profile"],
            "desc": CHECK_DESCS["pdf_font_profile"],
            "default_item": {
                "id": "font_profile", "type": "pdf_font_profile",
                "desc": "正文字体要求仿宋四号",
                "expect": [{"role": "body", "family": "仿宋", "size_pt": 14, "label": "四号"}],
                "feeds": font_feeds, "enabled": True,
            },
        },
    ]
    # 只返回注册表里确实已实现的类型（未来新增会自动带出，但这里先按表过滤）
    return [it for it in items if it["type"] in specs]


# ── Row → JSON ──────────────────────────────────────────────────────────
def _used_batches(conn, rid: str) -> int:
    try:
        row = conn.execute("SELECT COUNT(*) AS n FROM batches WHERE rubric_id=?",
                           (rid,)).fetchone()
        return int(row["n"]) if row else 0
    except Exception:  # noqa: BLE001
        return 0


def _summary_from_row(conn, row) -> dict:
    try:
        summary = json.loads(row["checks_summary"] or "[]")
    except Exception:  # noqa: BLE001
        summary = []
    return {
        "id": row["id"],
        "name": row["name"] or "",
        "event": row["event"] or "",
        "track": row["track"] or "",
        "edition": row["edition"] or "",
        "total": row["total"] or 0,
        "policy_id": row["policy_id"] or DEFAULT_POLICY,
        "source": row["source"] or "imported",
        "status": row["status"] or "draft",
        "source_file": row["source_file"] or "",
        "valid": bool(row["valid"]),
        "checks_summary": summary,
        "used_batches": _used_batches(conn, row["id"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _get_row(conn, rid: str):
    return conn.execute("SELECT * FROM rubrics WHERE id=?", (rid,)).fetchone()


def _validate_for(r: dict, source: str) -> dict:
    # 内置细则含未实现检查项，按设计走非严格；导入细则必须严格（白名单）。
    return vr.validate(r, strict_checks=(source != "builtin"))


def _load_doc(conn, rid: str):
    """返回 (row, rubric_dict, validation)。"""
    row = _get_row(conn, rid)
    if not row:
        raise RubricError(404, f"评分细则不存在：{rid}")
    p = yaml_path(rid, row["source"])
    r = _read_yaml(p)
    v = _validate_for(r, row["source"])
    return row, r, v


def detail(conn, rid: str) -> dict:
    row, r, v = _load_doc(conn, rid)
    meta = _summary_from_row(conn, row)
    review = r.get("review") or {}
    unmapped = review.get("unmapped_rules") if isinstance(review, dict) else []
    if not isinstance(unmapped, list):
        unmapped = []
    clean = []
    for it in unmapped:
        if isinstance(it, dict):
            clean.append({
                "indicator": _s(it.get("indicator")),
                "rule": _s(it.get("rule")),
                "reason": _s(it.get("reason")),
            })
    try:
        human_md = vr.render_markdown(r)
    except Exception:  # noqa: BLE001
        human_md = ""
    try:
        has_pdf = source_pdf_path(rid).is_file()
    except RubricError:
        has_pdf = False
    return {
        "meta": meta,
        "rubric": r,
        "validation": {"ok": bool(v["ok"]), "errors": list(v["errors"]),
                       "warnings": list(v["warnings"])},
        "unmapped_rules": clean,
        "available_checks": available_checks(r),
        "has_source_pdf": has_pdf,
        "human_markdown": human_md,
    }


def list_summaries(conn, status: str | None = None) -> list:
    sql = "SELECT * FROM rubrics"
    args = ()
    if status and status != "all":
        sql += " WHERE status=?"
        args = (status,)
    sql += (" ORDER BY CASE source WHEN 'builtin' THEN 0 ELSE 1 END,"
            " created_at DESC, id DESC")
    rows = conn.execute(sql, args).fetchall()
    return [_summary_from_row(conn, r) for r in rows]


# ── 内置细则登记（启动时幂等）───────────────────────────────────────────
def _compose_name(track: str, event: str, edition: str, doc_type: str, fallback: str) -> str:
    left = track or event or fallback
    right = " ".join(x for x in (edition, doc_type) if x)
    return " · ".join(x for x in (left, right) if x) or fallback


def sync_builtin(conn) -> int:
    """扫描 grader/rubrics/*.yaml，把未登记的内置细则登记为 active。已登记的保留其状态。"""
    added = 0
    d = paths.GRADER / "rubrics"
    if not d.is_dir():
        return 0
    for p in sorted(d.glob("*.yaml")):
        try:
            r = yaml.safe_load(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(r, dict):
            continue
        rid = _s(r.get("id")) or p.stem
        if not RID_RE.match(rid):
            continue
        v = _validate_for(r, "builtin")
        meta = _meta_from_doc(r, source_file=_s(r.get("source_doc")), fallback=rid, rid=rid)
        now = _now()
        exists = _get_row(conn, rid)
        summary = json.dumps(_checks_summary(r.get("checks") or []), ensure_ascii=False)
        if exists:
            # 只刷新内容相关字段；不改用户设过的状态（例如被停用）
            conn.execute(
                "UPDATE rubrics SET name=?, event=?, track=?, edition=?, total=?, policy_id=?,"
                " source_file=?, valid=?, checks_summary=?, updated_at=? WHERE id=?",
                (meta["name"], meta["event"], meta["track"], meta["edition"], meta["total"],
                 meta["policy_id"], meta["source_file"], 1 if v["ok"] else 0, summary,
                 now, rid))
        else:
            conn.execute(
                "INSERT INTO rubrics(id, name, event, track, edition, total, policy_id,"
                " source, status, source_file, valid, checks_summary, created_at, updated_at)"
                " VALUES(?,?,?,?,?,?,?,'builtin','active',?,?,?,?,?)",
                (rid, meta["name"], meta["event"], meta["track"], meta["edition"], meta["total"],
                 meta["policy_id"], meta["source_file"], 1 if v["ok"] else 0, summary,
                 now, now))
            added += 1
    return added


def _meta_from_doc(r: dict, source_file: str, fallback: str = "", rid: str = "") -> dict:
    event = _s(r.get("event"))
    track = _s(r.get("track"))
    edition = _s(r.get("edition"))
    doc_type = _s(r.get("doc_type")) or DEFAULT_DOC_TYPE
    # 细则 YAML 里写了 name 就用它（内置细则用「默认规则」这类固定显示名）；否则按赛道/年份拼
    explicit = _s(r.get("name"))
    return {
        "name": explicit or _compose_name(track, event, edition, doc_type, fallback or rid or "未命名细则"),
        "event": event, "track": track, "edition": edition,
        "total": _int(r.get("total"), 0) or 0,
        "policy_id": _s(r.get("policy_ref")) or DEFAULT_POLICY,
        "source_file": source_file,
    }


# ── 抽取：PDF → 文本/页面图 → 模型 → 细则字典 ────────────────────────────
def _open_pdf(pdf_bytes: bytes):
    import pymupdf
    try:
        return pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as e:  # noqa: BLE001
        raise RubricError(400, f"PDF 无法打开（可能已损坏）：{type(e).__name__}")


def _extract_doc(doc) -> dict:
    """抽出逐页文本；几乎没有文字层（扫描件）时才渲染页面图片走视觉。"""
    pages = []
    for page in doc:
        try:
            pages.append(page.get_text("text") or "")
        except Exception:  # noqa: BLE001
            pages.append("")
    n = doc.page_count
    total_chars = sum(len(t.strip()) for t in pages)
    if n and total_chars / n >= 80:
        text = "\n".join(f"[第{i + 1}页]\n{t.strip()}" for i, t in enumerate(pages))
        return {"mode": "text", "text": text, "images": [], "pages": n}
    images = []
    try:
        for page in doc:
            pix = page.get_pixmap(dpi=110)
            images.append(base64.b64encode(pix.tobytes("png")).decode())
    except Exception as e:  # noqa: BLE001
        raise RubricError(500, f"扫描件页面渲染失败：{type(e).__name__}: {e}")
    return {"mode": "vision", "text": "", "images": images, "pages": n}


def _system_prompt() -> str:
    whitelist = {}
    specs = check_reg.implemented_specs()
    for k, v in specs.items():
        whitelist[k] = {"desc": v.get("desc"), "params": v.get("params"),
                        "param_schema": v.get("param_schema")}
    wl = json.dumps(whitelist, ensure_ascii=False, indent=2)
    return f"""你是竞赛《技术报告》评分细则的结构化抽取器。输入是一份评分细则 PDF 的文本或页面图片。
你的唯一任务：把两级指标、档位区间、判据原文、可程序核验的检查项，抽成一个严格 JSON 对象。

只输出 JSON 对象本身，不要 markdown 代码块，不要任何解释文字。

JSON 结构：
{{
  "event": "赛事名称",
  "track": "赛道或赛区（原文没有就留空字符串）",
  "doc_type": "技术报告",
  "edition": "年份（字符串）",
  "total": 100,
  "structure": {{
    "bands": ["优","良","中","差"],
    "score_integer": true,
    "groups": [{{"code":"A","name":"技术方案","full":40,"members":["A1","A2"]}}],
    "indicators": [{{"code":"A1","group":"A","name":"指标名","full":12,
                    "bands":{{"优":[10,12],"良":[7,9],"中":[4,6],"差":[0,3]}}}}]
  }},
  "criteria": {{"A1": {{"优":"原文判据…","良":"…","中":"…","差":"…"}}}},
  "checks": [{{"id":"body_wordcount","type":"text_length","desc":"正文字数要求 ≥4000",
              "target":"body","op":">=","value":4000,"feeds":["D2"]}}],
  "review": {{"unmapped_rules":[{{"indicator":"D1","rule":"1 倍行间距",
              "reason":"暂无程序硬核验工具，由 AI 语义/视觉把握"}}]}}
}}

硬性规则（不满足会被程序校验拒绝）：
1. 一级指标 code 用原文编号；name 用原文名称；full 是满分。
2. 所有二级指标共用同一套档位名（structure.bands 列出的名字）。
3. 每个二级指标各档区间必须闭区间、连续、无空洞无重叠，完整覆盖 [0, full]；单点给分写成 [x, x]。
4. 一级 full 必须等于其 members 的 full 之和；total 必须等于全部一级 full 之和。
5. criteria 保留原文每档判据（跨页/断行合并成一句；不要改写、不要总结）；每个指标每个档位都不能为空。
6. checks 只允许下面白名单里的 type；只有原文出现可程序硬核验的客观条款才写 checks，不确定就不要写。
   每条 check 必须有唯一 id、type、desc、feeds（受该硬约束影响的指标 code 数组）和该 type 的必填参数。
7. 原文里有客观要求但不在白名单里（行距、英文文献篇数、图表编号、封面、标题中英双语等），
   严禁编造 check.type：把规则原文与所属指标写进 review.unmapped_rules，
   reason 写「暂无程序硬核验工具，由 AI 语义/视觉把握」或「暂无程序硬核验工具，由 AI 读文把握」。
8. 不要输出 evidence。
9. 数值一律 JSON 数字，不要带引号。
10. 跨页表格、合并单元格要合并成完整行；档位区间与判据一一对应，不要串行。

可用 checks 白名单（只有这些 type 能被程序执行）：
{wl}
"""


def _user_blocks(extracted: dict) -> list | str:
    """把文本或页面图片装成 user 消息的 content。"""
    instruction = "下面是评分细则 PDF 的逐页内容。请按系统提示抽成 JSON。"
    if extracted["mode"] == "text":
        return f"{instruction}\n\n{extracted['text']}"
    blocks = [{"type": "text", "text": instruction + "（以下为逐页扫描图像）"}]
    for i, b64 in enumerate(extracted["images"]):
        blocks.append({"type": "text", "text": f"[第{i + 1}页]"})
        blocks.append({"type": "image_url",
                       "image_url": {"url": "data:image/png;base64," + b64}})
    return blocks


def _chat(messages, max_tokens: int = MODEL_MAX_TOKENS, timeout: int = MODEL_TIMEOUT) -> dict:
    """调 DeepSeek（复用 grader/.env 的 DEEPSEEK_* 配置）。"""
    cfg = core_config.load_env()
    key = _s(cfg.get("DEEPSEEK_API_KEY"))
    if not key:
        raise RubricError(500, "未配置 DEEPSEEK_API_KEY，无法调用模型解析细则")
    base = (_s(cfg.get("DEEPSEEK_BASE_URL")) or "https://api.deepseek.com").rstrip("/")
    model = _s(cfg.get("DEEPSEEK_MODEL")) or "deepseek-flash"
    payload = {"model": model, "messages": messages, "temperature": 0.2,
               "max_tokens": max_tokens}
    req = urllib.request.Request(
        base + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST")
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.load(resp)
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "ignore")[:300]
        except Exception:  # noqa: BLE001
            pass
        raise RubricError(500, f"解析调用模型失败：HTTP {e.code} {detail}")
    except Exception as e:  # noqa: BLE001
        raise RubricError(500, f"解析调用模型失败：{type(e).__name__}: {e}")
    msg = ((data.get("choices") or [{}])[0].get("message") or {})
    return {"content": msg.get("content") or "", "usage": data.get("usage") or {},
            "elapsed_s": round(time.time() - t0, 2), "model": model}


def _parse_json(text: str):
    t = (text or "").strip()
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z]*\s*", "", t)
        t = re.sub(r"\s*```$", "", t)
    try:
        return json.loads(t)
    except Exception:  # noqa: BLE001
        pass
    i, j = t.find("{"), t.rfind("}")
    if i >= 0 and j > i:
        try:
            return json.loads(t[i:j + 1])
        except Exception:  # noqa: BLE001
            pass
    raise ValueError("模型输出不是合法 JSON")


def _normalize(parsed: dict, rid: str, meta: dict, source_file: str) -> dict:
    """把模型输出规整成可校验的细则字典（类型/必填/元信息在此落定）。"""
    if not isinstance(parsed, dict):
        raise ValueError("模型输出不是 JSON 对象")

    st = parsed.get("structure")
    st = st if isinstance(st, dict) else {}
    bands = [str(b) for b in (st.get("bands") or [])]
    groups = []
    for g in st.get("groups") or []:
        if not isinstance(g, dict):
            continue
        groups.append({
            "code": _s(g.get("code")),
            "name": _s(g.get("name")),
            "full": _int(g.get("full"), 0),
            "members": [str(x) for x in (g.get("members") or [])],
        })
    indicators = []
    for ind in st.get("indicators") or []:
        if not isinstance(ind, dict):
            continue
        raw_bands = ind.get("bands") if isinstance(ind.get("bands"), dict) else {}
        fixed_bands = {}
        for b in bands or list(raw_bands.keys()):
            if b in raw_bands:
                fixed_bands[b] = _range(raw_bands[b])
        indicators.append({
            "code": _s(ind.get("code")),
            "group": _s(ind.get("group")),
            "name": _s(ind.get("name")),
            "full": _int(ind.get("full"), 0),
            "bands": fixed_bands,
        })

    # 缺 members 的一级指标：按 indicator.group 反推（宽容一点，少一轮重试）
    by_group = {}
    for ind in indicators:
        by_group.setdefault(ind["group"], []).append(ind["code"])
    for g in groups:
        if not g["members"]:
            g["members"] = by_group.get(g["code"], [])
    # 缺 group 的指标：按 members 反查
    code2group = {}
    for g in groups:
        for m in g["members"]:
            code2group[m] = g["code"]
    for ind in indicators:
        if not ind["group"]:
            ind["group"] = code2group.get(ind["code"], "")

    # criteria 档位键名规整
    criteria = {}
    raw_crit = parsed.get("criteria") if isinstance(parsed.get("criteria"), dict) else {}
    for code, c in raw_crit.items():
        if not isinstance(c, dict):
            continue
        row = {}
        for b, txt in c.items():
            row[str(b)] = _s(txt)
        criteria[str(code)] = row

    checks = []
    for i, ck in enumerate(parsed.get("checks") or []):
        if not isinstance(ck, dict):
            continue
        c = dict(ck)
        if not _s(c.get("id")):
            c["id"] = f"check_{i + 1}"
        if "feeds" in c and not isinstance(c["feeds"], list):
            c["feeds"] = [c["feeds"]] if c["feeds"] else []
        checks.append(c)

    review = parsed.get("review") if isinstance(parsed.get("review"), dict) else {}
    unmapped = review.get("unmapped_rules") or []
    unmapped_clean = []
    for it in unmapped:
        if isinstance(it, dict):
            unmapped_clean.append({
                "indicator": _s(it.get("indicator")),
                "rule": _s(it.get("rule")),
                "reason": _s(it.get("reason")) or "暂无程序硬核验工具，由 AI 语义/视觉把握",
            })

    event = meta.get("event") or _s(parsed.get("event"))
    track = meta.get("track") or _s(parsed.get("track"))
    edition = meta.get("edition") or _s(parsed.get("edition"))
    doc_type = _s(parsed.get("doc_type")) or DEFAULT_DOC_TYPE

    r = {
        "schema_version": 1,
        "id": rid,
        "event": event,
        "track": track,
        "doc_type": doc_type,
        "edition": edition,
        "source_doc": source_file,
        "total": _int(parsed.get("total"), 0) or 0,
        "policy_ref": _s(parsed.get("policy_ref")) or DEFAULT_POLICY,
        "immutable": False,
        "created_at": _today(),
        "structure": {
            "bands": bands,
            "score_integer": bool(st.get("score_integer", True)),
            "groups": groups,
            "indicators": indicators,
        },
        "criteria": criteria,
        "checks": checks,
        "review": {"unmapped_rules": unmapped_clean},
    }
    return r


def _feedback_messages(base_messages, parsed_text: str, errors: list) -> list:
    msgs = list(base_messages)
    msgs.append({"role": "assistant", "content": parsed_text[:6000]})
    lines = "\n".join(f"- {e}" for e in errors[:25])
    msgs.append({"role": "user", "content":
                 "上一版没有通过程序校验，错误如下：\n" + lines +
                 "\n\n请逐条修正后，重新输出**完整的** JSON 对象（不要代码块、不要解释）。"})
    return msgs


def import_pdf(conn, pdf_bytes: bytes, filename: str, meta: dict | None = None,
               chat=None) -> dict:
    """导入一份细则 PDF → 生成 draft 并返回 RubricDetail。

    chat: 可注入（测试用），签名同 _chat(messages, max_tokens=...)->dict{content,...}。
    """
    meta = {k: _s((meta or {}).get(k)) for k in ("name", "event", "track", "edition")}
    if not pdf_bytes:
        raise RubricError(400, "请选择评分细则 PDF")
    if not str(filename).lower().endswith(".pdf"):
        raise RubricError(400, "只支持 PDF 文件")
    if len(pdf_bytes) > MAX_PDF_BYTES:
        raise RubricError(413, "评分细则 PDF 不能超过 20 MB")
    if pdf_bytes[:5] != b"%PDF-":
        raise RubricError(400, "文件内容不是有效的 PDF")

    doc = _open_pdf(pdf_bytes)
    try:
        pages = doc.page_count
        if pages < 1:
            raise RubricError(400, "PDF 没有页面")
        if pages > MAX_PAGES:
            raise RubricError(413, f"评分细则 PDF 不能超过 {MAX_PAGES} 页（本文件 {pages} 页）")
        extracted = _extract_doc(doc)
    finally:
        try:
            doc.close()
        except Exception:  # noqa: BLE001
            pass

    chat = chat or _chat
    rid = next_id(conn)
    t0 = time.time()
    base_messages = [
        {"role": "system", "content": _system_prompt()},
        {"role": "user", "content": _user_blocks(extracted)},
    ]

    last_raw, last_errors, usage_total = "", [], {}
    r = None
    attempts = 0
    messages = base_messages
    for attempt in range(1, MAX_ATTEMPTS + 1):
        attempts = attempt
        try:
            res = chat(messages)
        except RubricError:
            raise
        except Exception as e:  # noqa: BLE001
            raise RubricError(500, f"解析调用模型失败：{type(e).__name__}: {e}")
        raw = _s(res.get("content") if isinstance(res, dict) else "")
        for k, v in ((res.get("usage") or {}) if isinstance(res, dict) else {}).items():
            if isinstance(v, (int, float)):
                usage_total[k] = usage_total.get(k, 0) + v
        last_raw = raw
        try:
            parsed = _parse_json(raw)
            r = _normalize(parsed, rid, meta, Path(filename).name)
            v = vr.validate(r, strict_checks=True)
            last_errors = list(v["errors"])
            if v["ok"]:
                break
        except Exception as e:  # noqa: BLE001
            last_errors = [f"输出解析失败：{type(e).__name__}: {e}"]
            r = None
        if attempt < MAX_ATTEMPTS:
            messages = _feedback_messages(base_messages, last_raw, last_errors)

    if r is None:
        # 连 JSON 都解析不出来：也落成一份「不可用草案」，让人看到问题而不是丢进黑洞
        r = _normalize({}, rid, meta, Path(filename).name)
    validation = vr.validate(r, strict_checks=True)

    d = dir_of(rid)
    d.mkdir(parents=True, exist_ok=True)
    source_pdf_path(rid).write_bytes(pdf_bytes)
    _write_yaml(d / "rubric.yaml", r)
    _write_json(d / "validation.json", validation)
    _write_json(d / "import_trace.json", {
        "rubric_id": rid,
        "source_file": Path(filename).name,
        "mode": extracted["mode"],
        "pages": extracted["pages"],
        "attempts": attempts,
        "errors_last": last_errors,
        "model": (res.get("model") if attempts and isinstance(res, dict) else None),
        "usage": usage_total,
        "elapsed_s": round(time.time() - t0, 1),
        "created_at": _now(),
    })

    meta_info = _meta_from_doc(r, source_file=Path(filename).name, fallback=Path(filename).stem,
                               rid=rid)
    if meta["name"]:
        meta_info["name"] = meta["name"]
    now = _now()
    summary = json.dumps(_checks_summary(r.get("checks") or []), ensure_ascii=False)
    conn.execute(
        "INSERT INTO rubrics(id, name, event, track, edition, total, policy_id, source,"
        " status, source_file, valid, checks_summary, created_at, updated_at)"
        " VALUES(?,?,?,?,?,?,?,'imported','draft',?,?,?,?,?)",
        (rid, meta_info["name"], meta_info["event"], meta_info["track"], meta_info["edition"],
         meta_info["total"], meta_info["policy_id"], Path(filename).name,
         1 if validation["ok"] else 0, summary, now, now))
    return detail(conn, rid)


# ── 状态机 ──────────────────────────────────────────────────────────────
def update_draft(conn, rid: str, patch: dict) -> dict:
    row = _get_row(conn, rid)
    if not row:
        raise RubricError(404, f"评分细则不存在：{rid}")
    if row["status"] != "draft":
        raise RubricError(400, "只有「待确认」状态的细则可以修改；已启用/已停用的细则不可改")
    r = _read_yaml(yaml_path(rid, row["source"]))

    if isinstance(patch, dict):
        for k in ("event", "track", "edition"):
            if k in patch and patch[k] is not None:
                r[k] = _s(patch[k])
        if "total" in patch and patch["total"] is not None:
            r["total"] = _int(patch["total"], r.get("total")) or r.get("total")
        if "structure" in patch and isinstance(patch["structure"], dict):
            r["structure"] = patch["structure"]
        if "criteria" in patch and isinstance(patch["criteria"], dict):
            r["criteria"] = patch["criteria"]
        if "checks" in patch and isinstance(patch["checks"], list):
            r["checks"] = patch["checks"]

    # 用与导入相同的规整逻辑，把前端传回的数值/区间/缺省键统一
    norm = _normalize({**r, "structure": r.get("structure"), "criteria": r.get("criteria"),
                       "checks": r.get("checks"), "review": r.get("review")},
                      rid, {"event": "", "track": "", "edition": ""}, row["source_file"] or "")
    # 保留原 id / 元信息 / immutable 等
    for k in ("id", "schema_version", "event", "track", "edition", "doc_type", "source_doc",
              "policy_ref", "immutable", "created_at"):
        norm[k] = r.get(k, norm.get(k))
    r = norm
    r["immutable"] = False

    validation = vr.validate(r, strict_checks=(row["source"] != "builtin"))
    _write_yaml(yaml_path(rid, row["source"]), r)
    _write_json(dir_of(rid) / "validation.json", validation)

    meta = _meta_from_doc(r, source_file=row["source_file"] or "", fallback=rid, rid=rid)
    name = _s(patch.get("name")) if isinstance(patch, dict) and patch.get("name") else meta["name"]
    summary = json.dumps(_checks_summary(r.get("checks") or []), ensure_ascii=False)
    conn.execute(
        "UPDATE rubrics SET name=?, event=?, track=?, edition=?, total=?, valid=?,"
        " checks_summary=?, updated_at=? WHERE id=?",
        (name, meta["event"], meta["track"], meta["edition"], meta["total"],
         1 if validation["ok"] else 0, summary, _now(), rid))
    return detail(conn, rid)


def confirm(conn, rid: str) -> dict:
    row, r, v = _load_doc(conn, rid)
    if row["status"] != "draft":
        raise RubricError(400, "只有「待确认」状态的草案可以确认入库")
    if not v["ok"]:
        raise RubricError(400, "校验未通过，不能入库：" + "；".join(v["errors"][:8]) +
                          (f" 等共 {len(v['errors'])} 项" if len(v["errors"]) > 8 else ""))
    r["immutable"] = True
    _write_yaml(yaml_path(rid, row["source"]), r)
    _write_json(dir_of(rid) / "validation.json", v)
    summary = json.dumps(_checks_summary(r.get("checks") or []), ensure_ascii=False)
    conn.execute("UPDATE rubrics SET status='active', valid=1, checks_summary=?,"
                 " updated_at=? WHERE id=?", (summary, _now(), rid))
    return detail(conn, rid)


def set_archived(conn, rid: str, archived: bool) -> dict:
    row = _get_row(conn, rid)
    if not row:
        raise RubricError(404, f"评分细则不存在：{rid}")
    if row["status"] == "draft":
        raise RubricError(400, "草案不能停用：请先确认入库，或直接删除")
    target = "archived" if archived else "active"
    if row["status"] == target:
        return _summary_from_row(conn, row)
    if target == "active":
        r = _read_yaml(yaml_path(rid, row["source"]))
        v = _validate_for(r, row["source"])
        if not v["ok"]:
            raise RubricError(400, "校验未通过，不能恢复启用：" + "；".join(v["errors"][:6]))
    conn.execute("UPDATE rubrics SET status=?, updated_at=? WHERE id=?",
                 (target, _now(), rid))
    return _summary_from_row(conn, _get_row(conn, rid))


def delete(conn, rid: str) -> dict:
    row = _get_row(conn, rid)
    if not row:
        raise RubricError(404, f"评分细则不存在：{rid}")
    if row["source"] == "builtin":
        raise RubricError(400, "内置细则不可删除")
    used = _used_batches(conn, rid)
    if used > 0:
        raise RubricError(400, f"已被 {used} 个批次引用，只能停用不能删除")
    conn.execute("DELETE FROM rubrics WHERE id=?", (rid,))
    try:
        d = dir_of(rid)
        if d.is_dir():
            shutil.rmtree(d)
    except RubricError:
        pass
    except OSError:
        pass
    return {"ok": True, "deleted": rid}


def ensure_registered(conn, rid: str):
    """取一行；内置细则若尚未登记（例如启动钩子没跑），就地补登记。"""
    row = _get_row(conn, rid)
    if row:
        return row
    if rid in _builtin_ids():
        try:
            sync_builtin(conn)
        except Exception:  # noqa: BLE001
            pass
        row = _get_row(conn, rid)
    return row


def require_active(conn, rid: str):
    rid = _s(rid) or "intl-2026-r1"
    row = ensure_registered(conn, rid)
    if not row:
        raise RubricError(400, f"评分细则 {rid} 不存在")
    if row["status"] != "active":
        raise RubricError(400, f"评分细则 {rid} 当前状态为 {row['status']}，只有「已启用」的细则可以用于批次")
    return row
