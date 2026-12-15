"""The web player: static files under /, and sign-in with a session cookie.

The page calls the same Subsonic API as other clients. Instead of putting the password in every
URL, it signs in once: /web/login sets an HttpOnly, SameSite=Strict cookie, and /rest accepts
that cookie when a request carries no `u`. SameSite=Strict keeps other sites from using it.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import os
import secrets
import time
import urllib.parse
from pathlib import Path

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from ..config import Config

COOKIE = "chipserver_session"
LIFETIME = 30 * 24 * 3600
STATIC = Path(__file__).resolve().parent.parent / "web"


class Sessions:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.users = {u.name: u for u in cfg.users}
        path = cfg.data_dir / "web-secret"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(secrets.token_hex(32))
        self.secret = path.read_text().strip().encode()

    def _sig(self, user: str, expires: int) -> str:
        # the password is part of the signature, so changing it ends every session
        pw = self.users[user].password if user in self.users else ""
        msg = f"{user}\n{expires}\n{pw}".encode()
        return hmac.new(self.secret, msg, hashlib.sha256).hexdigest()

    def make(self, user: str) -> str:
        expires = int(time.time()) + LIFETIME
        return f"{urllib.parse.quote(user)}:{expires}:{self._sig(user, expires)}"

    def user(self, request: Request) -> str | None:
        name = self._cookie_user(request)
        return name or ("guest" if self.cfg.open else None)

    def _cookie_user(self, request: Request) -> str | None:
        value = request.cookies.get(COOKIE)
        if not value:
            return None
        try:
            name, expires, sig = value.rsplit(":", 2)
            name, expires = urllib.parse.unquote(name), int(expires)
        except ValueError:
            return None
        if expires < time.time() or (name not in self.users and not self.cfg.open):
            return None
        return name if hmac.compare_digest(sig, self._sig(name, expires)) else None

    def check_password(self, name: str, password: str) -> bool:
        u = self.users.get(name)
        return bool(u) and hmac.compare_digest(u.password.encode(), password.encode())


def routes(sessions: Sessions, api=None):
    async def login(request: Request) -> Response:
        body = (await request.body()).decode("utf-8", "replace")
        form = dict(urllib.parse.parse_qsl(body))
        name, password = form.get("username", ""), form.get("password", "")
        if not sessions.check_password(name, password):
            await asyncio.sleep(1)       # slows down guessing
            return JSONResponse({"error": "Wrong user name or password"}, status_code=401)
        r = JSONResponse({"user": name})
        r.set_cookie(COOKIE, sessions.make(name), max_age=LIFETIME, httponly=True, samesite="strict",
                     secure=request.url.scheme == "https", path="/")
        return r

    async def logout(request: Request) -> Response:
        r = JSONResponse({})
        r.delete_cookie(COOKIE, path="/")
        return r

    async def me(request: Request) -> Response:
        user = sessions.user(request)
        if not user:
            return JSONResponse({"user": None, "open": sessions.cfg.open})
        u = sessions.users.get(user)
        return JSONResponse({"user": user, "open": sessions.cfg.open,
                             "admin": sessions.cfg.open or bool(u and u.admin)})

    async def play(request: Request) -> Response:
        """How the page should play a track: in the browser with libopenmpt (modules), or
        through /rest/stream (everything else, and recordings preferred over a module)."""
        if not sessions.user(request):
            return JSONResponse({"error": "Not signed in"}, status_code=401)
        from starlette.concurrency import run_in_threadpool
        from . import streaming
        from .responses import ApiError
        try:
            track, path, render = await run_in_threadpool(api.file_paths, request.path_params["id"])
            plan = api.renderers.plan(track, path, render)
        except (ApiError, streaming.NotPlayable) as e:
            return JSONResponse({"engine": "server", "error": str(e)})
        if plan.tag == "openmpt" and path.startswith(api.paths[track["source"]]):   # not an unwrapped copy
            return JSONResponse({"engine": "openmpt", "subsong": track["subsong"] or 0,
                                 "size": os.path.getsize(path)})
        return JSONResponse({"engine": "server"})

    return login, logout, me, play
