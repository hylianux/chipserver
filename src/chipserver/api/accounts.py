"""Web endpoints for accounts: the admin Users page, each user's Account page (password, app
passwords), and signing in through an OpenID Connect provider such as authentik.

SSO: authorization code flow with PKCE and a nonce. The ID token comes straight from the
provider's token endpoint over HTTPS, which OpenID Connect allows in place of checking its
signature (Core 1.0, 3.1.3.7); its issuer, audience, expiry and nonce are checked. Groups (for
`admin_group`) come from the ID token or the userinfo endpoint.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import logging
import secrets
import time
import urllib.parse
import urllib.request

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
import urllib.error
from starlette.routing import Route

from ..users import RIGHTS, UserError

log = logging.getLogger(__name__)
SSO_COOKIE = "chipserver_sso"
UA = {"User-Agent": "chipserver"}


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def routes(api, sessions) -> list:
    users = api.users
    cfg = api.cfg

    def signed_in(request: Request):
        user = sessions.user(request)
        if not user:
            return None, JSONResponse({"error": "Not signed in"}, status_code=401)
        return user, None

    def admin(request: Request):
        user, err = signed_in(request)
        if err:
            return None, err
        if not user.account.admin:
            return None, JSONResponse({"error": "Only admins can manage users"}, status_code=403)
        return user, None

    def safe(fn):
        async def wrapped(request: Request) -> Response:
            try:
                return await fn(request)
            except UserError as e:
                return JSONResponse({"error": str(e)}, status_code=400)
            except Exception as e:  # noqa: BLE001
                log.exception("%s failed", request.url.path)
                return JSONResponse({"error": f"{type(e).__name__}: {e}"}, status_code=500)
        return wrapped

    # ---- admin: users -------------------------------------------------------------------

    async def list_users(request: Request) -> Response:
        user, err = admin(request)
        if err:
            return err
        accounts = await run_in_threadpool(users.all)
        return JSONResponse({"users": [a.public() for a in accounts], "rights": list(RIGHTS),
                             "sso": {"name": cfg.sso.name, "create_users": cfg.sso.create_users,
                                     "admin_group": cfg.sso.admin_group} if cfg.sso else None})

    async def create_user(request: Request) -> Response:
        user, err = admin(request)
        if err:
            return err
        b = await request.json()
        a = await run_in_threadpool(lambda: users.create(
            b.get("name", ""), b.get("password") or "", **{k: bool(b.get(k, k != "admin")) for k in RIGHTS}))
        return JSONResponse(a.public())

    async def update_user(request: Request) -> Response:
        user, err = admin(request)
        if err:
            return err
        b = await request.json()
        changes = {k: b[k] for k in RIGHTS if k in b}
        if b.get("password"):
            changes["password"] = b["password"]
        a = await run_in_threadpool(lambda: users.update(b.get("name", ""), **changes))
        return JSONResponse(a.public())

    async def delete_user(request: Request) -> Response:
        user, err = admin(request)
        if err:
            return err
        name = (await request.json()).get("name", "")
        if name == str(user):
            return JSONResponse({"error": "You can't delete yourself"}, status_code=400)
        await run_in_threadpool(users.delete, name)
        return JSONResponse({})

    # ---- your account -------------------------------------------------------------------

    async def account(request: Request) -> Response:
        user, err = signed_in(request)
        if err:
            return err
        a = user.account
        apps = await run_in_threadpool(users.app_passwords, a.name) if a.origin == "web" else []
        return JSONResponse({**a.public(), "app_passwords": apps})

    async def change_password(request: Request) -> Response:
        user, err = signed_in(request)
        if err:
            return err
        b = await request.json()
        a = user.account
        if a.origin != "web":
            return JSONResponse({"error": "Your account is set in the config file; change its password there"}, status_code=400)
        if a.password and not hmac.compare_digest(a.password.encode(), str(b.get("current", "")).encode()):
            return JSONResponse({"error": "Your current password isn't right"}, status_code=400)
        new = await run_in_threadpool(lambda: users.update(a.name, password=b.get("password", "")))
        r = JSONResponse({})
        set_session(r, request, new.name)      # the old session ended with the new key
        return r

    async def create_app_password(request: Request) -> Response:
        user, err = signed_in(request)
        if err:
            return err
        label = (await request.json()).get("label", "")
        secret = await run_in_threadpool(users.create_app_password, user.account.name, label)
        return JSONResponse({"secret": secret, "user": user.account.name})

    async def revoke_app_password(request: Request) -> Response:
        user, err = signed_in(request)
        if err:
            return err
        await run_in_threadpool(users.revoke_app_password, user.account.name, (await request.json()).get("id", ""))
        return JSONResponse({})

    # ---- SSO ----------------------------------------------------------------------------

    def set_session(response: Response, request: Request, name: str) -> None:
        from .web import COOKIE, LIFETIME
        response.set_cookie(COOKIE, sessions.make(name), max_age=LIFETIME, httponly=True, samesite="strict",
                            secure=request.url.scheme == "https", path="/")

    discovery_cache: dict = {}

    def discovery() -> dict:
        hit = discovery_cache.get(cfg.sso.issuer)      # by issuer: it can change in Settings
        if hit and hit[0] > time.time():
            return hit[1]
        url = urllib.parse.urljoin(cfg.sso.issuer, ".well-known/openid-configuration")
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=10) as r:
            doc = json.load(r)
        discovery_cache[cfg.sso.issuer] = (time.time() + 3600, doc)
        return doc

    def redirect_uri(request: Request) -> str:
        base = cfg.sso.public_url or str(request.base_url).rstrip("/")
        return base + "/web/sso/callback"

    def sign(data: dict) -> str:
        body = _b64(json.dumps(data).encode())
        return body + "." + hmac.new(sessions.secret, body.encode(), hashlib.sha256).hexdigest()

    def unsign(value: str) -> dict | None:
        try:
            body, sig = value.rsplit(".", 1)
        except ValueError:
            return None
        if not hmac.compare_digest(sig, hmac.new(sessions.secret, body.encode(), hashlib.sha256).hexdigest()):
            return None
        data = json.loads(_unb64(body))
        return data if data.get("exp", 0) > time.time() else None

    def page(message: str, status: int = 400) -> HTMLResponse:
        return HTMLResponse(f"""<!doctype html><meta charset=utf-8><title>chipserver</title>
