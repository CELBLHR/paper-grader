# -*- coding: utf-8 -*-
"""HTTP 层：两个页面 + 一组接口。

只做**唯一的人工决策点**：
    新建批次（上传 zip + 名单） → 识别结果确认 → 交给 worker

所有业务逻辑都在 `entry.py` / `worker.py` / `repo.py` 里，这里只负责
「接收请求 → 调函数 → 渲染页面」。不在这里写判分逻辑。

启动：
    python -m app.web                # 默认 127.0.0.1:8765
    python -m app.web --port 9000
"""

import json
import os
import shutil
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import quote

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse, RedirectResponse,
                               Response)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException

import paths

from . import (auth, db, editing, entry, identify, ingest, pipeline, reports, repo, rubrics,
               state, storage, worker)

BASE = Path(__file__).resolve().parent
DB_PATH = paths.SERVICE_DATA / "grader.db"
UPLOADS = paths.SERVICE_DATA / "uploads"

app = FastAPI(title="参赛论文批改服务", docs_url="/api/docs")
templates = Jinja2Templates(directory=str(BASE / "templates"))
app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")

# 前端（React 单页）构建产物同域托管在 /app/：
#   · 同一个端口、同一个源 → 不用 CORS、下载链接直接可用、Cookie 天然同源
#   · dist 不存在时（还没构建）静默跳过，不影响纯后端页面
#   · 前端用 HashRouter，客户端路由在 # 之后，不需要 history fallback
_DIST = BASE.parent / "frontend" / "dist"
if _DIST.exists():
    app.mount("/app", StaticFiles(directory=str(_DIST), html=True), name="console")
auth.install(app)          # 登录门禁：除 /login /healthz /static 外都要登录

# 跨域：前端单独起 dev server 时用环境变量放开，例如
#   $env:GRADER_CORS_ORIGINS = "http://localhost:5173"
# 同域部署（前端产物由本服务或 nginx 托管）时不需要设。
_CORS = os.environ.get("GRADER_CORS_ORIGINS", "").strip()
if _CORS:
    from starlette.middleware.cors import CORSMiddleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in _CORS.split(",") if o.strip()],
        allow_credentials=True,        # 必须，登录靠 Cookie
        allow_methods=["*"],
        allow_headers=["*"],
    )

# 正在跑的批次：单进程 uvicorn，内存里记一份就够。
# 进程重启后这里会清空，但数据库里的 `running` 状态由 startup 钩子纠正。
_RUNNING: dict = {}
_RUN_LOCK = threading.Lock()


def _conn():
    return db.connect(DB_PATH)


# ── 统一错误格式 ────────────────────────────────────────────────────────
# 契约要求 JSON 接口返回 {"error": "...", "detail": "..."}；
# FastAPI 的 HTTPException 默认只给 {"detail": ...}，前端读 error 会读空。
@app.exception_handler(StarletteHTTPException)
async def _http_error(request: Request, exc: StarletteHTTPException):
    p = request.url.path
    # JSON 接口，以及下载类直链（.pdf/.zip/.xlsx），统一成契约里的 {"error": ...}
    if p.startswith("/api/") or p.endswith((".pdf", ".zip", ".xlsx")):
        msg = exc.detail if isinstance(exc.detail, str) else "请求失败"
        return JSONResponse({"error": msg, "detail": msg}, status_code=exc.status_code)
    from fastapi.exception_handlers import http_exception_handler
    return await http_exception_handler(request, exc)


def is_running(bid: str) -> dict | None:
    """该批次是否正在后台批改。返回运行记录或 None。"""
    e = _RUNNING.get(bid)
    if e and e["thread"].is_alive():
        return e
    return None


def start_batch_run(bid: str, concurrency: int = 10, runner=None) -> dict:
    """把整批批改丢到后台线程，**立刻返回**。

    之前是在请求里同步跑完整批（103 篇约 30 分钟），浏览器与反向代理都会断。
    现在请求只负责「启动」，进度靠 `GET /api/batches/{id}/progress` 或页面自动刷新读库。

    runner 可注入（测试用桩，不花钱）。

    注意：`worker`（连带 `grading_agent` / `pymupdf` 等）在模块级导入，
    否则第一次点击「开始批改」会额外等 2 秒的 import 开销。
    """
    runner = runner or worker.run_batch
    with _RUN_LOCK:
        if is_running(bid):
            return {"started": False, "reason": "该批次已在批改中"}
        entry = {"started_at": time.time(), "result": None, "error": None,
                 "thread": None}

        def job():
            conn = _conn()
            try:
                repo.set_batch_status(conn, bid, "running", actor="web")
            finally:
                conn.close()
            try:
                entry["result"] = runner(bid, concurrency=concurrency, db_path=DB_PATH)
            except Exception as e:  # noqa: BLE001
                entry["error"] = f"{type(e).__name__}: {e}"
            finally:
                conn = _conn()
                try:
                    repo.set_batch_status(
                        conn, bid, "confirmed" if entry["error"] else "finished",
                        actor="web")
                finally:
                    conn.close()

        t = threading.Thread(target=job, daemon=True, name=f"run-{bid}")
        entry["thread"] = t
        _RUNNING[bid] = entry
        t.start()
    return {"started": True, "reason": ""}


