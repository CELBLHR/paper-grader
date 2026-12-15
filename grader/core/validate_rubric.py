#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校验一份 rubric.yaml 是否自洽，并可渲染成人读版。

用法：
    python validate_rubric.py rubrics/intl-2026-r1.yaml
    python validate_rubric.py rubrics/intl-2026-r1.yaml --render out.md
    python validate_rubric.py rubrics/intl-2026-r1.yaml --policies policies
    python validate_rubric.py rubrics/intl-2026-r1.yaml --strict-checks

规则（任一不过即退出码 1，绝不允许进正式批次）：
  S  结构必填字段齐全
  G  一级指标 full == 其下属二级指标 full 之和
  T  全部一级指标 full 之和 == total
  B  每个二级指标的档位名与 structure.bands 完全一致
  C  档位区间完整覆盖 [0, full]、互不重叠、无空洞（支持 lo == hi）
  R  criteria 覆盖全部指标 × 全部档位，且描述非空
  F  checks[].feeds 与 evidence 的键都必须指向已存在的指标
  K  evidence[].kind 必须是 core / secondary
  P  policy_ref 对应的 policy 文件存在且 id 一致

strict_checks=True（用于新导入的细则）：
  checks 的 type 必须在 check_registry 的 implemented 白名单内，
  未实现类型或缺必填参数直接判 error。
strict_checks=False（历史内置细则 intl-2026-r1）：
  已登记但未实现的 type 仅记 warning，运行期自动忽略未实现项。

库接口（纯函数，无全局可变状态，不调用 sys.exit）：
  validate(r, policies_dir=None, strict_checks=False) -> {"ok", "errors", "warnings"}
  render_markdown(r) -> str
