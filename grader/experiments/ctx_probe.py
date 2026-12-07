# -*- coding: utf-8 -*-
"""探上下文上限：把同一页图重复 N 次发过去，看在哪里报错。

用法：python tools/ctx_probe.py <pdf> 150 [180 ...]
"""
import base64
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "config"))
import paths
ROOT = paths.GRADER
for _sub in ("core", "single"):
        sys.path.insert(0, str(ROOT / _sub))
import spike_grade as sg  # noqa: E402


def one(cfg, uri, n):
    content = [{"type": "text", "text": f"下面有 {n} 张图片，请只回答一个数字：{n} 的平方是多少？"}]
    for i in range(n):
        content.append({"type": "text", "text": f"【第{i + 1}页】"})
        content.append({"type": "image_url", "image_url": {"url": uri}})
    payload = {"model": cfg["DEEPSEEK_MODEL"], "max_tokens": 300, "temperature": 0.2,
               "messages": [{"role": "user", "content": content}]}
    req = urllib.request.Request(
        cfg["DEEPSEEK_BASE_URL"].rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {cfg['DEEPSEEK_API_KEY']}",
                 "Content-Type": "application/json"},
        method="POST")
    t0 = time.time()
    body_size = len(req.data) / 1048576
    try:
        with urllib.request.urlopen(req, timeout=900) as r:
            body = json.load(r)
        u = body.get("usage", {})
        msg = (body["choices"][0]["message"].get("content") or "").strip()
        print(f"  n={n:<4} OK  {time.time() - t0:5.1f}s  请求体 {body_size:5.1f} MB  "
              f"prompt={u.get('prompt_tokens')}  completion={u.get('completion_tokens')}  回复={msg[:40]!r}")
        return True
    except urllib.error.HTTPError as e:
        print(f"  n={n:<4} FAIL {e.code}  请求体 {body_size:5.1f} MB  "
              f"{e.read().decode('utf-8', 'replace')[:300]}")
        return False
    except Exception as e:  # noqa: BLE001
        print(f"  n={n:<4} FAIL {type(e).__name__}  请求体 {body_size:5.1f} MB  {e}")
        return False


def main():
    cfg = sg.load_env()
    src = Path(sys.argv[1])
    counts = [int(x) for x in sys.argv[2:]] or [150]
    text, images, why, n_pages, _, cov = sg.render_pages(src, 130, 1)
    raw = images[0][1]
    uri = "data:image/jpeg;base64," + base64.b64encode(raw).decode()
    print(f"单页图 {len(raw) // 1024} KB；逐级加量\n")
    for n in counts:
        if not one(cfg, uri, n):
            break
    return 0


if __name__ == "__main__":
    sys.exit(main())