def _cleanup_stale_runs():
    """进程重启后，把上次没跑完的 `running` 状态纠正回 `confirmed`，并回收僵死认领。"""
    conn = _conn()
    try:
        for b in repo.list_batches(conn, limit=200):
            if b["status"] == "running":
                repo.set_batch_status(conn, b["id"], "confirmed", actor="startup")
                repo.reclaim_stale(conn, b["id"])
    except Exception:  # noqa: BLE001  启动阶段不要因为清理失败而拒服务
        pass
    finally:
        conn.close()


@app.on_event("startup")
def _startup_maintenance():
    """启动维护：① 纠正僵死状态 ② 按留存策略清一次盘 ③ 打印部署自检。"""
    # ① 僵死状态
    _cleanup_stale_runs()
    # ① 内置细则登记（幂等；导入细则存 data/products/rubrics）
    try:
        conn = _conn()
        try:
            added = rubrics.sync_builtin(conn)
            if added:
                print(f"[启动] 内置评分细则登记 {added} 条", flush=True)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001  登记失败不能挡住启动
        print(f"[启动] 内置细则登记失败：{type(e).__name__}: {e}", flush=True)
    # ① 清理（节流，重复启动不会反复扫盘）
    try:
        r = storage.auto_clean()
        if r.get("applied"):
            print(f"[启动清理] 删除 {r['removed']} 项，释放 {r['freed_gb']} GB", flush=True)
        elif r.get("skipped"):
            print(f"[启动清理] 跳过（{r.get('why')}）", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"[启动清理] 失败：{type(e).__name__}: {e}", flush=True)

    # ② 自检：把生效阈值与机器规格打出来，部署后一眼看清
    try:
        import os
        import shutil as _sh
        du = _sh.disk_usage(str(paths.PROJECT_ROOT))
        mem_gb = None
        try:                                  # Linux（部署机）优先用 psutil
            import psutil
            mem_gb = psutil.virtual_memory().total / 2 ** 30
        except Exception:                      # noqa: BLE001
            try:                               # 没有 psutil 时退回 sysconf（仅 Linux 有效）
                mem_gb = (os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
                          / 2 ** 30)
            except (AttributeError, ValueError, OSError):
                mem_gb = None
        mem_txt = f"{mem_gb:.1f} GB" if mem_gb else "未知"
        print(f"[启动自检] CPU {os.cpu_count()} 核 ｜ 内存 {mem_txt} ｜ "
              f"磁盘 {du.total / 2 ** 30:.0f} GB（可用 {du.free / 2 ** 30:.1f} GB）",
              flush=True)
        for k, v in storage.settings.summary().items():
            print(f"           {k}：{v}", flush=True)
        if auth.using_default_password():
            print("[警告] 正在使用默认口令 demo2026 —— 正式部署请设 "
                  "GRADER_WEB_PASSWORD", flush=True)
    except Exception:  # noqa: BLE001
        pass


# ── 登录 ────────────────────────────────────────────────────────────────
def _client_ip(request: Request) -> str:
    """取真实来源 IP。

    线上挡在前面的是 nginx（app 只监听 127.0.0.1），所以 `X-Forwarded-For` 由我们自己的
    nginx 写入，可信；直连（本机调试）时取 socket 对端。
    **前提**：app 绝不能对外监听，否则 XFF 可被伪造。
    """
    xff = request.headers.get("x-forwarded-for") or ""
    first = xff.split(",")[0].strip()
    if first:
        return first
    return request.client.host if request.client else "-"


def _audit_login(request: Request, ok: bool) -> None:
    """登录审计：一行 JSON 追加到 service-data/login.log。

    为什么要有：去掉 nginx 的 Basic Auth 之后，应用登录是**唯一**的门。
    没有审计就无法回答"是不是有人在爆破"。写失败绝不影响登录本身。
    """
    try:
        p = paths.SERVICE_DATA / "login.log"
        p.parent.mkdir(parents=True, exist_ok=True)
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "ok": ok,
            "ip": _client_ip(request),
            "ua": (request.headers.get("user-agent") or "")[:120],
        }
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001  审计失败不能拖垮登录
        pass


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str = "/"):
    if request.session.get("auth"):
        return RedirectResponse("/", status_code=303)
    return templates.TemplateResponse(request, "login.html",
                                      {"next": next, "error": None,
                                       "default_pw": auth.using_default_password()})


@app.post("/login")
def login_submit(request: Request, password: str = Form(...), next: str = Form("/")):
    if not auth.check(password):
        _audit_login(request, False)
        return templates.TemplateResponse(request, "login.html",
                                          {"next": next, "error": "口令不正确",
                                           "default_pw": auth.using_default_password()},
                                          status_code=401)
    _audit_login(request, True)
    request.session["auth"] = True
    target = next if next.startswith("/") else "/"     # 只允许站内跳转
    return RedirectResponse(target, status_code=303)


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


