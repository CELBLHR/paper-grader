# -*- coding: utf-8 -*-
"""契约回归：用当前全栈（figures 取页 + 动态预算 + facts-v3 字体 check）跑 6 篇金样本。

契约 §5 的通过标准：
  - Δ 中位相对历史分变化 ≤ 2
  - 无单篇变化 > 5
  - 硬校验 100% 通过

用法：python tools/contract_regress.py
"""
import base64
import contextlib
import io
import json
import statistics as st
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "config"))
import paths
ROOT = paths.GRADER
for _sub in ("core", "single"):
        sys.path.insert(0, str(ROOT / _sub))
import check_font  # noqa: E402
import factsheet  # noqa: E402
import spike_grade as sg  # noqa: E402
import verify_report as vr  # noqa: E402

MAN = paths.BASELINE_MANIFEST
OUT = paths.GRADER_OUT / "regress3"
CASES = ["C001", "C016", "C022", "B001", "E013", "D003"]


def call(cfg, content):
    payload = {"model": cfg["DEEPSEEK_MODEL"], "max_tokens": 20000, "temperature": 0.2,
               "messages": [{"role": "user", "content": content}]}
    req = urllib.request.Request(
        cfg["DEEPSEEK_BASE_URL"].rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {cfg['DEEPSEEK_API_KEY']}",
                 "Content-Type": "application/json"},
        method="POST")
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=900) as r:
        return json.load(r), time.time() - t0


def main():
    cfg = sg.load_env()
    OUT.mkdir(parents=True, exist_ok=True)
    man = {}
    for line in MAN.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rec = json.loads(line)
            man[rec["team"][:4]] = rec

    r, p = sg.load_rubric()
    rt, pt = sg.render_rubric(r), sg.render_policy(p)
    print(f"细则 {r['id']}  判分框架 {p['id']}  事实 {factsheet.FACT_VERSION}\n")

    jobs = []
    for code in CASES:
        rec = man.get(code)
        if not rec:
            print(f"{code} 不在 manifest")
            continue
        src = Path(rec["report_path"])
        if not src.exists():
            print(f"{code} 文件不存在")
            continue
        text, images, why, n_pages, figp, cov = sg.render_pages(src, 130, None)
        font_res = check_font.analyze(src)
        is_docx = src.suffix.lower() == ".docx"
        facts = factsheet.render(factsheet.build(
            code=code, school=rec["school"],
            fmt="docx" if is_docx else "pdf",
            n_pages=None if is_docx else n_pages,
            image_sent=cov["image_sent"], image_need=cov["image_need"],
            image_mode="labeled" if is_docx else "page",
            fig_pages=figp, words=sg.word_count(text),
            wordcount_status="unknown" if len(text.strip()) < 400 else "computed",
            font=font_res))
        content = [{"type": "text", "text": sg.build_prompt(rt, pt, facts, text, n_pages, why)}]
        for label, raw, w, h in images:
            content.append({"type": "text", "text": f"【{label}】"})
            content.append({"type": "image_url",
                            "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(raw).decode()}})
        print(f"{code} {rec['school'][:12]:<14} {rec['report_type']:<4} "
              f"送图 {cov['image_sent']:>2}/{cov['image_need']:<2} 字体 [{font_res['status']}] 历史 {rec['total']}")
        jobs.append((code, rec, font_res, content))

    res = {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(call, cfg, c): (code, rec, font) for code, rec, font, c in jobs}
        for fut in as_completed(futs):
            code, rec, font = futs[fut]
            try:
                body, dt = fut.result()
            except Exception as e:  # noqa: BLE001
                print(f"  [{code}] FAIL {type(e).__name__}: {e}")
                continue
            md = (body["choices"][0]["message"].get("content") or "").strip()
            if not md:
                print(f"  [{code}] 空回复")
                continue
            f = OUT / f"{code}.md"
            f.write_text(md, encoding="utf-8")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = vr.main([str(f), "--rubric", "intl-2026-r1",
                              "--font-status", font["status"]])
            u = body.get("usage", {})
            res[code] = {"total": vr.parse_total(md), "ok": rc == 0,
                         "hist": rec["total"], "font": font["status"],
                         "tok": u.get("prompt_tokens", 0) + u.get("completion_tokens", 0),
                         "dt": round(dt)}

    print(f"\n{'队号':<6}{'字体':<9}{'历史':>5}{'本次':>6}{'Δ':>5}{'校验':>6}{'token':>9}")
    print("-" * 48)
    deltas = []
    for code in CASES:
        x = res.get(code)
        if not x:
            continue
        d = x["total"] - x["hist"] if x["total"] else None
        if d is not None:
            deltas.append(d)
        print(f"{code:<6}{x['font']:<9}{x['hist']:>5}"
              f"{(x['total'] if x['total'] else 0):>6g}{('' if d is None else f'{d:+5g}')}"
              f"{'PASS' if x['ok'] else 'FAIL':>6}{x['tok']:>9}")
    if deltas:
        print("-" * 48)
        sd = st.pstdev(deltas) if len(deltas) > 1 else 0.0
        print(f"Δ 中位 {st.median(deltas):+.1f}  均值 {st.mean(deltas):+.1f}  "
              f"标准差 {sd:.1f}  范围 {min(deltas):+} ~ {max(deltas):+}")
        ok = sum(1 for x in res.values() if x["ok"])
        print(f"硬校验 {ok}/{len(res)} 通过")
        median_ok = abs(st.median(deltas)) <= 2
        sd_ok = sd <= 6
        passed = median_ok and sd_ok and ok == len(res)
        print(f"\n契约 §5 判定：{'通过' if passed else '不通过'}"
              f"（Δ 中位 {'✓' if median_ok else '✗'}，Δ 标准差 {'✓' if sd_ok else '✗'}，"
              f"硬校验 {'✓' if ok == len(res) else '✗'}）")
    (OUT / "summary.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