"""
import sys
from pathlib import Path

try:
    import yaml
except ImportError:
    raise SystemExit("需要 pyyaml: pip install pyyaml")

sys.path.insert(0, str(Path(__file__).resolve().parent))
for _d in ("agent", "core", "single", "experiments"):
    _p = Path(__file__).resolve().parent.parent / _d
    if _p.exists():
        sys.path.insert(0, str(_p))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "config"))
import paths  # noqa: E402

from check_registry import SPEC, required_params, default_required  # noqa: E402


def load(path: Path):
    with Path(path).open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def _impl_whitelist():
    return {k for k, v in SPEC.items() if v.get("implemented") is True}


def validate(r: dict, policies_dir=None, strict_checks: bool = False) -> dict:
    """纯函数校验细则字典。返回 {"ok": bool, "errors": list[str], "warnings": list[str]}。"""
    errors = []
    warnings = []

    def bad(msg):
        errors.append(msg)

    def warn(msg):
        warnings.append(msg)

    def done():
        return {"ok": not errors, "errors": errors, "warnings": warnings}

    if not isinstance(r, dict):
        bad("细则内容必须是 YAML 对象")
        return done()

    # ---------- S 结构 ----------
    for k in ("id", "total", "structure", "criteria"):
        if k not in r or r[k] is None:
            bad(f"缺少必填字段 {k}")
    if errors:
        return done()

    st = r["structure"] or {}
    inds = st.get("indicators") or []
    groups = st.get("groups") or []
    band_names = st.get("bands") or []
    if not inds:
        bad("structure.indicators 为空")
        return done()
    if not band_names:
        bad("structure.bands 为空")
        return done()

    ind_by_code = {i["code"]: i for i in inds}
    if len(ind_by_code) != len(inds):
        bad("indicators 中存在重复 code")

    # ---------- G / T 加和 ----------
    for it in inds:
        if it.get("group") not in {g["code"] for g in groups}:
            bad(f"{it['code']} 的 group={it.get('group')} 不存在")
    gsum = 0
    for g in groups:
        memsum = sum(ind_by_code[m]["full"] for m in g["members"] if m in ind_by_code)
        miss = [m for m in g["members"] if m not in ind_by_code]
        if miss:
            bad(f"{g['code']} 的 members 有未定义指标: {miss}")
        if memsum != g.get("full"):
            bad(f"{g['code']} {g['name']}: 下级加和 {memsum} != full {g.get('full')}")
        gsum += g.get("full") or 0
    if gsum != r["total"]:
        bad(f"一级指标合计 {gsum} != total {r['total']}")

    # ---------- B 档位名 ----------
    for it in inds:
        got = list((it.get("bands") or {}).keys())
        if set(got) != set(band_names):
            bad(f"{it['code']} 档位名 {got} 与 structure.bands {band_names} 不一致")

    # ---------- C 区间覆盖 ----------
    for it in inds:
        code, full = it["code"], it["full"]
        spans = []
        for b in band_names:
            rng = (it.get("bands") or {}).get(b)
            if not (isinstance(rng, list) and len(rng) == 2):
                bad(f"{code}.{b} 区间格式错误: {rng!r}")
                continue
            lo, hi = rng
            if lo > hi:
                bad(f"{code}.{b} 区间下界 {lo} > 上界 {hi}")
            if lo < 0 or hi > full:
                bad(f"{code}.{b} 区间 [{lo},{hi}] 越出 [0,{full}]")
            spans.append((lo, hi, b))
        spans.sort()
        cursor = 0
        for lo, hi, b in spans:
            if lo > cursor:
                bad(f"{code} 区间空洞: [{cursor},{lo - 1}] 无人认领（{b} 从 {lo} 起）")
            elif lo < cursor:
                bad(f"{code} 区间重叠: {b} 的 [{lo},{hi}] 与前面重叠（cursor={cursor}）")
            cursor = max(cursor, hi + 1)
        if cursor != full + 1 and spans:
            bad(f"{code} 未覆盖到满分: 最高只到 {cursor - 1}，full={full}")

    # ---------- R criteria ----------
    crit = r.get("criteria") or {}
    for it in inds:
        code = it["code"]
        c = crit.get(code)
        if not isinstance(c, dict):
            bad(f"缺少 {code} 的 criteria")
            continue
        for b in band_names:
            txt = (c.get(b) or "").strip() if isinstance(c.get(b), str) else ""
            if not txt:
                bad(f"{code}.{b} 判据为空")
        extra = set(c) - set(band_names)
        if extra:
            warn(f"{code} 有未知档位键: {sorted(extra)}")
    extra_codes = set(crit) - set(ind_by_code)
    if extra_codes:
        warn(f"criteria 里有未定义的指标: {sorted(extra_codes)}")

    # ---------- F/K checks 与 evidence ----------
    checks = r.get("checks") or []
    evi = r.get("evidence") or {}
    whitelist = _impl_whitelist()
    bad_type, not_impl, bad_param, bad_req, bad_feed, dead = [], [], [], [], [], []
    for ck in checks:
        cid, ctype = ck.get("id"), ck.get("type")
        if not SPEC.get(ctype):
            bad_type.append((cid, ctype))
        else:
            if ctype not in whitelist:
                not_impl.append((cid, ctype))
            miss = [p for p in required_params(ctype) if p not in ck]
            if miss:
                bad_param.append((cid, ctype, miss))
        if "required" in ck and not isinstance(ck["required"], bool):
            bad_req.append((cid, ck["required"]))
        feeds = ck.get("feeds") or []
        if not feeds:
            dead.append(cid)
        for f in feeds:
            if f not in ind_by_code:
                bad_feed.append((cid, f))

    for cid, ctype in bad_type:
        bad(f"check {cid} 的类型 {ctype!r} 未在检查器注册表登记（程序不会算）")
    for cid, ctype in not_impl:
        if strict_checks:
            bad(f"check {cid} 的类型 {ctype!r} 不在已实现白名单内（导入细则不允许）")
        else:
            warn(f"check {cid} 的类型 {ctype!r} 尚未实现，运行期将自动忽略")
    for cid, ctype, miss in bad_param:
        bad(f"check {cid}（{ctype}）缺少必填参数 {miss}")
    for cid, v in bad_req:
        bad(f"check {cid} 的 required={v!r} 不是布尔值")
    for cid, f in bad_feed:
        bad(f"check {cid} 的 feeds 指向不存在的指标 {f}")
    for cid in dead:
        warn(f"死检查：{cid} 没有 feeds，算了也没人用")

    for code, items in (evi or {}).items():
        if code not in ind_by_code:
            bad(f"evidence 的键 {code} 不是已定义指标")
            continue
        for item in items or []:
            if not isinstance(item, dict) or item.get("kind") not in ("core", "secondary"):
                bad(f"evidence {code}.{item.get('item') if isinstance(item, dict) else item} 的 kind 非法")

    # ---------- P policy ----------
    if policies_dir is None:
        policies_dir = getattr(paths, "GRADER", None)
        policies_dir = Path(policies_dir) / "policies" if policies_dir else None
    pref = r.get("policy_ref")
    if not pref:
        warn("未指定 policy_ref")
    elif policies_dir is not None:
        pf = Path(policies_dir) / f"{pref}.yaml"
        if pf.exists():
            pol = load(pf)
            if not isinstance(pol, dict) or pol.get("id") != pref:
                bad(f"policy 文件 id={pol.get('id') if isinstance(pol, dict) else pol} "
                    f"与 policy_ref={pref} 不一致")
        else:
            bad(f"policy 文件缺失: {pf}")

    return done()


def render_markdown(r: dict) -> str:
    """返回人读版 Markdown 字符串（供确认页展示）。"""
    st = r["structure"]
    bands = st["bands"]
    inds = {i["code"]: i for i in st["indicators"]}
    lines = [
        f"# {r.get('track', '')}《{r.get('doc_type', '')}》评分细则（机器版渲染）",
        "",
        f"- 细则 ID：`{r['id']}`　届次：{r.get('edition', '')}　总分：{r['total']}",
        f"- 判分框架：`{r.get('policy_ref', '')}`",
        f"- 原始文档：`{r.get('source_doc', '')}`",
        "",
        "## 评分总览",
        "",
        "| 一级指标 | 分值 | 二级指标 |",
        "| --- | ---: | --- |",
    ]
    for g in st["groups"]:
        mem = "；".join(f"{m} {inds[m]['name']}（{inds[m]['full']}）" for m in g["members"])
        lines.append(f"| {g['code']} {g['name']} | {g['full']} | {mem} |")
    lines.append(f"| **总分** | **{r['total']}** | |")
    for g in st["groups"]:
        for m in g["members"]:
            it = inds[m]
            lines += [
                "",
                f"### {m} {it['name']}（{it['full']} 分）",
                "",
                "| 档位 | 得分范围 | 评分细则 |",
                "| --- | ---: | --- |",
            ]
            for b in bands:
                lo, hi = it["bands"][b]
                rng = f"{lo}-{hi}" if lo != hi else f"{lo}"
                desc = " ".join((r["criteria"][m][b] or "").split())
                lines.append(f"| {b} | {rng} | {desc} |")
    checks = r.get("checks") or []
    if checks:
        lines += ["", "## 程序预核事实项（checks）", "", "| 编号 | 说明 | 影响指标 |", "| --- | --- | --- |"]
        for ck in checks:
            lines.append(f"| `{ck['id']}` | {ck.get('desc', '')} | {', '.join(ck.get('feeds') or [])} |")
    evi = r.get("evidence") or {}
    if evi:
        lines += ["", "## 需视觉核验的证据项（evidence）", "", "| 指标 | 证据 | 缺失后果 | 说明 |", "| --- | --- | --- | --- |"]
        for code, items in evi.items():
            for it in items or []:
                kind = "降档" if it["kind"] == "core" else "档内扣分"
                lines.append(f"| {code} | {it['item']} | {kind} | {it.get('hint', '')} |")
    rev = r.get("review") or {}
    if rev.get("known_ambiguities"):
        lines += ["", "## 口径注记（给人看）", ""]
        lines += [f"- {x}" for x in rev["known_ambiguities"]]
    return "\n".join(lines) + "\n"


def render(r, out: Path):
    text = render_markdown(r)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(text, encoding="utf-8")
    print(f"\n[RENDER] 人读版已写出: {out}  ({len(text.splitlines())} 行)")


def main(argv=None):
    argv = list(sys.argv if argv is None else argv)
    if len(argv) < 2:
        raise SystemExit(__doc__)
    rpath = Path(argv[1])
    if not rpath.exists():
        raise SystemExit(f"文件不存在: {rpath}")
    render_to = None
    policies_dir = Path(argv[1]).parent.parent / "policies"
    strict_checks = "--strict-checks" in argv
    if "--render" in argv:
        render_to = Path(argv[argv.index("--render") + 1])
    if "--policies" in argv:
        policies_dir = Path(argv[argv.index("--policies") + 1])

    r = load(rpath)
    print(f"校验 {rpath.name}  (id={r.get('id') if isinstance(r, dict) else None})")
    res = validate(r, policies_dir=policies_dir, strict_checks=strict_checks)
    for w in res["warnings"]:
        print(f"[WARN] {w}")
    for e in res["errors"]:
        print(f"[FAIL] {e}")
    print("\n" + "=" * 56)
    if res["errors"]:
        print(f"结论：不通过 —— {len(res['errors'])} 处错误，{len(res['warnings'])} 处警告")
        print("这份细则不能用于正式批次。")
        rc = 1
    else:
        print(f"结论：通过 —— 0 处错误，{len(res['warnings'])} 处警告")
        print("可用于正式批次。")
        rc = 0
    if render_to and isinstance(r, dict):
        render(r, render_to)
    return rc


if __name__ == "__main__":
    sys.exit(main())