# ── 页面 ────────────────────────────────────────────────────────────────
@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    conn = _conn()
    try:
        rows = repo.list_batches(conn, limit=100)
        data = [{"b": b, "s": repo.stats(conn, b["id"])} for b in rows]
    finally:
        conn.close()
    return templates.TemplateResponse(request, "list.html",
                                      {"batches": data,
                                       "usage": storage.usage(),
                                       "settings": storage.settings})


@app.get("/batches/new", response_class=HTMLResponse)
def new_batch(request: Request):
    conn = _conn()
    try:
        active = rubrics.list_summaries(conn, status="active")
    finally:
        conn.close()
    return templates.TemplateResponse(request, "new.html",
                                      {"max_mb": int(storage.settings.MAX_UPLOAD_GB * 1024),
                                       "max_gb": f"{storage.settings.MAX_UPLOAD_GB:g}",
                                       "rubrics": active})


@app.post("/batches")
def create_batch(request: Request,
                 zip_file: UploadFile = Form(...),
                 roster_file: UploadFile | None = Form(None),
                 name: str = Form(""),
                 event: str = Form(""),
                 track: str = Form(""),
                 rubric_id: str = Form("")):
    r = _stage_upload(zip_file, roster_file, name, event, track, request,
                      rubric_id=rubric_id)
    return RedirectResponse(f"/batches/{r['batch_id']}/identify", status_code=303)


def _copy_limited(src, dest: Path, limit: int) -> int:
    """边拷边计数，超限立刻停手并删除半截文件。返回写入字节数。"""
    total = 0
    try:
        with dest.open("wb") as out:
            while True:
                chunk = src.read(1 << 20)
                if not chunk:
                    break
                total += len(chunk)
                if total > limit:
                    raise storage.StorageError(
                        f"安装包超过单次上限 {storage.settings.MAX_UPLOAD_GB:g} GB，"
                        f"已中止上传。请按组分批打包上传。", 413)
                out.write(chunk)
    except Exception:
        try:
            dest.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return total


def _stage_upload(zip_file, roster_file, name, event, track, request=None,
                  rubric_id: str = "") -> dict:
    """保存上传的包与名单，然后跑识别。HTML 页与 JSON 接口共用这一段。

    准入闸（顺序很重要，从便宜到贵）：
      0. 评分细则存在且已启用（否则 400，不读 body）
      1. 请求声明的 Content-Length 超限 → 立刻 413，不读 body
      2. 按留存策略清一次盘（节流）
      3. 剩余空间不够 → 507
      4. 拷贝过程中累计计数，超限即中止并删掉半截文件
    """
    if not zip_file.filename:
        raise HTTPException(400, "请选择安装包")

    # ⓪ 细则门禁：不存在 / 非 active 一律 400
    rid = (rubric_id or "").strip() or "intl-2026-r1"
    conn = _conn()
    try:
        rubrics.require_active(conn, rid)
    except rubrics.RubricError as e:
        raise HTTPException(e.code, str(e))
    finally:
        conn.close()

    # ① 声明大小预检
    if request is not None:
        try:
            declared = int(request.headers.get("content-length") or 0)
        except ValueError:
            declared = 0
        try:
            storage.check_declared_size(declared)
        except storage.StorageError as e:
            raise HTTPException(e.code, str(e))

    # ② 先清盘，再收文件
    try:
        storage.auto_clean()
    except Exception:  # noqa: BLE001  清理失败不能挡住上传
        pass

    # ③ 磁盘余量预检（双写，按上限估算）
    try:
        storage.ensure_capacity(storage.settings.MAX_UPLOAD_BYTES)
    except storage.StorageError as e:
        raise HTTPException(e.code, str(e))

    token = uuid.uuid4().hex
    d = UPLOADS / token
    d.mkdir(parents=True, exist_ok=True)
    zp = d / Path(zip_file.filename).name
    try:
        _copy_limited(zip_file.file, zp, storage.settings.MAX_UPLOAD_BYTES)
    finally:
        zip_file.file.close()

    roster_path = None
    if roster_file is not None and getattr(roster_file, "filename", None):
        rp = d / Path(roster_file.filename).name
        with rp.open("wb") as f:
            shutil.copyfileobj(roster_file.file, f, length=1 << 20)
        roster_file.file.close()
        roster_path = rp

    conn = _conn()
    try:
        return entry.stage(conn, name=name.strip() or Path(zip_file.filename).stem,
                           zip_path=zp, roster_path=roster_path,
                           event=event.strip() or None, track=track.strip() or None,
                           rubric_id=rid)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"识别失败：{_friendly_zip_error(e)}")
    finally:
        conn.close()


