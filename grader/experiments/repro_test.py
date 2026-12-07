# -*- coding: utf-8 -*-
"""复现性测试：同一篇论文、同一份提示词、同一批图片，重复调用 N 次，看分数散布。

要点：提示词和图片只准备一次，之后每轮发送**完全相同**的 payload，
这样测出来的差异只可能来自模型本身（或采样温度）。

用法：python tools/repro_test.py <paper> [--runs 3] [--temps 0.2,0]
"""
import argparse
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
import spike_grade as sg  # noqa: E402
import verify_report as vr  # noqa: E402

OUT = paths.GRADER_OUT / "repro"


def call(cfg, content, temp, max_tokens=20000):
    payload = {"model": cfg["DEEPSEEK_MODEL"], "max_tokens": max_tokens,
               "temperature": temp, "messages": [{"role": "user", "content": content}]}
    req = urllib.request.Request(
        cfg["DEEPSEEK_BASE_URL"].rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {cfg['DEEPSEEK_API_KEY']}",
                 "Content-Type": "application/json"},
        method="POST")
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=900) as r:
        body = json.load(r)
    return body, time.time() - t0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paper")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--temps", default="0.2,0")
    a = ap.parse_args()

    cfg = sg.load_env()
    OUT.mkdir(parents=True, exist_ok=True)
    src = Path(a.paper)

    # ── 只准备一次：正文、图片、提示词 ──────────────────────────
    text, images, why, n_pages, _, cov = sg.render_pages(src, 130, 80)
    r, p = sg.load_rubric()
    import factsheet
    is_docx = src.suffix.lower() == ".docx"
    facts = factsheet.render(factsheet.build(
        code="C022", school="示例学校",
        fmt="docx" if is_docx else "pdf",
        n_pages=None if is_docx else n_pages,
        image_sent=cov["image_sent"], image_need=cov["image_need"],
        image_mode="labeled" if is_docx else "page",
        fig_pages=[],
        words=sg.word_count(text),
        wordcount_status="unknown" if len(text.strip()) < 400 else "computed",
    ))
    content = [{"type": "text", "text": sg.build_prompt(
        sg.render_rubric(r), sg.render_policy(p), facts, text, n_pages, why)}]
    for label, raw, w, h in images:
        content.append({"type": "text", "text": f"【{label}】"})
        content.append({"type": "image_url",
                        "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(raw).decode()}})
    print(f"论文 {src.name}：{len(images)} 张图、正文 {sg.cjk_count(text)} 字、"
          f"提示词 {len(content[0]['text'])} 字符")
    print(f"每种温度跑 {a.runs} 次，温度 {a.temps}\n")

    temps = [float(t) for t in a.temps.split(",")]
    jobs = [(t, i) for t in temps for i in range(1, a.runs + 1)]
    results = {}
    with ThreadPoolExecutor(max_workers=min(len(jobs), 6)) as ex:
        futs = {ex.submit(call, cfg, content, t): (t, i) for t, i in jobs}
        for fut in as_completed(futs):
            t, i = futs[fut]
            try:
                body, dt = fut.result()
            except Exception as e:  # noqa: BLE001
                print(f"  temp={t} run#{i} FAIL {type(e).__name__}: {e}")
                continue
            msg = body["choices"][0]["message"]
            md = (msg.get("content") or "").strip()
            usage = body.get("usage", {})
            if not md:
                print(f"  temp={t} run#{i} 空回复")
                continue
            f = OUT / f"c022_t{t}_r{i}.md"
            f.write_text(md, encoding="utf-8")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = vr.main([str(f), "--rubric", "intl-2026-r1"])
            total = vr.parse_total(md)
            results[(t, i)] = {"total": total, "ok": rc == 0, "dt": round(dt),
                               "tok": usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0)}
            print(f"  temp={t}  run#{i}  {total:g} 分  校验{'PASS' if rc == 0 else 'FAIL'}  "
                  f"{dt:.0f}s  {results[(t, i)]['tok']}tok")

    print(f"\n{'温度':<8}{'各次总分':<26}{'极差':>6}{'标准差':>8}")
    print("-" * 52)
    for t in temps:
        vals = [results[(t, i)]["total"] for i in range(1, a.runs + 1) if (t, i) in results]
        if not vals:
            continue
        spread = max(vals) - min(vals)
        sd = st.pstdev(vals) if len(vals) > 1 else 0.0
        print(f"{t:<8}{' / '.join(f'{v:g}' for v in vals):<26}{spread:>6g}{sd:>8.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
