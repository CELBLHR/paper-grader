# -*- coding: utf-8 -*-
"""识别层：在「文件清单」上判定每队的主报告，并与主办方名单对账。

和旧版 `detect_reports.py` 的区别：**它吃目录，我们吃清单**。
这样才能在不落地解压的前提下完成识别（5–6 GB 的包只读中央目录）。

判据是**可配置的权重表**，不是 if-else 迷宫：
  文件名关键词加减分 + 类型加减分 + 目录深度惩罚。
识别结果必须带「为什么选它」，因为最终要进《识别报告》给人看。
"""

import re
from pathlib import Path

# 队号：C001 / A023 这种
CODE_RE = re.compile(r"^([A-Ea-e])(\d{3})")

# 文件名关键词权重（正向）
POSITIVE = [
    (r"技术报告", 50),
    (r"技术说明书|说明书", 30),
    (r"研究报告|逆向研究", 28),
    (r"技术文件", 26),
    (r"报告", 18),
    (r"作品|正文", 10),
]
# 文件名关键词权重（负向）——这些是"夹杂项"
NEGATIVE = [
    (r"附件", -25),
    (r"仿真", -30),
    (r"检测", -25),
    (r"ppt|演示文稿|答辩", -60),
    (r"展示材料|宣传", -50),
    (r"软著|专利|受理通知书|证书|证明|声明|诚信", -45),
    (r"模板", -15),
    (r"封面", -20),
    (r"申报书|报名表", -40),
]
# 扩展名权重
EXT_SCORE = {".pdf": 20, ".docx": 12, ".doc": -10}


def parse_code(path: str):
    """从 zip 内路径里找出队号（匹配任一目录段）。"""
    for seg in path.replace("\\", "/").split("/")[:-1]:
        m = CODE_RE.match(seg)
        if m:
            return (m.group(1) + m.group(2)).upper(), seg
    return None, None


def score_entry(entry: dict):
    """给单个候选文件打分，返回 (分数, 理由列表)。"""
    name = entry["name"]
    score, reasons = 0, []
    for pat, w in POSITIVE:
        if re.search(pat, name, re.I):
            score += w
            reasons.append(f"文件名含「{pat}」{w:+d}")
    for pat, w in NEGATIVE:
        if re.search(pat, name, re.I):
            score += w
            reasons.append(f"文件名含「{pat}」{w:+d}")
    ext = entry["ext"].lower()
    score += EXT_SCORE.get(ext, -60)
    reasons.append(f"类型 {ext or '无'} {EXT_SCORE.get(ext, -60):+d}")
    depth = len(entry["path"].replace("\\", "/").split("/"))
    if depth > 4:
        score -= (depth - 4) * 3
        reasons.append(f"目录过深（{depth} 层）")
    if entry["size"] < 10 * 1024:
        score -= 20
        reasons.append("文件过小（<10KB）")
    return score, reasons


def identify(scan: dict, roster: list | None = None) -> dict:
    """对一份摄取结果做识别，返回每队选定项 + 对账 + 待人工清单。"""
    teams = {}
    for e in scan["entries"]:
        if not e["is_report_type"]:
            continue
        code, seg = parse_code(e["path"])
        key = code or f"??-{e['path'].split('/')[0]}"
        teams.setdefault(key, {"code": code, "dir": seg, "candidates": []})
        s, reasons = score_entry(e)
        teams[key]["candidates"].append({**e, "score": s, "reasons": reasons})

    picked, low, empty = [], [], []
    for key, t in sorted(teams.items()):
        cands = sorted(t["candidates"], key=lambda x: -x["score"])
        if not cands:
            empty.append({**t, "code": t["code"] or key})
            continue
        top = cands[0]
        second = cands[1] if len(cands) > 1 else None
        margin = top["score"] - second["score"] if second else top["score"]
        if margin >= 20 and top["score"] >= 40:
            conf = "high"
        elif margin >= 8:
            conf = "medium"
        else:
            conf = "low"
        row = {
            "code": t["code"] or key,
            "dir": t["dir"],
            "chosen": top["path"],
            "chosen_name": top["name"],
            "ext": top["ext"],
            "size": top["size"],
            "score": top["score"],
            "confidence": conf,
            "reason": "；".join(top["reasons"]),
            "candidates": [{"path": c["path"], "name": c["name"],
                            "score": c["score"]} for c in cands],
            "n_candidates": len(cands),
        }
        picked.append(row)
        if conf != "high":
            low.append(row)

    reconcile = reconcile_with_roster(picked, roster)
    return {
        "teams": picked,
        "low_confidence": [r["code"] for r in low],
        "no_candidate": empty,
        "reconcile": reconcile,
        "stats": {
            "teams_identified": len(picked),
            "high": sum(1 for r in picked if r["confidence"] == "high"),
            "medium": sum(1 for r in picked if r["confidence"] == "medium"),
            "low": sum(1 for r in picked if r["confidence"] == "low"),
            "need_convert": sum(1 for r in picked if r["ext"] in (".docx", ".doc")),
        },
    }


