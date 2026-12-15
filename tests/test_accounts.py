"""Users, rights, app passwords and SSO sign-in."""

import base64
import hashlib
import json
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from starlette.testclient import TestClient

from chipserver import classify, config, db, scanner
from chipserver.api.app import create_app

from test_api import make_mod


def rest(client, method, user, pw, **params):
    s = "salt42"
    q = {"u": user, "t": hashlib.md5((pw + s).encode()).hexdigest(), "s": s, "v": "1.16.1", "c": "t", "f": "json", **params}
    return client.get(f"/rest/{method}", params=q)


def body(r):
    return r.json()["subsonic-response"]


@pytest.fixture()
def env(tmp_path):
    lib = tmp_path / "music" / "G"
    lib.mkdir(parents=True)
    (lib / "song.mod").write_bytes(make_mod("a song"))
    cfg_path = tmp_path / "chipserver.toml"
    cfg_path.write_text(f'data_dir = "{tmp_path / "data"}"\n'
                        '[[user]]\nname = "root"\npassword = "rootpass1"\nadmin = true\n'
                        f'[[source]]\nname = "m"\npath = "{tmp_path / "music"}"\nkind = "collection"\n')
    cfg = config.load(cfg_path)
    scanner.scan(cfg)
    classify.build(db.connect(cfg.db_path), cfg)
    return cfg_path, cfg


def web_login(client, name, pw):
    return client.post("/web/login", data={"username": name, "password": pw})


def test_admin_makes_users_with_rights(env):
    cfg_path, cfg = env
    c = TestClient(create_app(cfg))
    assert web_login(c, "root", "rootpass1").status_code == 200
    r = c.post("/web/admin/users/create", json={"name": "kid", "password": "kidpass12", "dl_original": False,
                                                 "dl_rendered": True, "public_playlists": False, "admin": False})
    assert r.status_code == 200, r.text
    assert c.post("/web/admin/users/create", json={"name": "kid", "password": "kidpass12"}).status_code == 400
    assert c.post("/web/admin/users/update", json={"name": "root", "admin": False}).status_code == 400   # config user
    names = [u["name"] for u in c.get("/web/admin/users").json()["users"]]
    assert names == ["root", "kid"]

    sid = body(rest(c, "search3", "kid", "kidpass12", query="song"))["searchResult3"]["song"][0]["id"]
    assert body(rest(c, "download", "kid", "kidpass12", id=sid))["error"]["code"] == 50          # no originals
    assert rest(c, "stream", "kid", "kidpass12", id=sid).status_code == 200                       # can listen
    u = body(rest(c, "getUser", "kid", "kidpass12"))["user"]
    assert u["downloadRole"] and not u["adminRole"]
    assert body(rest(c, "getUsers", "kid", "kidpass12"))["error"]["code"] == 50
    assert body(rest(c, "startScan", "kid", "kidpass12"))["error"]["code"] == 50
    pid = body(rest(c, "createPlaylist", "kid", "kidpass12", name="mine", songId=sid))["playlist"]["id"]
    assert body(rest(c, "updatePlaylist", "kid", "kidpass12", playlistId=pid, public="true"))["error"]["code"] == 50

    # the kid's own web session sees the rights; the admin page is closed to them
    k = TestClient(create_app(config.load(cfg_path)))
    assert web_login(k, "kid", "kidpass12").status_code == 200
    me = k.get("/web/me").json()
    assert me["dl_original"] is False and me["admin"] is False
    assert k.get("/web/admin/users").status_code == 403
    assert k.get("/web/play/" + sid).json()["engine"] == "server"     # in-browser play needs the original

    # changing a password signs out other sessions
    assert c.post("/web/admin/users/update", json={"name": "kid", "password": "newpass123"}).status_code == 200
    assert k.get("/web/me").json()["user"] is None
    assert c.post("/web/admin/users/delete", json={"name": "kid"}).status_code == 200