<body style="font-family:system-ui;background:#111318;color:#e8eaef;display:grid;place-items:center;height:90vh">
<div><p>{html.escape(message)}</p><p><a style="color:#5fd7a8" href="/">Back to chipserver</a></p></div>""", status_code=status)

    async def sso_login(request: Request) -> Response:
        if not cfg.sso:
            return page("Single sign-on isn't set up on this server.", 404)
        try:
            doc = await run_in_threadpool(discovery)
        except Exception as e:  # noqa: BLE001
            log.warning("SSO discovery failed: %s", e)
            return page(f"Couldn't reach {cfg.sso.name}: {e}", 502)
        verifier = secrets.token_urlsafe(48)
        state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        q = urllib.parse.urlencode({
            "response_type": "code", "client_id": cfg.sso.client_id, "redirect_uri": redirect_uri(request),
            "scope": cfg.sso.scopes, "state": state, "nonce": nonce,
            "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest()), "code_challenge_method": "S256"})
        r = RedirectResponse(f"{doc['authorization_endpoint']}?{q}", status_code=302)
        # lax: the provider sends the browser back with a top-level GET, which strict would drop
        r.set_cookie(SSO_COOKIE, sign({"state": state, "nonce": nonce, "verifier": verifier, "exp": time.time() + 600}),
                     max_age=600, httponly=True, samesite="lax", secure=request.url.scheme == "https", path="/web/sso")
        return r

    def finish(request: Request, code: str, flow: dict) -> str:
        """Code -> tokens -> claims -> account name. Raises ValueError with a message for the user."""
        doc = discovery()
        body = urllib.parse.urlencode({"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri(request),
                                       "client_id": cfg.sso.client_id, "client_secret": cfg.sso.client_secret,
                                       "code_verifier": flow["verifier"]}).encode()
        req = urllib.request.Request(doc["token_endpoint"], data=body, headers={
            **UA, "Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                tokens = json.load(r)
        except urllib.error.HTTPError as e:
            raise ValueError(f"{cfg.sso.name} refused the sign-in ({e.code}): {e.read()[:200].decode('utf-8', 'replace')}")
        try:
            claims = json.loads(_unb64(tokens["id_token"].split(".")[1]))
        except (KeyError, IndexError, ValueError):
            raise ValueError(f"{cfg.sso.name} sent no usable ID token")
        aud = claims.get("aud")
        if (claims.get("iss", "").rstrip("/") != doc.get("issuer", cfg.sso.issuer).rstrip("/")
                or cfg.sso.client_id not in (aud if isinstance(aud, list) else [aud])
                or claims.get("exp", 0) < time.time() - 60 or claims.get("nonce") != flow["nonce"]):
            raise ValueError("The ID token didn't check out (issuer, audience, expiry or nonce)")
        info = dict(claims)
        if doc.get("userinfo_endpoint") and tokens.get("access_token"):
            try:
                ureq = urllib.request.Request(doc["userinfo_endpoint"], headers={**UA, "Authorization": f"Bearer {tokens['access_token']}"})
                with urllib.request.urlopen(ureq, timeout=10) as r:
                    extra = json.load(r)
                if extra.get("sub") == claims.get("sub"):
                    info.update(extra)
            except Exception as e:  # noqa: BLE001
                log.warning("SSO userinfo failed: %s", e)
        if not info.get("sub"):
            raise ValueError("The provider didn't say who you are (no subject)")
        groups = info.get(cfg.sso.groups_claim) or []
        is_admin = (cfg.sso.admin_group in groups) if cfg.sso.admin_group else None
        a = users.sso_account(str(info["sub"]), info.get("preferred_username") or info.get("nickname") or info.get("name", ""),
                              info.get("email"), is_admin, cfg.sso.create_users)
        if not a:
            raise ValueError("There's no account for you here yet. Ask an admin to let you in.")
        return a.name

    async def sso_callback(request: Request) -> Response:
        if not cfg.sso:
            return page("Single sign-on isn't set up on this server.", 404)
        q = request.query_params
        if q.get("error"):
            return page(f"{cfg.sso.name} said: {q.get('error_description') or q['error']}")
        flow = unsign(request.cookies.get(SSO_COOKIE, ""))
        if not flow or not q.get("code") or not hmac.compare_digest(flow["state"], q.get("state", "")):
            return page("That sign-in link expired or didn't come from here. Try again.")
        try:
            name = await run_in_threadpool(finish, request, q["code"], flow)
        except ValueError as e:
            return page(str(e))
        except Exception as e:  # noqa: BLE001
            log.exception("SSO sign-in failed")
            return page(f"Sign-in failed: {e}", 502)
        # Arriving from the provider is a cross-site navigation, so a SameSite=Strict cookie isn't
        # sent on it or on a redirect from it; a page of our own that moves on is same-site.
        r = HTMLResponse('<!doctype html><meta charset=utf-8><meta http-equiv="refresh" content="0;url=/">'
                         '<title>chipserver</title><a href="/">Continue</a>')
        r.delete_cookie(SSO_COOKIE, path="/web/sso")
        set_session(r, request, name)
        return r

    s = safe
    return [
        Route("/web/admin/users", s(list_users)),
        Route("/web/admin/users/create", s(create_user), methods=["POST"]),
        Route("/web/admin/users/update", s(update_user), methods=["POST"]),
        Route("/web/admin/users/delete", s(delete_user), methods=["POST"]),
        Route("/web/account", s(account)),
        Route("/web/account/password", s(change_password), methods=["POST"]),
        Route("/web/account/app-passwords/create", s(create_app_password), methods=["POST"]),
        Route("/web/account/app-passwords/revoke", s(revoke_app_password), methods=["POST"]),
        Route("/web/sso/login", sso_login),
        Route("/web/sso/callback", sso_callback),
    ]
