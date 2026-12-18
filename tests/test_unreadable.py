"""Why files couldn't be read, and the admin pages that show it."""

import os

from starlette.testclient import TestClient

from chipserver import classify, config, db, scanner, unreadable
from chipserver.api.app import create_app

from test_api import make_mod


def test_reasons(tmp_path):
    z = tmp_path / "x.mod"
    z.write_bytes(b"PK\x03\x04" + b"\0" * 100)
    assert unreadable.explain("v2m", "libxmp: not a module", 900)["key"] == "v2"
    assert unreadable.explain("rad", "libxmp: not a module", 900)["key"] == "adlib"
    assert unreadable.explain("bp", "libxmp: not a module", 900)["explanation"].startswith("SoundMon")
    assert unreadable.explain("sap", "Digimusic not supported; error loading file", 900)["key"] == "sap-digi"
    assert unreadable.explain("mod", "", 0)["key"] == "empty"
    assert unreadable.explain("mod", "libxmp: not a module", 104)["key"] == "damaged"
    e = unreadable.explain("mod", "libxmp: not a module", 104, str(z), look=True)
    assert e["key"] == "not-music" and "ZIP" in e["explanation"]
    assert unreadable.explain("qqq", "nothing", 10)["key"] == "unknown"
    assert unreadable.safe_path(str(tmp_path), "../etc/passwd") is None
    assert unreadable.safe_path(str(tmp_path), "x.mod") == str(z)


def test_unreadable_pages(tmp_path, monkeypatch):
    music = tmp_path / "music"
    music.mkdir()
    (music / "good.mod").write_bytes(make_mod("fine"))
    (music / "intro.v2m").write_bytes(os.urandom(700))
    (music / "fm.hsc").write_bytes(os.urandom(700))
    (music / "zipped.xm").write_bytes(b"PK\x03\x04" + os.urandom(300))
    (music / "blank.it").write_bytes(b"\0" * 2000)
    monkeypatch.setenv("CHIPSERVER_DATA", str(tmp_path / "data"))
    cfg_path = tmp_path / "chipserver.toml"
    cfg_path.write_text(f'[[source]]\nname = "m"\npath = "{music}"\nkind = "collection"\n')
    cfg = config.load(cfg_path)
    scanner.scan(cfg)
    classify.build(db.connect(cfg.db_path), cfg)
    c = TestClient(create_app(cfg), client=("127.0.0.1", 1))
    assert c.get("/web/admin/unreadable?source=m").status_code == 401
    assert c.post("/web/setup", json={"name": "boss", "password": "longenough"}).status_code == 200

    d = c.get("/web/admin/unreadable?source=m").json()
    assert d["total"] == 4
    keys = {g["key"]: g["count"] for g in d["groups"]}
    assert keys == {"v2": 1, "adlib": 1, "not-music": 1, "zeros": 1}
    one = c.get("/web/admin/unreadable?source=m&key=not-music").json()
    assert [f["relpath"] for f in one["files"]] == ["zipped.xm"] and one["files"][0]["inside"] == "a ZIP archive"
    assert one["files"][0]["mtime"] < 4e9                       # seconds, not nanoseconds

    r = c.get("/web/admin/unreadable/file", params={"source": "m", "relpath": "zipped.xm"})
    assert r.status_code == 200 and r.content.startswith(b"PK")
    assert c.get("/web/admin/unreadable/file", params={"source": "m", "relpath": "../chipserver.toml"}).status_code == 404
    assert c.get("/web/admin/unreadable?source=nope").status_code == 404

    # admins only
    assert c.post("/web/admin/users/create", json={"name": "kid", "password": "kidpass12"}).status_code == 200
    k = TestClient(create_app(cfg))
    k.post("/web/login", data={"username": "kid", "password": "kidpass12"})
    assert k.get("/web/admin/unreadable?source=m").status_code == 403
    assert k.get("/web/admin/unreadable/file", params={"source": "m", "relpath": "zipped.xm"}).status_code == 403