def _friendly_zip_error(e: Exception) -> str:
    """把 zipfile 的技术黑话翻成人话（操作员看得懂）。"""
    name = type(e).__name__
    raw = str(e)
    if name == "BadZipFile":
        if "not a zip file" in raw or "Bad magic number" in raw:
            return ("安装包不是有效的 zip（可能上传中断、或不是压缩包）。"
                    "请重新压缩后再传。")
        if "encrypted" in raw.lower():
            return "安装包有密码保护，请提供未加密的 zip。"
        return f"安装包无法解析：{raw}（可能不完整）"
    if name == "LargeZipFile":
        return "安装包超过 zip64 限制，请拆分后上传。"
    return f"{name}: {raw}"


@app.get("/batches/{bid}/identify", response_class=HTMLResponse)
def identify_page(request: Request, bid: str):
    conn = _conn()
    try:
        b = repo.get_batch(conn, bid)
        if not b:
            raise HTTPException(404, "批次不存在")
        d = entry.batch_dir(bid)
        if not (d / "identify.json").exists():
            raise HTTPException(404, "该批次没有识别结果")
        scan = entry._load(d / "scan.json")
        res = entry._load(d / "identify.json")
    finally:
        conn.close()
    return templates.TemplateResponse(request, "identify.html", {
        "b": b, "scan": scan, "res": res,
        "triage": ingest.triage_line(scan),
        "summary": identify.summary_text(res, scan)})


@app.post("/batches/{bid}/confirm")
async def confirm_batch(request: Request, bid: str):
    form = await request.form()
    overrides = {k[5:]: v for k, v in form.items()
                 if k.startswith("pick_") and v}
    conn = _conn()
    try:
        entry.confirm(conn, bid, overrides=overrides or None, actor="操作员")
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"确认失败：{type(e).__name__}: {e}")
    finally:
        conn.close()
    return RedirectResponse(f"/batches/{bid}", status_code=303)


@app.get("/batches/{bid}", response_class=HTMLResponse)
def batch_detail(request: Request, bid: str, q: str = "", status: str = "", sort: str = "code"):
    conn = _conn()
    try:
        b = repo.get_batch(conn, bid)
        if not b:
            raise HTTPException(404, "批次不存在")
        all_teams = repo.list_teams(conn, bid)
        s = repo.stats(conn, bid)
        events = repo.recent_events(conn, bid, limit=20)
    finally:
        conn.close()

    teams = list(all_teams)
    if q:
        kw = q.strip().lower()
        teams = [t for t in teams if kw in (t["code"] or "").lower()
                 or kw in (t["school"] or "").lower()]
    if status:
        teams = [t for t in teams if t["status"] == status]
    if sort == "score_desc":
        teams.sort(key=lambda t: (t["total"] is None, -(t["total"] or 0)))
    elif sort == "score_asc":
        teams.sort(key=lambda t: (t["total"] is None, t["total"] or 0))
    elif sort == "status":
        teams.sort(key=lambda t: (t["status"], t["code"]))
    else:
        teams.sort(key=lambda t: t["code"])

    e = is_running(bid)
    return templates.TemplateResponse(request, "detail.html",
                                      {"b": b, "teams": teams, "all_count": len(all_teams),
                                       "s": s, "events": events, "state": state,
                                       "running": bool(e),
                                       "elapsed": round(time.time() - e["started_at"]) if e else 0,
                                       "run_error": (e or {}).get("error"),
                                       "q": q, "status": status, "sort": sort,
                                       "statuses": sorted({t["status"] for t in all_teams})})


@app.post("/batches/{bid}/run")
def run_batch(bid: str, concurrency: int = Form(10)):
    """启动后台批改后**立即返回**（不再占着请求等整批跑完）。"""
    conn = _conn()
    try:
        if not repo.get_batch(conn, bid):
            raise HTTPException(404, "批次不存在")
    finally:
        conn.close()
    start_batch_run(bid, min(max(concurrency, 1), 30))
    return RedirectResponse(f"/batches/{bid}", status_code=303)


# ── 报告：在线看 / 下载 / 导出 ─────────────────────────────────────────
def _get_team(conn, bid: str, code: str):
    row = conn.execute("SELECT * FROM teams WHERE batch_id=? AND code=?",
                       (bid, code)).fetchone()
    if row is None:
        raise HTTPException(404, "队伍不存在")
    return row


def _manual_dict(team) -> dict | None:
    """读 teams.manual_json（人工复核覆盖）；没有返回 None。"""
    try:
        raw = team["manual_json"]
    except (KeyError, IndexError):
        raw = None
    if not raw:
        return None
    try:
        d = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return d if isinstance(d, dict) else None


