# -*- coding: utf-8 -*-
"""A/B：同一篇、同一份事实包，只切换「送哪些页」，看分数与成本差异。

两种模式：
  all      逐页渲染（旧做法，上限 60 页）
  figures  封面 + 含图页 + 扫描页（新做法，预算 60 张）
为了让差异只来自「图」，prompt 里的策略说明统一替换成常量。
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
import factsheet  # noqa: E402
import spike_grade as sg  # noqa: E402
import verify_report as vr  # noqa: E402

OUT = paths.GRADER_OUT / "ab"
CASES = ["C001", "C016", "D016", "D006"]
BUDGET = 60
WHY = "（页面图像见下方附图，按【第N页】标注）"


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
    for line in paths.BASELINE_MANIFEST \
            .read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            man[r["team"][:4]] = r

    r, p = sg.load_rubric()
    rt, pt = sg.render_rubric(r), sg.render_policy(p)

    jobs = []
    meta = {}
    for code in CASES:
        rec = man[code]
        src = Path(rec["report_path"])
        text, imgs_all, _, n, figp, cov_all = sg.render_pages(src, 130, BUDGET, selection="all")
        _, imgs_fig, _, _, _, cov_fig = sg.render_pages(src, 130, BUDGET, selection="figures")
        facts = factsheet.render(factsheet.build(
            code=code, school=rec["school"], fmt="pdf", n_pages=n,
            image_sent=cov_all["image_sent"], image_need=cov_all["image_need"],
            image_mode="page", fig_pages=figp,
            words=sg.word_count(text),
            wordcount_status="unknown" if len(text.strip()) < 400 else "computed"))
        print(f"{code}: {n} 页 → all {len(imgs_all)} 张 / figures {len(imgs_fig)} 张")
        for mode, imgs in (("all", imgs_all), ("figures", imgs_fig)):
            content = [{"type": "text", "text": sg.build_prompt(rt, pt, facts, text, n, WHY)}]
            for label, raw, w, h in imgs:
                content.append({"type": "text", "text": f"【{label}】"})
                content.append({"type": "image_url",
                                "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(raw).decode()}})
            meta[(code, mode)] = {"n_img": len(imgs), "hist": rec["total"]}
            jobs.append((code, mode, content))

    res = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(call, cfg, c): (code, mode) for code, mode, c in jobs}
        for fut in as_completed(futs):
            code, mode = futs[fut]
            try:
                body, dt = fut.result()
            except Exception as e:  # noqa: BLE001
                print(f"  {code}/{mode} FAIL {type(e).__name__}: {e}")
                continue
            md = (body["choices"][0]["message"].get("content") or "").strip()
            if not md:
                print(f"  {code}/{mode} 空回复")
                continue
            f = OUT / f"{code}_{mode}.md"
            f.write_text(md, encoding="utf-8")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = vr.main([str(f), "--rubric", "intl-2026-r1"])
            u = body.get("usage", {})
            res[(code, mode)] = {"total": vr.parse_total(md), "ok": rc == 0,
                                 "tok": u.get("prompt_tokens", 0) + u.get("completion_tokens", 0),
                                 "dt": round(dt)}

    print(f"\n{'队号':<6}{'模式':<9}{'图数':>5}{'总分':>6}{'历史':>6}{'tokens':>9}{'秒':>5}")
    print("-" * 48)
    for code in CASES:
        for mode in ("all", "figures"):
            k = (code, mode)
            if k not in res:
                continue
            x = res[k]
            print(f"{code:<6}{mode:<9}{meta[k]['n_img']:>5}{(x['total'] if x['total'] else 0):>6g}"
                  f"{meta[k]['hist']:>6}{x['tok']:>9}{x['dt']:>5}")
        a, b = res.get((code, "all")), res.get((code, "figures"))
        if a and b and a["total"] and b["total"]:
            print(f"      └ 差异 {b['total'] - a['total']:+g} 分，"
                  f"token {b['tok'] - a['tok']:+,}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
