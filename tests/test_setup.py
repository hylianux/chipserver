"""First run (create the admin in the web player) and settings changed in the web player."""

import json

from starlette.testclient import TestClient

from chipserver import config
from chipserver.api.app import create_app

LOCAL = ("127.0.0.1", 50000)
REMOTE = ("192.168.1.50", 50000)


def fresh(tmp_path, monkeypatch, toml: str | None = None):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CHIPSERVER_CONFIG", raising=False)
    monkeypatch.setenv("CHIPSERVER_DATA", str(tmp_path / "data"))
    if toml is not None:
        (tmp_path / "chipserver.toml").write_text(toml)
    return config.load()


def test_no_config_file_needed(tmp_path, monkeypatch):
    cfg = fresh(tmp_path, monkeypatch)
    assert cfg.config_path is None and cfg.data_dir == tmp_path / "data" and not cfg.users and not cfg.open


def test_first_run_from_this_computer(tmp_path, monkeypatch):
    cfg = fresh(tmp_path, monkeypatch)
    c = TestClient(create_app(cfg), client=LOCAL)
    me = c.get("/web/me").json()
    assert me["setup"] is True and me["setup_needs_code"] is False
    assert c.post("/web/setup", json={"name": "boss", "password": "short", "confirm": "short"}).status_code == 400
    assert c.post("/web/setup", json={"name": "boss", "password": "longenough", "confirm": "different1"}).status_code == 400
    r = c.post("/web/setup", json={"name": "boss", "password": "longenough", "confirm": "longenough"})
    assert r.status_code == 200, r.text
    me = c.get("/web/me").json()                      # signed in straight away, as an admin
    assert me["user"] == "boss" and me["admin"] is True and "setup" not in me
    # only once
    other = TestClient(create_app(cfg), client=LOCAL)
    assert other.get("/web/me").json().get("setup") is None
    assert other.post("/web/setup", json={"name": "thief", "password": "longenough"}).status_code == 409
    assert other.post("/web/login", data={"username": "boss", "password": "longenough"}).status_code == 200


def test_first_run_from_elsewhere_needs_the_code(tmp_path, monkeypatch):
    cfg = fresh(tmp_path, monkeypatch)
    app = create_app(cfg)
    c = TestClient(app, client=REMOTE)
    assert c.get("/web/me").json()["setup_needs_code"] is True
    body = {"name": "boss", "password": "longenough", "confirm": "longenough"}
    assert c.post("/web/setup", json={**body, "code": "NOPE-NOPE-NOPE"}).status_code == 403
    assert c.post("/web/setup", json=body).status_code == 403
    # a reverse proxy on the same computer doesn't count as local
    proxied = TestClient(app, client=LOCAL)
    assert proxied.post("/web/setup", json=body, headers={"X-Forwarded-For": "203.0.113.9"}).status_code == 403
    code = app.state.sessions.setup_code                  # (printed in the server's output)
    assert c.post("/web/setup", json={**body, "code": code.lower()}).status_code == 200


def test_open_mode_skips_setup(tmp_path, monkeypatch):
    cfg = fresh(tmp_path, monkeypatch, "[server]\nopen = true\n")
    me = TestClient(create_app(cfg), client=REMOTE).get("/web/me").json()
    assert me["user"] == "guest" and "setup" not in me


def admin_client(cfg):
    c = TestClient(create_app(cfg), client=LOCAL)
    assert c.post("/web/setup", json={"name": "boss", "password": "longenough"}).status_code == 200
    return c


def test_settings_saved_and_applied(tmp_path, monkeypatch):
    cfg = fresh(tmp_path, monkeypatch)
    c = admin_client(cfg)
    d = c.get("/web/admin/settings").json()
    assert d["locked"] == [] and d["config_file"] is None and d["settings"]["stream_format"] == "opus"
    r = c.post("/web/admin/settings", json={"stream_format": "mp3", "stream_bitrate": 256, "prefer_recordings": ["sid", "midi"],
                                            "max_renders": 3, "scan_threads": 4})
    assert r.status_code == 200, r.text
    assert cfg.stream_format == "mp3" and cfg.stream_bitrate == 256 and cfg.prefer_recordings == ("sid", "midi")
    app_api = c.app.state.api
    assert app_api.renderers.prefer_recordings == ("sid", "midi") and app_api.renders.max_jobs == 3
    # kept for the next start
    again = config.load()
    assert again.stream_format == "mp3" and again.scan_threads == 4
    # checked
    for bad in ({"stream_format": "aac"}, {"stream_bitrate": 5}, {"prefer_recordings": ["nope"]},
                {"soundfont": str(tmp_path / "missing.sf2")}, {"sso": {"enabled": True, "issuer": "auth.example.com", "client_id": "x"}}):
        assert c.post("/web/admin/settings", json=bad).status_code == 400, bad


def test_sso_set_in_the_web_player(tmp_path, monkeypatch):
    cfg = fresh(tmp_path, monkeypatch)
    c = admin_client(cfg)
    sso = {"enabled": True, "name": "authentik", "issuer": "https://auth.example.com/application/o/chip",
           "client_id": "abc", "client_secret": "s3cret", "admin_group": "admins"}
    assert c.post("/web/admin/settings", json={"sso": sso}).status_code == 200
    assert cfg.sso.issuer == "https://auth.example.com/application/o/chip/" and cfg.sso.client_secret == "s3cret"
    shown = c.get("/web/admin/settings").json()["settings"]["sso"]
    assert shown["client_secret_set"] is True and "s3cret" not in json.dumps(shown)
    # an empty secret keeps the saved one
    assert c.post("/web/admin/settings", json={"sso": {**sso, "client_secret": "", "name": "Authentik"}}).status_code == 200
    assert cfg.sso.client_secret == "s3cret" and cfg.sso.name == "Authentik"
    assert c.get("/web/me").json()["sso_provider"] == {"name": "Authentik"}
    assert oct((tmp_path / "data" / "settings.json").stat().st_mode & 0o777) == "0o600"
    assert c.post("/web/admin/settings", json={"sso": {"enabled": False}}).status_code == 200
    assert cfg.sso is None


def test_config_file_wins(tmp_path, monkeypatch):
    cfg = fresh(tmp_path, monkeypatch, '[server]\nstream_format = "flac"\n')
    c = admin_client(cfg)
    d = c.get("/web/admin/settings").json()
    assert "stream_format" in d["locked"] and d["config_file"]
    assert c.post("/web/admin/settings", json={"stream_format": "mp3"}).status_code == 400
    assert cfg.stream_format == "flac"


def test_settings_are_for_admins(tmp_path, monkeypatch):
    cfg = fresh(tmp_path, monkeypatch)
    c = admin_client(cfg)
    assert c.post("/web/admin/users/create", json={"name": "kid", "password": "kidpass12"}).status_code == 200
    k = TestClient(create_app(cfg), client=LOCAL)
    assert k.post("/web/login", data={"username": "kid", "password": "kidpass12"}).status_code == 200
    assert k.get("/web/admin/settings").status_code == 403
    assert k.post("/web/admin/settings", json={"open": True}).status_code == 403
    assert TestClient(create_app(cfg)).get("/web/admin/settings").status_code == 401