@app.get("/teams/{bid}/{code}", response_class=HTMLResponse)
def team_report(request: Request, bid: str, code: str):
    """报告在线阅读：Markdown → HTML（报告大量用表格，比直接塞 PDF 好读）。"""
    conn = _conn()
    try:
        t = _get_team(conn, bid, code)
        b = repo.get_batch(conn, bid)
    finally:
        conn.close()

    info = reports.verify_report_available(bid, code, t)
    body = ""
    if info["md"] and info["md"].exists():
        ai_md = info["md"].read_text(encoding="utf-8")
        try:
            rubric = editing.load_rubric_dict(b["rubric_id"]) if b else None
            human = (editing.human_markdown(ai_md, _manual_dict(t), rubric, t) if rubric else
                     reports.md_for_human(ai_md, code=code, school=t["school"] or "",
                                          total=t["total"], date=(t["updated_at"] or "")[:10]))
        except Exception:  # noqa: BLE001  合成失败退回纯 AI 版
            human = reports.md_for_human(ai_md, code=code, school=t["school"] or "",
                                         total=t["total"], date=(t["updated_at"] or "")[:10])
        body = reports.md_to_html(human)
    return templates.TemplateResponse(request, "report.html",
                                      {"b": b, "t": t, "body": body, "info": info,
                                       "has_pdf": bool(info["pdf"]), "state": state})


@app.get("/teams/{bid}/{code}/report.pdf")
def team_pdf(bid: str, code: str, dl: int = 0):
    p = reports.pdf_path(bid, code)
    if not p.exists():
        raise HTTPException(404, "报告 PDF 不存在（可能尚未出分）")
    fname = reports.safe_name(f"{code}_评分报告") + ".pdf"
    disp = "attachment" if dl else "inline"
    return Response(
        p.read_bytes(), media_type="application/pdf",
        headers={"Content-Disposition":
                 f'{disp}; filename="report.pdf"; filename*=UTF-8\'\'{quote(fname)}'})


@app.get("/batches/{bid}/export.zip")
def export_zip(bid: str):
    conn = _conn()
    try:
        b = repo.get_batch(conn, bid)
        if not b:
            raise HTTPException(404, "批次不存在")
        teams = repo.list_teams(conn, bid)
    finally:
        conn.close()
    data = reports.batch_zip_bytes(bid, teams)
    fname = reports.safe_name(f"{bid}_批改报告") + ".zip"
    return Response(
        data, media_type="application/zip",
        headers={"Content-Disposition":
                 f'attachment; filename="reports.zip"; filename*=UTF-8\'\'{quote(fname)}'})


@app.get("/batches/{bid}/export.xlsx")
def export_xlsx(bid: str):
    conn = _conn()
    try:
        b = repo.get_batch(conn, bid)
        if not b:
            raise HTTPException(404, "批次不存在")
        teams = repo.list_teams(conn, bid)
    finally:
        conn.close()
    rows = reports.summary_rows(bid, teams)
    data = reports.rows_to_xlsx_bytes(rows, title=reports.safe_name(b["name"])[:28] or "汇总")
    fname = reports.safe_name(f"{bid}_汇总") + ".xlsx"
    return Response(
        data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition":
                 f'attachment; filename="summary.xlsx"; filename*=UTF-8\'\'{quote(fname)}'})


# ── 给前端（SPA）用的 JSON 接口 ─────────────────────────────────────────
# 契约见 `前端对接_API与功能要求.md`，字段名与语义不要随意改动。
async def _body(request: Request) -> dict:
    try:
        data = await request.json()
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


@app.post("/api/login")
async def api_login(request: Request):
    payload = await _body(request)
    if not auth.check(payload.get("password", "")):
        _audit_login(request, False)
        raise HTTPException(401, "口令不正确")
    _audit_login(request, True)
    request.session["auth"] = True
    return {"ok": True}


@app.post("/api/logout")
def api_logout(request: Request):
    request.session.clear()
    return {"ok": True}


@app.get("/api/me")
def api_me(request: Request):
    return {"authenticated": bool(request.session.get("auth"))}


@app.post("/api/batches")
def api_create_batch(request: Request,
                     zip_file: UploadFile = Form(...),
                     roster_file: UploadFile | None = Form(None),
                     name: str = Form(""), event: str = Form(""), track: str = Form(""),
                     rubric_id: str = Form("")):
    r = _stage_upload(zip_file, roster_file, name, event, track, request,
                      rubric_id=rubric_id)
    return {"batch_id": r["batch_id"], "triage": r["triage"],
            "summary": r["summary"], "identify": r["identify"]}


@app.get("/api/batches/{bid}")
def api_batch(bid: str):
    conn = _conn()
    try:
        b = repo.get_batch(conn, bid)
        if not b:
            raise HTTPException(404, "批次不存在")
        return {
            "id": b["id"], "name": b["name"], "event": b["event"], "track": b["track"],
            "rubric_id": b["rubric_id"], "policy_id": b["policy_id"],
            "fact_version": b["fact_version"], "status": b["status"], "notes": b["notes"],
            "created_at": b["created_at"], "updated_at": b["updated_at"],
            "stats": repo.stats(conn, bid),
        }
    finally:
        conn.close()


