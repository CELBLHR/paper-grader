# -*- coding: utf-8 -*-
"""演示用登录：一个共享口令 + 签名 Cookie 会话。

为什么要有：参赛作品是未公开材料，任何人知道 IP 就能看到全部论文与分数，这是硬伤。
为什么先做最简：**演示够用**。正式上线再换账号体系（见 README 的 M1/M2/M3 路线）。

口令来源（优先级从高到低）：
    1. 环境变量 `GRADER_WEB_PASSWORD`
    2. `service/.password` 文件（一行）
    3. 内置默认值 `demo2026`（**仅用于演示，正式部署必须设环境变量或写文件**）

Cookie 用 Starlette 的 SessionMiddleware 做签名，密钥同样可用 `GRADER_WEB_SECRET` 覆盖；
不设时由口令派生——重启不会踢人，但换口令等于全员下线（这正是想要的行为）。
"""

import hashlib
import os
import secrets
from pathlib import Path

from starlette.middleware.sessions import SessionMiddleware

DEFAULT_PASSWORD = "demo2026"
SERVICE_DIR = Path(__file__).resolve().parent.parent
COOKIE_NAME = "grader_session"
# 会话时长：默认 12 小时（原为 7 天）。演示场景下"忘记退出"的暴露面比"少登一次"更值得防。
# 可用 GRADER_SESSION_HOURS 覆盖；改口令仍会让所有旧会话立即失效（密钥由口令派生）。
SESSION_HOURS = int(os.environ.get("GRADER_SESSION_HOURS") or 12)
PUBLIC_PREFIXES = ("/static", "/app")   # /app = 前端静态产物，要能先加载出来才能显示登录页
# 登录相关本身必须放行；/api/me 要能如实报告"未登录"，也放行
PUBLIC_PATHS = ("/login", "/api/login", "/api/logout", "/api/me", "/healthz")


def _read_password() -> str:
    env = os.environ.get("GRADER_WEB_PASSWORD")
    if env:
        return env.strip()
    f = SERVICE_DIR / ".password"
    if f.exists():
        return f.read_text(encoding="utf-8").strip()
    return DEFAULT_PASSWORD


PASSWORD = _read_password()
_IS_DEFAULT = PASSWORD == DEFAULT_PASSWORD


def _secret_key() -> str:
    env = os.environ.get("GRADER_WEB_SECRET")
    if env:
        return env.strip()
    # 由口令派生：换了口令，旧会话自然失效
    return hashlib.sha256(("grader-web:" + PASSWORD).encode()).hexdigest()


SECRET_KEY = _secret_key()


def check(password: str) -> bool:
    """常数时间比较，避免时序侧信道。"""
    return secrets.compare_digest((password or "").strip(), PASSWORD)


def is_public(path: str) -> bool:
    return path in PUBLIC_PATHS or any(path.startswith(p) for p in PUBLIC_PREFIXES)


def using_default_password() -> bool:
    """启动时用来提示"你还在用默认口令"。"""
    return _IS_DEFAULT


class AuthMiddleware:
    """未登录时：页面跳登录页，接口返回 401。

    必须放在 SessionMiddleware **内侧**（先 add 这个，再 add SessionMiddleware），
    否则读不到 `request.session`。
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        path = scope.get("path", "/")
        if is_public(path):
            return await self.app(scope, receive, send)

        session = scope.get("session") or {}
        if session.get("auth"):
            return await self.app(scope, receive, send)

        if path.startswith("/api/"):
            from starlette.responses import JSONResponse
            resp = JSONResponse({"error": "未登录"}, status_code=401)
        else:
            from starlette.responses import RedirectResponse
            nxt = path
            resp = RedirectResponse(f"/login?next={nxt}", status_code=303)
        return await resp(scope, receive, send)


def install(app) -> None:
    """按正确顺序挂中间件：Auth 在内，Session 在外。"""
    app.add_middleware(AuthMiddleware)
    app.add_middleware(SessionMiddleware, secret_key=SECRET_KEY,
                       session_cookie=COOKIE_NAME, max_age=SESSION_HOURS * 3600,
                       same_site="lax", https_only=False)
