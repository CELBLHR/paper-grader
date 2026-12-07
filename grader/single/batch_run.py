# -*- coding: utf-8 -*-
"""批量跑分：把 manifest 里的队伍逐篇批改，产出报告 + 逐篇指标。

这是"服务"的走通骨架（两阶段）：
  阶段 A（串行）：提取文本 + 渲染页面 → 落盘到 work/<code>/
  阶段 B（并发）：读盘上的图 → 调模型 → 校验 → 写报告
分两阶段是为了避开 PyMuPDF 的线程安全问题，同时也符合服务里"归一化"和"批改"两层的真实边界。

用法：
    python tools/batch_run.py --limit 20 --concurrency 3
    python tools/batch_run.py --offset 20 --limit 103
结果追加写到 out/full/results.jsonl，可断点续跑（已完成的 code 自动跳过）。
"""
import argparse
import base64
import contextlib
import io
import json
import sys
import threading
import time
import urllib.error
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

MAN = paths.BASELINE_MANIFEST
FULL = paths.GRADER_OUT / "full"
RESULTS = FULL / "results.jsonl"
LOCK = threading.Lock()
IMAGE_BUDGET = None   # None = 按每篇上下文动态预算（实测 181 张可通过，本批最大需求 76 张）


def load_cases():
    cases = []
    for line in MAN.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        p = Path(r["report_path"])
        if p.exists():
            cases.append({"code": r["team"][:4], "school": r["team"][4:],
                          "pdf": p, "hist": r["total"],
                          "type": r.get("report_type", p.suffix.lstrip("."))})
    return cases


def done_codes():
    """只把「成功且总分可解析」的算作已完成；失败的会自动重跑。"""
    if not RESULTS.exists():
        return set()
    out = set()
    for line in RESULTS.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if r.get("status") == "ok" and r.get("total") is not None:
            out.add(r["code"])
    return out


def facts_for(c, meta):
    """事实包统一由 factsheet 生成——措辞冻结在契约里，调用方只填值。"""
    import factsheet
    is_docx = (meta.get("kind") == "docx") or (c["type"] == "docx")
    labels = meta.get("labels") or meta.get("sent_pages") or []
    sent = int(meta.get("image_sent", len(labels)))
    need = int(meta.get("image_need", sent))
    fig_pages = meta.get("fig_pages") or []
    return factsheet.render(factsheet.build(
        code=c["code"],
        school=c["school"],
        fmt="docx" if is_docx else "pdf",
        n_pages=None if is_docx else meta["n_pages"],
        image_sent=sent,
        image_need=need,
        image_mode="labeled" if is_docx else "page",
        fig_pages=fig_pages,
        words=meta.get("words", meta.get("cjk", 0)),
        wordcount_status="unknown" if meta.get("scanned") else "computed",
        font=meta.get("font"),
    ))


def stage_a(cases):
    """串行：提取文本 + 渲染页面到 work/<code>/。"""
    ok = []
    for c in cases:
        wdir = FULL / "work" / c["code"]
        txt = wdir / "text.txt"
        if txt.exists() and (wdir / "meta.json").exists():
            ok.append(c)
            continue
        wdir.mkdir(parents=True, exist_ok=True)
        try:
            text, images, why, n_pages, fig_pages, cov = sg.render_pages(
                c["pdf"], 130, IMAGE_BUDGET)
        except Exception as e:  # noqa: BLE001
            print(f"  [A-FAIL] {c['code']} {type(e).__name__}: {e}")
            continue
        for i, (label, raw, w, h) in enumerate(images):
            (wdir / f"img{i:03d}.jpg").write_bytes(raw)
        cjk = sg.cjk_count(text)
        words = sg.word_count(text)
        scanned = len(text.strip()) < 400
        txt.write_text(text, encoding="utf-8")
        # 字体字号 check：不调模型，纯本地判定
        import check_font
        try:
            font_res = check_font.analyze(c["pdf"])
        except Exception as e:  # noqa: BLE001
            font_res = {"status": "unknown", "observed": {}, "expected": {},
                        "reason": f"check 执行失败：{type(e).__name__}"}
        (wdir / "meta.json").write_text(json.dumps({
            "code": c["code"], "school": c["school"], "n_pages": n_pages,
            "fig_pages": [i + 1 for i in fig_pages], "cjk": cjk, "words": words,
            "scanned": scanned,
            "why": why, "labels": [lab for lab, _, _, _ in images],
            "kind": "docx" if c["type"] == "docx" else "pdf",
            "image_need": cov["image_need"], "image_sent": cov["image_sent"],
            "font": font_res,
        }, ensure_ascii=False), encoding="utf-8")
        ok.append(c)
        print(f"  [A] {c['code']} {c['school'][:10]:<12} {n_pages}页 送{len(images)}页 "
              f"{'扫描件' if scanned else f'字数{words}(汉字{cjk})'}")
    return ok