@app.get("/api/batches/{bid}/identify")
def api_identify(bid: str):
    conn = _conn()
    try:
        b = repo.get_batch(conn, bid)
        if not b:
            raise HTTPException(404, "批次不存在")
        d = entry.batch_dir(bid)
        if not (d / "identify.json").exists():
            raise HTTPException(404, "该批次没有识别结果")
        scan = entry._load(d / "scan.json")
        res = entry._load(d / "identify.json")
    finally:
        conn.close()
    return {
        "triage": ingest.triage_line(scan),
        "scan": {k: scan[k] for k in
                 ("zip", "size_mb", "total_uncompressed_mb", "total_entries",
                  "report_entries") if k in scan},
        "extras": scan.get("anomalies", {}),
        "identify": res,
    }


@app.post("/api/batches/{bid}/confirm")
async def api_confirm(bid: str, request: Request):
    payload = await _body(request)
    overrides = payload.get("overrides") or None
    conn = _conn()
    try:
        c = entry.confirm(conn, bid, overrides=overrides, actor="前端")
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"确认失败：{type(e).__name__}: {e}")
    finally:
        conn.close()
    return c


@app.post("/api/batches/{bid}/run")
async def api_run(bid: str, request: Request):
    payload = await _body(request)
    try:
        conc = int(payload.get("concurrency") or 10)
    except (TypeError, ValueError):
        conc = 10
    conn = _conn()
    try:
        if not repo.get_batch(conn, bid):
            raise HTTPException(404, "批次不存在")
    finally:
        conn.close()
    return start_batch_run(bid, min(max(conc, 1), 30))


@app.get("/api/teams/{bid}/{code}")
def api_team_report(bid: str, code: str):
    conn = _conn()
    try:
        t = _get_team(conn, bid, code)
        b = repo.get_batch(conn, bid)
        if not b:
            raise HTTPException(404, "批次不存在")
        return _report_payload(bid, t, b, conn)
    finally:
        conn.close()


def _report_payload(bid: str, t, b, conn=None) -> dict:
    """报告接口返回（人工版优先）。GET / PUT / reset 共用同一形状。"""
    info = reports.verify_report_available(bid, t["code"], t)
    md_path = info["md"]
    ai_md = md_path.read_text(encoding="utf-8") if md_path and md_path.exists() else None
    override = _manual_dict(t)
    brief = editing.ai_brief(md_path)
    rubric = None
    if ai_md is not None:
        try:
            rubric = editing.load_rubric_dict(b["rubric_id"]) if b else None
        except Exception:  # noqa: BLE001
            rubric = None
    human = None
    if ai_md is not None:
        try:
            human = (editing.human_markdown(ai_md, override, rubric, t) if rubric else
                     reports.md_for_human(ai_md, code=t["code"], school=t["school"] or "",
                                          total=t["total"],
                                          date=(t["updated_at"] or "")[:10]))
        except Exception:  # noqa: BLE001  合成失败退回纯 AI 版
            human = reports.md_for_human(ai_md, code=t["code"], school=t["school"] or "",
                                         total=t["total"],
                                         date=(t["updated_at"] or "")[:10])
    keys = ("code", "school", "status", "total", "verify", "font_status",
            "tokens", "steps", "usd", "secs", "error", "manual_by", "manual_at")
    team = {k: t[k] for k in keys}
    team["reviewed"] = bool(override)
    team["title"] = brief.get("title")                 # 作品名称（AI 报告 META；无报告为 null）
    team["ai_total"] = brief.get("ai_total")           # AI 原判总分（不随人工复核变）
    team["scored_at"] = editing.scored_at(conn, t) if conn is not None else None
    out = {
        "batch_id": bid,
        "team": team,
        "report_markdown": human,
        "has_pdf": bool(info["pdf"]),
        "run_dir": str(info["run_dir"]) if info["run_dir"] else None,
        "manual": None,
        "rubric": None,
        "report": None,
        "ai": None,
    }
    if override:
        out["manual"] = {
            "reviewer": override.get("reviewer", "") or "",
            "note": override.get("note", "") or "",
            "at": override.get("at", "") or "",
        }
    if rubric is not None:
        st = rubric.get("structure") or {}
        out["rubric"] = {
            "id": rubric.get("id"),
            "total": rubric.get("total"),
            "bands": st.get("bands") or [],
            "groups": st.get("groups") or [],
            "indicators": st.get("indicators") or [],
        }
    if ai_md is not None:
        try:
            out["report"] = editing.structured(ai_md, override, rubric) if rubric else None
            out["ai"] = editing.ai_struct(ai_md)
        except Exception:  # noqa: BLE001
            pass
    return out


