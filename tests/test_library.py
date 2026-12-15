"""The web player's library pages: add a folder, scan it, list tunes and folders, remove it."""

import time

import pytest
from starlette.testclient import TestClient

from chipserver import config
from chipserver.api.app import create_app

from test_api import make_mod


@pytest.fixture()
def setup(tmp_path):
    music = tmp_path / "music" / "Some Group"
    music.mkdir(parents=True)
    (music / "one.mod").write_bytes(make_mod("first song"))
    (music / "two.mod").write_bytes(make_mod("second song"))
    cfg_path = tmp_path / "chipserver.toml"
    cfg_path.write_text(f'data_dir = "{tmp_path / "data"}"\n[[user]]\nname = "admin"\npassword = "pw"\nadmin = true\n'
                        '[[user]]\nname = "guest"\npassword = "pw2"\n')
    client = TestClient(create_app(config.load(cfg_path)))
    return client, tmp_path, cfg_path


def login(client, name, pw):
    assert client.post("/web/login", data={"username": name, "password": pw}).status_code == 200


def wait_scan(client):
    for _ in range(200):
        st = client.get("/web/admin/scan").json()
        if not st["running"]:
            return st
        time.sleep(0.05)
    raise AssertionError("scan didn't finish")


def test_add_scan_browse_remove(setup):
    client, tmp, cfg_path = setup
    login(client, "admin", "pw")
    assert client.get("/web/me").json()["admin"] is True
    assert client.get("/web/filters").json()["total"] == 0
    b = client.get("/web/admin/browse", params={"path": str(tmp / "music")}).json()
    assert b["dirs"] == ["Some Group"]

    r = client.post("/web/admin/sources/add", json={"path": str(tmp / "music"), "label": "My Mods", "kind": "collection"})
    assert r.status_code == 200 and r.json()["name"] == "my-mods"
    st = wait_scan(client)
    assert st["phase"] == "done" and st["tracks"]["visible"] == 2
    # overlapping folders are refused
    assert client.post("/web/admin/sources/add", json={"path": str(tmp / "music" / "Some Group")}).status_code == 400

    t = client.get("/web/tracks", params={"sort": "title"}).json()
    assert t["total"] == 2 and [s["title"] for s in t["song"]] == ["first song", "second song"]
    assert client.get("/web/tracks", params={"q": "second"}).json()["total"] == 1
    top = client.get("/web/folder").json()
    assert top["dirs"][0]["source"] == "my-mods" and top["dirs"][0]["count"] == 2
    f = client.get("/web/folder", params={"source": "my-mods"}).json()
    assert f["dirs"] == [{"name": "Some Group", "source": "my-mods", "path": "Some Group", "count": 2}]
    assert client.get("/web/folder", params={"source": "my-mods", "path": "Some Group"}).json()["total"] == 2

    # the folder survives a restart (kept in the catalog, not the config file)
    assert [s.name for s in config.load(cfg_path).sources] == ["my-mods"]

    assert client.post("/web/admin/sources/remove", json={"name": "my-mods"}).status_code == 200
    assert client.get("/web/filters").json()["total"] == 0
    assert config.load(cfg_path).sources == []


def test_only_admins_change_the_library(setup):
    client, tmp, _ = setup
    login(client, "guest", "pw2")
    assert client.get("/web/me").json()["admin"] is False
    assert client.get("/web/admin/sources").status_code == 403
    assert client.post("/web/admin/sources/add", json={"path": str(tmp / "music")}).status_code == 403
    assert client.get("/web/tracks").status_code == 200


def test_adding_during_a_scan_queues_it(setup, monkeypatch):
    client, tmp, cfg_path = setup
    other = tmp / "other" / "G"
    other.mkdir(parents=True)
    (other / "three.mod").write_bytes(make_mod("third song"))
    import threading

    from chipserver import scanner
    gate = threading.Event()
    real = scanner.probe_file

    def slow(*a, **kw):          # hold the first scan until the second folder is added
        gate.wait(5)
        return real(*a, **kw)
    monkeypatch.setattr(scanner, "probe_file", slow)
    login(client, "admin", "pw")
    assert client.post("/web/admin/sources/add", json={"path": str(tmp / "music"), "label": "First"}).status_code == 200
    r = client.post("/web/admin/sources/add", json={"path": str(tmp / "other"), "label": "Second"})
    assert r.status_code == 200 and r.json()["queued"] == ["second"]
    assert client.get("/web/admin/scan").json()["queued"] == ["second"]
    # a folder that's already waiting isn't queued twice
    assert client.post("/web/admin/scan", json={"source": "second"}).json()["queued"] == ["second"]
    gate.set()
    st = wait_scan(client)
    assert st["phase"] == "done" and set(st["results"]) == {"first", "second"}
    assert client.get("/web/filters").json()["total"] == 3
    assert (tmp / "data" / "sources.json").exists()


@pytest.mark.skipif(not __import__("shutil").which("ffmpeg"), reason="needs ffmpeg")
def test_embedded_cover_art(setup):
    import subprocess
    client, tmp, _ = setup
    art = tmp / "pics" / "Band"
    art.mkdir(parents=True)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=1", "-f", "lavfi", "-i", "color=red:s=64x64:d=1",
                    "-map", "0:a", "-map", "1:v", "-frames:v", "1", "-c:v", "mjpeg", "-disposition:v", "attached_pic",
                    "-id3v2_version", "3", str(art / "with-art.mp3")], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=1", str(art / "plain.mp3")], check=True)
    login(client, "admin", "pw")
    client.post("/web/admin/sources/add", json={"path": str(tmp / "pics"), "label": "Pics"})
    wait_scan(client)
    songs = {s["title"]: s for s in client.get("/web/tracks").json()["song"]}
    assert "coverArt" in songs["with-art"] and "coverArt" not in songs["plain"]
    r = client.get("/rest/getCoverArt", params={"id": songs["with-art"]["coverArt"], "size": 32})
    assert r.headers["content-type"] == "image/jpeg" and r.content[:2] == b"\xff\xd8"
    album = client.get("/rest/getAlbum", params={"id": songs["with-art"]["albumId"], "f": "json"}).json()
    assert album["subsonic-response"]["album"]["coverArt"] == songs["with-art"]["id"]


def test_stop_a_scan_and_add_without_scanning(setup, monkeypatch):
    client, tmp, _ = setup
    import threading

    from chipserver import scanner
    gate = threading.Event()
    real = scanner.probe_file

    def slow(*a, **kw):
        gate.wait(5)
        return real(*a, **kw)
    monkeypatch.setattr(scanner, "probe_file", slow)
    login(client, "admin", "pw")
    other = tmp / "other"
    other.mkdir()
    assert client.post("/web/admin/sources/add", json={"path": str(other), "label": "Later", "scan": False}).json()["queued"] == []
    assert client.get("/web/admin/scan").json()["running"] is False
    client.post("/web/admin/sources/add", json={"path": str(tmp / "music"), "label": "Now"})
    client.post("/web/admin/scan", json={"source": "later"})          # queued behind "now"
    st = client.post("/web/admin/scan", json={"stop": True}).json()
    assert st["stopping"] is True and st["queued"] == []
    gate.set()
    st = wait_scan(client)
    assert st["phase"] == "stopped" and "later" not in st["results"]