# ── 名单与对账 ──────────────────────────────────────────────────────────
ROSTER_KEYS = {
    "code": ("队号", "编号", "code", "team"),
    "school": ("学校", "单位", "参赛单位", "school", "院校"),
    "group": ("组别", "分组", "赛道", "group", "组"),
}


def load_roster(path) -> list:
    """读名单（csv / xlsx）。表头宽松匹配，返回 [{code, school, group}]。"""
    p = Path(path)
    rows = []
    if p.suffix.lower() == ".csv":
        import csv
        with p.open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
    elif p.suffix.lower() in (".xlsx", ".xlsm"):
        import openpyxl
        wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
        ws = wb.active
        it = ws.iter_rows(values_only=True)
        header = [str(c or "").strip() for c in next(it)]
        rows = [dict(zip(header, r)) for r in it if any(r)]
        wb.close()
    else:
        raise ValueError(f"不支持的名单格式：{p.suffix}（用 csv 或 xlsx）")

    def pick(row, kind):
        for k in ROSTER_KEYS[kind]:
            for actual in row:
                if actual and k.lower() in str(actual).lower():
                    return str(row[actual] or "").strip()
        return ""

    out = []
    for r in rows:
        code = pick(r, "code").upper()
        if not code:
            continue
        out.append({"code": code, "school": pick(r, "school"), "group": pick(r, "group")})
    return out


def reconcile_with_roster(picked: list, roster: list | None) -> dict:
    """与名单逐行核对：缺失（名单有、包里没找到）与多余（包里有、名单没）。"""
    if not roster:
        return {"provided": False,
                "note": "未提供名单，无法发现「漏队」；请务必让主办方提供队号名单"}
    roster_codes = [r["code"] for r in roster]
    found = {p["code"] for p in picked}
    missing = [c for c in roster_codes if c not in found]
    extra = sorted(c for c in found if c not in set(roster_codes))
    return {
        "provided": True,
        "roster_count": len(roster_codes),
        "identified_count": len(found),
        "missing": missing,
        "extra": extra,
        "ok": not missing and not extra,
    }


def summary_text(res: dict, scan: dict) -> str:
    s = res["stats"]
    rc = res["reconcile"]
    lines = [
        f"包：{scan['zip']}（{scan['size_mb']} MB，{scan['total_entries']} 个文件）",
        f"识别：{s['teams_identified']} 队｜高置信 {s['high']}｜中 {s['medium']}｜低 {s['low']}"
        f"｜需转换 {s['need_convert']}",
    ]
    if rc.get("provided"):
        lines.append(f"对账：名单 {rc['roster_count']} 队｜识别 {rc['identified_count']} 队"
                     f"｜缺失 {len(rc['missing'])}｜多余 {len(rc['extra'])}"
                     f"｜{'通过' if rc['ok'] else '不通过'}")
        if rc["missing"]:
            lines.append("  缺失：" + "、".join(rc["missing"][:20]))
        if rc["extra"]:
            lines.append("  多余：" + "、".join(rc["extra"][:20]))
    else:
        lines.append("对账：⚠ " + rc["note"])
    if res["no_candidate"]:
        lines.append(f"⚠ 无候选报告：{len(res['no_candidate'])} 队")
    return "\n".join(lines)