def call_with_retry(cfg, blocks, max_tokens=20000, tries=3):
    for i in range(1, tries + 1):
        try:
            payload = {"model": cfg["DEEPSEEK_MODEL"], "max_tokens": max_tokens,
                       "temperature": 0.2,
                       "messages": [{"role": "user", "content": blocks}]}
            req = urllib.request.Request(
                cfg["DEEPSEEK_BASE_URL"].rstrip("/") + "/chat/completions",
                data=json.dumps(payload).encode(),
                headers={"Authorization": f"Bearer {cfg['DEEPSEEK_API_KEY']}",
                         "Content-Type": "application/json"},
                method="POST")
            t0 = time.time()
            with urllib.request.urlopen(req, timeout=900) as resp:
                return json.load(resp), time.time() - t0
        except urllib.error.HTTPError as e:
            code = e.code
            body = e.read().decode("utf-8", "replace")[:200]
            if code in (429, 500, 502, 503, 504) and i < tries:
                wait = 15 * i
                print(f"    [{code}] 退避 {wait}s 重试")
                time.sleep(wait)
                continue
            raise RuntimeError(f"HTTP {code} {body}") from e
        except Exception as e:  # noqa: BLE001
            if i < tries:
                time.sleep(10 * i)
                continue
            raise
    raise RuntimeError("不可达")


def stage_b_one(cfg, c, rubric_txt, policy_txt):
    wdir = FULL / "work" / c["code"]
    meta = json.loads((wdir / "meta.json").read_text(encoding="utf-8"))
    text = (wdir / "text.txt").read_text(encoding="utf-8")
    facts = facts_for(c, meta)
    prompt = sg.build_prompt(rubric_txt, policy_txt, facts, text, meta["n_pages"], meta["why"])
    blocks = [{"type": "text", "text": prompt}]
    labels = meta.get("labels")
    if labels is None:                     # 兼容早期工作区（按页码命名）
        labels = [f"第{p}页" for p in meta.get("sent_pages", [])]
        files = [wdir / f"p{p:03d}.jpg" for p in meta["sent_pages"]]
    else:
        files = [wdir / f"img{i:03d}.jpg" for i in range(len(labels))]
    for label, f in zip(labels, files):
        blocks.append({"type": "text", "text": f"【{label}】"})
        blocks.append({"type": "image_url",
                       "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(f.read_bytes()).decode()}})

    body, dt = call_with_retry(cfg, blocks)
    msg = body["choices"][0]["message"]
    content = (msg.get("content") or "").strip()
    usage = body.get("usage", {})
    if not content:
        return {"code": c["code"], "school": c["school"], "hist": c["hist"],
                "status": "empty_content", "secs": round(dt),
                "tokens": usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0)}

    out_md = FULL / f"{c['code']}_{c['school'][:12]}.md"
    out_md.write_text(content, encoding="utf-8")
    buf = io.StringIO()
    font_status = (meta.get("font") or {}).get("status")
    with contextlib.redirect_stdout(buf):
        rc = vr.main([str(out_md), "--rubric", "intl-2026-r1",
                      "--font-status", font_status or "unknown"])
    return {
        "code": c["code"], "school": c["school"], "hist": c["hist"],
        "total": vr.parse_total(content), "verify": "PASS" if rc == 0 else "FAIL",
        "secs": round(dt), "tokens": usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0),
        "n_pages": meta["n_pages"], "sent": len(labels),
        "scanned": meta["scanned"], "cjk": meta["cjk"], "md": out_md.name,
        "status": "ok",
    }


