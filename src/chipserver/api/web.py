"""The web player: static files under /, and sign-in with a session cookie.

The page calls the same Subsonic API as other clients. Instead of putting the password in every
URL, it signs in once: /web/login sets an HttpOnly, SameSite=Strict cookie, and /rest accepts
that cookie when a request carries no `u`. SameSite=Strict keeps other sites from using it.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import os
import secrets
import threading
import time
import urllib.parse
from pathlib import Path

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from ..config import Config

log = logging.getLogger("chipserver")

COOKIE = "chipserver_session"
LIFETIME = 30 * 24 * 3600
STATIC = Path(__file__).resolve().parent.parent / "web"


class Sessions:
    def __init__(self, cfg: Config, users):
        self.cfg = cfg
        self.users = users          # users.Users
        path = cfg.data_dir / "web-secret"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(secrets.token_hex(32))
        self.secret = path.read_text().strip().encode()
        self.setup_lock = threading.Lock()
        self._setup_code: str | None = None
        if self.needs_setup():
            self.setup_code        # logs it

    # ---- first run ----------------------------------------------------------------------

    def needs_setup(self) -> bool:
        """No admin yet (and not open mode): the web player asks for one."""
        return not self.cfg.open and not self.users.any_admin()

    @property
    def setup_code(self) -> str:
        """Needed to create the first admin from another computer, so whoever finds a fresh server
        on the network first can't take it over. Printed where the server's output goes."""
        if self._setup_code is None:
            self._setup_code = "-".join(secrets.token_hex(2).upper() for _ in range(3))
            log.warning("First run: open the web player and create the admin account. On this computer "
                        "no code is needed; from another one, the setup code is %s", self._setup_code)
        return self._setup_code

    @staticmethod
    def is_local(request: Request) -> bool:
        """From this computer, and not through a reverse proxy (which would also look local)."""
        h = request.headers
        if any(k in h for k in ("x-forwarded-for", "forwarded", "x-real-ip")):
            return False
        return bool(request.client) and request.client.host in ("127.0.0.1", "::1", "localhost")

    def _sig(self, user: str, expires: int) -> str:
        # the account's session key (its password, for config users) is part of the signature, so
        # changing the password or deleting the account ends every session
        a = self.users.get(user)
        msg = f"{user}\n{expires}\n{a.session_key if a else ''}".encode()
        return hmac.new(self.secret, msg, hashlib.sha256).hexdigest()

    def make(self, user: str) -> str:
        expires = int(time.time()) + LIFETIME
        return f"{urllib.parse.quote(user)}:{expires}:{self._sig(user, expires)}"

    def user(self, request: Request):
        """The signed-in user (a users.Who), or None."""
        from ..users import Who
        name = self._cookie_user(request)
        if name:
            a = self.users.get(name)
            if a:
                return Who(a)
        return Who(self.users.open_account()) if self.cfg.open else None

    def _cookie_user(self, request: Request) -> str | None:
        value = request.cookies.get(COOKIE)
        if not value:
            return None
        try:
            name, expires, sig = value.rsplit(":", 2)
            name, expires = urllib.parse.unquote(name), int(expires)
        except ValueError:
            return None
        if expires < time.time() or not self.users.get(name):
            return None
        return name if hmac.compare_digest(sig, self._sig(name, expires)) else None

    def check_password(self, name: str, password: str) -> bool:
        # the account password only: app passwords are for apps, not the web player
        return self.users.check_password(name, password, apps=False) is not None


def routes(sessions: Sessions, api=None):
    async def login(request: Request) -> Response:
        body = (await request.body()).decode("utf-8", "replace")
        form = dict(urllib.parse.parse_qsl(body))
        name, password = form.get("username", ""), form.get("password", "")
        if not sessions.check_password(name, password):
            await asyncio.sleep(1)       # slows down guessing
            return JSONResponse({"error": "Wrong user name or password"}, status_code=401)
        sso = sessions.cfg.sso
        if sso and not sso.local_login and sessions.users.get(name).origin == "web":
            return JSONResponse({"error": f"Sign in with {sso.name}"}, status_code=403)
        return signed_in(request, name)

    def signed_in(request: Request, name: str) -> Response:
        r = JSONResponse({"user": name})
        r.set_cookie(COOKIE, sessions.make(name), max_age=LIFETIME, httponly=True, samesite="strict",
                     secure=request.url.scheme == "https", path="/")
        return r

    async def setup(request: Request) -> Response:
        """First run: create the admin account (no admin yet, and not open mode)."""
        from ..users import UserError
        try:
            body = await request.json()
        except ValueError:
            return JSONResponse({"error": "Send JSON"}, status_code=400)
        with sessions.setup_lock:
            if not sessions.needs_setup():
                return JSONResponse({"error": "This server is already set up. Sign in instead."}, status_code=409)
            if not sessions.is_local(request):
                code = str(body.get("code") or "").strip().upper().replace(" ", "")
                if not hmac.compare_digest(code.encode(), sessions.setup_code.encode()):
                    await asyncio.sleep(1)
                    return JSONResponse({"error": "That setup code isn't right. It's in the server's output "
                                                  "(the terminal or log where it was started)."}, status_code=403)
            if body.get("password") != body.get("confirm", body.get("password")):
                return JSONResponse({"error": "The passwords don't match"}, status_code=400)
            try:
                sessions.users.create(body.get("name"), body.get("password") or "", admin=True)
            except UserError as e:
                return JSONResponse({"error": str(e)}, status_code=400)
            sessions._setup_code = None
        log.info("first run: admin account %s created", body.get("name"))
        return signed_in(request, body["name"].strip())

    async def logout(request: Request) -> Response:
        r = JSONResponse({})
        r.delete_cookie(COOKIE, path="/")
        return r

    async def me(request: Request) -> Response:
        user = sessions.user(request)
        sso = sessions.cfg.sso
        login = {"sso_provider": {"name": sso.name} if sso else None, "local_login": not sso or sso.local_login}
        if not user:
            if sessions.needs_setup():
                return JSONResponse({"user": None, "open": False, "setup": True,
                                     "setup_needs_code": not sessions.is_local(request), **login})
            return JSONResponse({"user": None, "open": sessions.cfg.open, **login})
        return JSONResponse({"user": str(user), "open": sessions.cfg.open, **login, **user.account.public()})

    async def play(request: Request) -> Response:
        """How the page should play a track: in the browser with libopenmpt (modules), or
        through /rest/stream (everything else, and recordings preferred over a module)."""
        user = sessions.user(request)
        if not user:
            return JSONResponse({"error": "Not signed in"}, status_code=401)
        from starlette.concurrency import run_in_threadpool
        from . import streaming
        from .responses import ApiError
        try:
            track, path, render = await run_in_threadpool(api.file_paths, request.path_params["id"])
            plan = api.renderers.plan(track, path, render)
        except (ApiError, streaming.NotPlayable) as e:
            return JSONResponse({"engine": "server", "error": str(e)})
        # in the browser means fetching the original file, so it needs that right
        if plan.tag == "openmpt" and path.startswith(api.paths[track["source"]]) and user.account.dl_original:
            return JSONResponse({"engine": "openmpt", "subsong": track["subsong"] or 0,
                                 "size": os.path.getsize(path)})
        return JSONResponse({"engine": "server"})

    return login, logout, me, play, setup
