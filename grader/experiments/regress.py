# -*- coding: utf-8 -*-
"""回归工具：跑同一批论文，比较不同 policy 口径。

用法：
    python tools/regress.py                       # 用 rubric 默认 policy
    python tools/regress.py default-v2            # 覆盖 policy

结果写到 out/regress_<tag>.json；若存在 v1 基线的 out/regress_*.md，自动做三方对照。
"""
import contextlib
import io
import json
import re
import sys
import time
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "config"))
import paths
ROOT = paths.GRADER
for _sub in ("core", "single"):
        sys.path.insert(0, str(ROOT / _sub))
import spike_grade as sg  # noqa: E402
import verify_report as vr  # noqa: E402

DATA = paths.BATCH3_INPUT
MAN = paths.BASELINE_MANIFEST
OUT = paths.GRADER_OUT

CASES = [
    ("B001", "2.技术报告.pdf"),
    ("E004", "扫描版"),
    ("A018", "技术报告.pdf"),
    ("C016", "逆向工程与创新设计技术报告.pdf"),
    ("E013", "抛投执行器技术报告"),
    ("C001", "技术报告.pdf"),
]

RE_ROW = re.compile(r"^\|\s*([A-D]\d)\b[^|]*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*([^|]*?)\s*\|")


def build_index():
    pdfs = []
    for g in DATA.iterdir():
        if g.is_dir() and "组" in g.name:
            pdfs.extend(g.rglob("*.pdf"))
    return pdfs


def find(pdfs, code, hint):
    cand = [p for p in pdfs if any(part.startswith(code) for part in p.parts)]
    hit = [p for p in cand if hint in p.name]
    return (hit or cand or [None])[0]


def load_hist():
    out = {}
    for line in MAN.read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            out[r["team"][:4]] = (r["team"][4:], r["total"])
    return out


def band_position(md_text, rubric):
    """平均档内位置：0=踩下限，1=踩上限。"""
    inds = {i["code"]: i for i in rubric["structure"]["indicators"]}
    names = rubric["structure"]["bands"]
    pos = []
    for line in md_text.splitlines():
        m = RE_ROW.match(line)
        if not m:
            continue
        code, score, raw = m.group(1), int(m.group(3)), m.group(4)
        band = next((b for b in names if b in raw), None)
        if not band or code not in inds:
            continue
        lo, hi = inds[code]["bands"][band]
        pos.append(0.0 if hi == lo else (score - lo) / (hi - lo))
    return sum(pos) / len(pos) if pos else None


def main():
    tag = sys.argv[1] if len(sys.argv) > 1 else "v1"
    cfg = sg.load_env()
    pdfs = build_index()
    hist = load_hist()
    r, p = sg.load_rubric(policy_id=None if tag == "v1" else tag)
    rubric_txt, policy_txt = sg.render_rubric(r), sg.render_policy(p)
    print(f"policy = {p['id']}（{p.get('name')}）  规则文本 {len(policy_txt)} 字符\n")

    results = []
    for code, hint in CASES:
        pdf = find(pdfs, code, hint)
        if pdf is None:
            continue
        school, h_total = hist.get(code, ("?", None))
        text, images, why, n_pages, fig_pages = sg.render_pages(pdf, 130, 40)
        cjk = sg.cjk_count(text)
        scanned = len(text.strip()) < 400
        wc = ("- 全文汉字数：unknown（文字层几乎为空，判定为扫描件；**不得据此认为正文不足 4000 字**，"
              "请以视觉判断内容完整性，并注明字数未核验）") if scanned else \
             f"- 全文汉字数：{cjk}（细则 D2 要求正文 ≥4000）"
        facts = "\n".join([
            f"- 队号：{code}",
            f"- 参赛单位：{school}（**以此为准，不得自行更改或推测**）",
            f"- 总页数：{n_pages}" + ("（扫描件，无文字层）" if scanned else ""),
            wc,
            f"- 含图页（≥2 图）：{len(fig_pages)} 个",
            "- 字体字号核验：未执行（请注明未核验，不要臆断）",
            "- 图表编号核验：未执行（请注明为视觉判断结果）",
            "- 参考文献核验：未执行",
        ])
        prompt = sg.build_prompt(rubric_txt, policy_txt, facts, text, n_pages, why)
        import base64
        blocks = [{"type": "text", "text": prompt}]
        for label, raw, w, h in images:
            blocks.append({"type": "text", "text": f"【{label}】"})
            blocks.append({"type": "image_url",
                           "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(raw).decode()}})

        t0 = time.time()
        try:
            body, _ = sg_call(cfg, blocks)
        except urllib.error.HTTPError as e:
            print(f"[{code}] HTTP {e.code} {e.read().decode('utf-8', 'replace')[:200]}")
            continue
        dt = time.time() - t0
        content = (body["choices"][0]["message"].get("content") or "").strip()
        if not content:
            print(f"[{code}] content 为空，跳过")
            continue
        usage = body.get("usage", {})
        out_md = OUT / f"regress_{tag}_{code}.md"
        out_md.write_text(content, encoding="utf-8")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = vr.main([str(out_md), "--rubric", "intl-2026-r1"])
        total = vr.parse_total(content)
        pos = band_position(content, r)
        results.append({
            "code": code, "school": school, "hist": h_total, "total": total,
            "verify": "PASS" if rc == 0 else "FAIL", "secs": round(dt),
            "tokens": usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0),
            "band_pos": round(pos, 3) if pos is not None else None,
            "md": out_md.name,
        })
        print(f"[{code}] {school:<12} 历史 {h_total} → {tag} {total} "
              f"Δ{total - h_total:+}  档内{pos:.2f}  {rc and 'PASS' or ('FAIL' if rc else 'PASS')}  {dt:.0f}s")

    js = OUT / f"regress_{tag}.json"
    js.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n结果已存 {js}")
    print(f"{'队号':<6}{'历史':>5}{tag:>8}{'Δ':>5}{'档内':>7}{'校验':>6}{'秒':>5}{'tokens':>9}")
    for x in results:
        print(f"{x['code']:<6}{x['hist']:>5}{x['total']:>8}{x['total'] - x['hist']:>+5}"
              f"{x['band_pos']:>7.2f}{x['verify']:>6}{x['secs']:>5}{x['tokens']:>9}")
    d = [x["total"] - x["hist"] for x in results]
    if d:
        print(f"\nΔ 中位 {sorted(d)[len(d) // 2]:+}  均值 {sum(d) / len(d):+.1f}  "
              f"范围 {min(d):+} ~ {max(d):+}")
    return 0


def sg_call(cfg, blocks, max_tokens=20000):
    import urllib.request
    payload = {"model": cfg["DEEPSEEK_MODEL"], "max_tokens": max_tokens,
               "temperature": 0.2, "messages": [{"role": "user", "content": blocks}]}
    req = urllib.request.Request(
        cfg["DEEPSEEK_BASE_URL"].rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {cfg['DEEPSEEK_API_KEY']}",
                 "Content-Type": "application/json"},
        method="POST")
    with urllib.request.urlopen(req, timeout=900) as r:
        return json.load(r), None


if __name__ == "__main__":
    sys.exit(main())