def main():
    global FULL, RESULTS, MAN
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--concurrency", type=int, default=20)
    ap.add_argument("--redo", action="store_true", help="忽略已完成记录，强制重跑（会清掉工作区）")
    ap.add_argument("--only", choices=["pdf", "docx"], default=None, help="只跑某一类报告")
    ap.add_argument("--codes", default=None, help="逗号分隔的队号，只跑这些（如 C003,C022）")
    ap.add_argument("--manifest", default=None, help="自定义 manifest 路径（默认 103 队批改卷）")
    ap.add_argument("--outdir", default=None, help="自定义输出目录（默认 out/full）")
    a = ap.parse_args()

    if a.manifest:
        MAN = Path(a.manifest)
    if a.outdir:
        p = Path(a.outdir)
        FULL = p if p.is_absolute() else ROOT / p
        RESULTS = FULL / "results.jsonl"

    cfg = sg.load_env()
    FULL.mkdir(parents=True, exist_ok=True)
    cases = load_cases()
    if a.only:
        cases = [c for c in cases if c["type"] == a.only]
    if a.codes:
        want = {x.strip().upper() for x in a.codes.split(",") if x.strip()}
        cases = [c for c in cases if c["code"].upper() in want]
    skip = set() if a.redo else done_codes()
    todo = [c for c in cases if c["code"] not in skip][a.offset:a.offset + a.limit]
    if a.redo:
        import shutil
        for c in todo:
            d = FULL / "work" / c["code"]
            if d.exists():
                shutil.rmtree(d)
    print(f"总 {len(cases)} 队，已完成 {len(skip)}，本轮 {len(todo)} 队，并发 {a.concurrency}")

    r, p = sg.load_rubric()
    rubric_txt, policy_txt = sg.render_rubric(r), sg.render_policy(p)
    print(f"细则 {r['id']}  判分框架 {p['id']}\n")

    print("--- 阶段 A：归一化（串行）---")
    ready = stage_a(todo)

    print(f"\n--- 阶段 B：批改（{a.concurrency} 并发，共 {len(ready)} 篇）---")
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=a.concurrency) as ex:
        futs = {ex.submit(stage_b_one, cfg, c, rubric_txt, policy_txt): c for c in ready}
        for fut in as_completed(futs):
            c = futs[fut]
            try:
                res = fut.result()
            except Exception as e:  # noqa: BLE001
                res = {"code": c["code"], "school": c["school"], "hist": c["hist"],
                       "status": "error", "error": f"{type(e).__name__}: {e}"}
            with LOCK:
                with RESULTS.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(res, ensure_ascii=False) + "\n")
            if res.get("status") == "ok" and res.get("total") is not None:
                print(f"  [{res['code']}] {res['school'][:10]:<12} {res['hist']} → {res['total']:g} "
                      f"Δ{res['total'] - res['hist']:+g}  {res['verify']}  {res['secs']}s "
                      f"{res['tokens']}tok")
            elif res.get("status") == "ok":
                print(f"  [{res['code']}] {res['school'][:10]:<12} 总分无法解析 / 校验 {res['verify']}  "
                      f"{res.get('secs')}s")
            else:
                print(f"  [{res['code']}] {res.get('status')} {res.get('error', '')}")

    dt = time.time() - t0
    print(f"\n本轮完成 {len(ready)} 篇，用时 {dt / 60:.1f} 分钟，平均 {dt / max(len(ready), 1):.0f}s/篇")
    return 0


if __name__ == "__main__":
    sys.exit(main())