def test_app_passwords_are_read_only(env):
    cfg_path, cfg = env
    c = TestClient(create_app(cfg))
    web_login(c, "root", "rootpass1")
    c.post("/web/admin/users/create", json={"name": "ann", "password": "annpass123"})
    a = TestClient(create_app(config.load(cfg_path)))
    web_login(a, "ann", "annpass123")
    secret = a.post("/web/account/app-passwords/create", json={"label": "Feishin"}).json()["secret"]
    assert body(rest(a, "ping", "ann", secret))["status"] == "ok"
    sid = body(rest(a, "search3", "ann", secret, query="song"))["searchResult3"]["song"][0]["id"]
    assert rest(a, "download", "ann", secret, id=sid).status_code == 200            # within ann's rights
    assert body(rest(a, "star", "ann", secret, id=sid))["error"]["code"] == 50
    assert body(rest(a, "createPlaylist", "ann", secret, name="x"))["error"]["code"] == 50
    assert body(rest(a, "scrobble", "ann", secret, id=sid))["status"] == "ok"        # plays still count
    assert body(rest(a, "star", "ann", "annpass123", id=sid))["status"] == "ok"      # the real password can
    assert web_login(TestClient(create_app(config.load(cfg_path))), "ann", secret).status_code == 401   # not for the web
    apps = a.get("/web/account").json()["app_passwords"]
    assert apps[0]["label"] == "Feishin" and apps[0]["last_used"]
    a.post("/web/account/app-passwords/revoke", json={"id": apps[0]["id"]})
    assert body(rest(a, "ping", "ann", secret))["error"]["code"] == 40


# ---- SSO against a fake OpenID Connect provider -----------------------------------------------

def _jwt(claims):
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    return f"{enc({'alg': 'RS256'})}.{enc(claims)}.sig"


@pytest.fixture()
def provider():
    state = {"nonce": None, "groups": ["chipserver admins"], "sub": "abc-123", "username": "sam"}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, d):
            raw = json.dumps(d).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            base = f"http://127.0.0.1:{self.server.server_port}"
            if self.path.endswith("/.well-known/openid-configuration"):
                self._json({"issuer": base + "/app/", "authorization_endpoint": base + "/authorize",
                            "token_endpoint": base + "/token", "userinfo_endpoint": base + "/userinfo"})
            elif self.path == "/userinfo":
                self._json({"sub": state["sub"], "preferred_username": state["username"],
                            "email": "sam@example.test", "groups": state["groups"]})

        def do_POST(self):
            form = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode()))
            assert form["code"] == "good-code" and form["code_verifier"]
            base = f"http://127.0.0.1:{self.server.server_port}"
            self._json({"access_token": "at", "id_token": _jwt({
                "iss": base + "/app/", "aud": "chipserver", "sub": state["sub"], "exp": time.time() + 300,
                "nonce": state["nonce"]})})

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv, state
    srv.shutdown()


def test_sso_sign_in_makes_an_account(env, provider, tmp_path):
    cfg_path, _ = env
    srv, state = provider
    cfg_path.write_text(cfg_path.read_text() + f'[sso]\nname = "authentik"\nissuer = "http://127.0.0.1:{srv.server_port}/app/"\n'
                        'client_id = "chipserver"\nclient_secret = "s3cret"\nadmin_group = "chipserver admins"\n')
    c = TestClient(create_app(config.load(cfg_path)))
    assert c.get("/web/me").json()["sso_provider"] == {"name": "authentik"}
    r = c.get("/web/sso/login", follow_redirects=False)
    assert r.status_code == 302
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(r.headers["location"]).query))
    assert q["client_id"] == "chipserver" and q["code_challenge_method"] == "S256"
    state["nonce"] = q["nonce"]
    assert c.get("/web/sso/callback", params={"code": "good-code", "state": "wrong"}).status_code == 400
    r = c.get("/web/sso/callback", params={"code": "good-code", "state": q["state"]})
    assert r.status_code == 200 and "refresh" in r.text
    me = c.get("/web/me").json()
    assert me["user"] == "sam" and me["sso"] and me["admin"] is True and me["has_password"] is False
    # an SSO account has no password for Subsonic apps: it makes app passwords
    secret = c.post("/web/account/app-passwords/create", json={"label": "Tempus"}).json()["secret"]
    assert body(rest(c, "ping", "sam", secret))["status"] == "ok"
    # leaving the admin group at the provider takes admin away at the next sign-in
    state["groups"] = []
    r = c.get("/web/sso/login", follow_redirects=False)
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(r.headers["location"]).query))
    state["nonce"] = q["nonce"]
    c.get("/web/sso/callback", params={"code": "good-code", "state": q["state"]})
    assert c.get("/web/me").json()["admin"] is False