@app.put("/api/teams/{bid}/{code}/report")
def api_team_report_update(bid: str, code: str, payload: dict = Body(...)):
    """人工复核保存：结构化覆盖 → 重算汇总/总分 → 硬校验 → 落库 + 重出 PDF。"""
    conn = _conn()
    try:
        t = _get_team(conn, bid, code)
        b = repo.get_batch(conn, bid)
        if not b:
            raise HTTPException(404, "批次不存在")
        info = reports.verify_report_available(bid, code, t)
        md_path = info["md"]
        if not (md_path and md_path.exists()):
            raise HTTPException(400, "该队还没有评分报告，无法人工复核")
        ai_md = md_path.read_text(encoding="utf-8")
        try:
            rubric = editing.load_rubric_dict(b["rubric_id"])
            override = _manual_dict(t)
            prev_total = editing.structured(ai_md, override, rubric).get("total")
            new_ov = editing.merge_payload(ai_md, override, payload, rubric)
            new_md, total = editing.compose(ai_md, new_ov, rubric, prev_total=prev_total)
            ok, errs, vtotal = editing.validate_md(new_md, b["rubric_id"], t["font_status"])
        except editing.EditError as e:
            raise HTTPException(400, str(e))
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, f"保存失败：{type(e).__name__}: {e}")
        if not ok:
            raise HTTPException(400, "硬校验不通过，未保存：" + "；".join(errs[:8]))
        if vtotal is not None:
            total = vtotal
        # 把同步后的三~七文本存回 override（“七”里的总分已更新为新值）
        new_ov["sections"] = editing.section_texts(new_md)
        at = editing.now_iso()
        new_ov["at"] = at
        new_ov["at"] = at
        repo.set_manual(conn, bid, code, json.dumps(new_ov, ensure_ascii=False),
                        new_ov.get("reviewer", "") or "", at, total, actor="review")
        t2 = _get_team(conn, bid, code)
        human = editing.human_markdown(ai_md, new_ov, rubric, t2, total=total)
        pipeline.render_pdf(md_path, reports.pdf_path(bid, code), text=human)
        return _report_payload(bid, t2, b, conn)
    finally:
        conn.close()


@app.post("/api/teams/{bid}/{code}/report/reset")
def api_team_report_reset(bid: str, code: str):
    """恢复 AI 原判：清人工覆盖 + 用 AI md 重出 PDF。幂等。"""
    conn = _conn()
    try:
        t = _get_team(conn, bid, code)
        b = repo.get_batch(conn, bid)
        if not b:
            raise HTTPException(404, "批次不存在")
        info = reports.verify_report_available(bid, code, t)
        md_path = info["md"]
        if not (md_path and md_path.exists()):
            raise HTTPException(400, "该队还没有评分报告")
        ai_md = md_path.read_text(encoding="utf-8")
        rubric = None
        ai_total = None
        try:
            rubric = editing.load_rubric_dict(b["rubric_id"])
            ai_total = editing.structured(ai_md, None, rubric).get("total")
        except Exception:  # noqa: BLE001
            rubric = None
        repo.clear_manual(conn, bid, code, actor="review", reason="restore_ai", total=ai_total)
        t2 = _get_team(conn, bid, code)
        human = (editing.human_markdown(ai_md, None, rubric, t2) if rubric else
                 reports.md_for_human(ai_md, code=code, school=t2["school"] or "",
                                      total=t2["total"],
                                      date=(t2["updated_at"] or "")[:10]))
        pipeline.render_pdf(md_path, reports.pdf_path(bid, code), text=human)
        return _report_payload(bid, t2, b, conn)
    finally:
        conn.close()


@app.get("/api/batches/{bid}/progress")
def api_progress(bid: str):
    """进度接口：页面自动刷新与外部脚本都用它。"""
    conn = _conn()
    try:
        b = repo.get_batch(conn, bid)
        if not b:
            raise HTTPException(404, "批次不存在")
        s = repo.stats(conn, bid)
        done_rows = sum(1 for t in repo.list_teams(conn, bid)
                        if t["status"] in state.HAS_SCORE)
    finally:
        conn.close()
    e = is_running(bid)
    return {"batch": bid, "status": b["status"], "running": bool(e),
            "elapsed_s": round(time.time() - e["started_at"]) if e else 0,
            "error": (e or {}).get("error"),
            "scored": done_rows, "stats": s}


# ── 接口（给以后的前端/脚本用）───────────────────────────────────────────
@app.get("/healthz")
def healthz():
    return {"ok": True, "db": DB_PATH.exists()}


@app.get("/api/settings")
def api_settings():
    """运行期生效的限额（前端文案用这个，不要写死）。
    改了 GRADER_MAX_UPLOAD_GB 这类环境变量并重启后，这里会跟着变。"""
    return {
        "max_upload_gb": storage.settings.MAX_UPLOAD_GB,
        "min_free_gb": storage.settings.MIN_FREE_GB,
        "max_rubric_pdf_mb": rubrics.MAX_PDF_BYTES // (1024 * 1024),
        "max_rubric_pdf_pages": rubrics.MAX_PAGES,
    }


@app.get("/api/batches")
def api_batches():
    conn = _conn()
    try:
        out = []
        for b in repo.list_batches(conn, limit=100):
            out.append({"id": b["id"], "name": b["name"], "status": b["status"],
                        "event": b["event"], "track": b["track"],
                        "rubric": b["rubric_id"], "fact_version": b["fact_version"],
                        # 列表页要按时间排序/展示，所以这里也要给
                        "created_at": b["created_at"], "updated_at": b["updated_at"],
                        "stats": repo.stats(conn, b["id"])})
        return out
    finally:
        conn.close()


@app.get("/api/batches/{bid}/teams")
def api_teams(bid: str):
    conn = _conn()
    try:
        keys = ("code", "school", "status", "total", "verify", "font_status",
                "words", "tokens", "steps", "usd", "secs", "error",
                "manual_by", "manual_at")
        out = []
        for t in repo.list_teams(conn, bid):
            row = {k: t[k] for k in keys}
            # 报告文件是否存在，让前端能决定要不要显示下载入口（而不是点了才 404）
            row["has_pdf"] = reports.pdf_path(bid, t["code"]).exists()
            row["reviewed"] = bool(t["manual_json"])
            # 作品名称 & AI 原判总分（不随人工复核变）：从 AI 报告 md 读，按 mtime 缓存
            try:
                brief = editing.ai_brief(reports.best_md(bid, t["code"], t))
            except Exception:  # noqa: BLE001
                brief = {"title": None, "ai_total": None}
            row["title"] = brief.get("title")
            row["ai_total"] = brief.get("ai_total")
            out.append(row)
        return out
    finally:
        conn.close()


# ── 评分细则：导入 / 确认 / 启停 ─────────────────────────────────────────
# 契约 B 的 8 个端点；错误统一走全局处理器转成 {"error","detail"}。
@app.get("/api/rubrics")
def api_rubrics(status: str = ""):
    conn = _conn()
    try:
        return rubrics.list_summaries(conn, status=status.strip() or None)
    finally:
        conn.close()


@app.post("/api/rubrics/import")
def api_rubric_import(pdf_file: UploadFile = File(...),
                      name: str = Form(""), event: str = Form(""),
                      track: str = Form(""), edition: str = Form("")):
    fname = pdf_file.filename or "rubric.pdf"
    raw = pdf_file.file.read(rubrics.MAX_PDF_BYTES + 1)
    pdf_file.file.close()
    conn = _conn()
    try:
        return rubrics.import_pdf(conn, raw, fname,
                                  {"name": name, "event": event, "track": track,
                                   "edition": edition})
    except rubrics.RubricError as e:
        raise HTTPException(e.code, str(e))
    finally:
        conn.close()


@app.get("/api/rubrics/{rid}")
def api_rubric(rid: str):
    conn = _conn()
    try:
        return rubrics.detail(conn, rid)
    except rubrics.RubricError as e:
        raise HTTPException(e.code, str(e))
    finally:
        conn.close()


@app.get("/rubrics/{rid}/source.pdf")
def rubric_source_pdf(rid: str, dl: int = 0):
    try:
        p = rubrics.source_pdf_path(rid)
    except rubrics.RubricError as e:
        raise HTTPException(e.code, str(e))
    if not p.is_file():
        raise HTTPException(404, "该细则没有原始 PDF（内置细则没有上传件）")
    disp = "attachment" if dl else "inline"
    return Response(
        p.read_bytes(), media_type="application/pdf",
        headers={"Content-Disposition":
                 f'{disp}; filename="source.pdf"; filename*=UTF-8\'\'{quote(p.name)}'})


@app.put("/api/rubrics/{rid}")
def api_rubric_update(rid: str, payload: dict = Body(...)):
    conn = _conn()
    try:
        return rubrics.update_draft(conn, rid, payload)
    except rubrics.RubricError as e:
        raise HTTPException(e.code, str(e))
    finally:
        conn.close()


@app.post("/api/rubrics/{rid}/confirm")
def api_rubric_confirm(rid: str, payload: dict | None = Body(default=None)):
    conn = _conn()
    try:
        return rubrics.confirm(conn, rid)
    except rubrics.RubricError as e:
        raise HTTPException(e.code, str(e))
    finally:
        conn.close()


@app.post("/api/rubrics/{rid}/archive")
def api_rubric_archive(rid: str, payload: dict = Body(...)):
    archived = bool((payload or {}).get("archived"))
    conn = _conn()
    try:
        return rubrics.set_archived(conn, rid, archived)
    except rubrics.RubricError as e:
        raise HTTPException(e.code, str(e))
    finally:
        conn.close()


@app.delete("/api/rubrics/{rid}")
def api_rubric_delete(rid: str):
    conn = _conn()
    try:
        return rubrics.delete(conn, rid)
    except rubrics.RubricError as e:
        raise HTTPException(e.code, str(e))
    finally:
        conn.close()


def main():
    import argparse

    import uvicorn
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--reload", action="store_true")
    a = ap.parse_args()
    # timeout_keep_alive：前端按 3–5 秒轮询进度，uvicorn 默认 5 秒会关掉空闲连接，
    # 客户端复用旧连接就会拿到 RemoteDisconnected。放宽到 75 秒。
    uvicorn.run("app.web:app", host=a.host, port=a.port, reload=a.reload,
                timeout_keep_alive=75)


if __name__ == "__main__":
    main()
