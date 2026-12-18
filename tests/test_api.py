"""End to end: scan a tiny synthetic library, then call the API like SOFA King and Feishin do."""

import hashlib
import json
import shutil
import struct
import subprocess
import urllib.parse

import pytest
from starlette.testclient import TestClient

from chipserver import classify, config, db, scanner
from chipserver.api.app import create_app


def make_mod(title: str, sample_name: str = "") -> bytes:
    """A minimal 4-channel ProTracker module: one pattern, one note, 64 rows (7.68 s)."""
    head = title.encode()[:20].ljust(20, b"\0")
    samples = b""
    for i in range(31):
        name = (sample_name if i == 0 else "").encode()[:22].ljust(22, b"\0")
        length = 16 if i == 0 else 0   # in words
        samples += name + struct.pack(">HBBHH", length, 0, 64, 0, 1)
    pattern = bytearray(64 * 4 * 4)
    pattern[0:4] = bytes([0x10, 0xD6, 0x00, 0x00])   # sample 1, period 214 on row 0
    return head + samples + bytes([1, 127]) + bytes(128) + b"M.K." + bytes(pattern) + bytes(range(32))


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    root = tmp_path_factory.mktemp("lib")
    kg = root / "keygen" / "TestGroup"
    kg.mkdir(parents=True)
    (kg / "TestGroup - Some App 1.0 kg.mod").write_bytes(make_mod("keygen tune", "music by Hubbard"))
    col = root / "collection" / "a"
    col.mkdir(parents=True)
    (col / "alpha.mod").write_bytes(make_mod("alpha song", "composed by Tester/Group"))
    (col / "alpha-copy.mod").write_bytes(make_mod("alpha song", "composed by Tester/Group"))  # duplicate
    cfg_path = root / "chipserver.toml"
    cfg_path.write_text(f"""
data_dir = "{root / 'data'}"
[[user]]
name = "u"
password = "secret"
[[source]]
name = "keygen"
path = "{root / 'keygen'}"
kind = "keygen"
[[source]]
name = "col"
label = "Collection"
path = "{root / 'collection'}"
kind = "collection"
""")
    cfg = config.load(cfg_path)
    scanner.scan(cfg)
    classify.build(db.connect(cfg.db_path), cfg)
    return TestClient(create_app(cfg))


def creds(**extra):
    s = "abc123"
    return {"u": "u", "t": hashlib.md5(b"secretabc123").hexdigest(), "s": s, "v": "1.16.1", "c": "test", "f": "json", **extra}


def call(client, method, post=False, **params):
    r = client.post(f"/rest/{method}", data=creds(**params)) if post else client.get(f"/rest/{method}.view", params=creds(**params))
    assert r.status_code == 200
    return r.json()["subsonic-response"]


def test_ping_post_form_token(client):
    r = call(client, "ping", post=True)
    assert r["status"] == "ok" and r["openSubsonic"] is True and r["type"] == "chipserver"


def test_wrong_password(client):
    r = client.get("/rest/ping", params={"u": "u", "p": "nope", "f": "json"}).json()["subsonic-response"]
    assert r["error"]["code"] == 40


def test_plain_and_enc_password(client):
    for p in ("secret", "enc:" + b"secret".hex()):
        assert client.get("/rest/ping", params={"u": "u", "p": p, "f": "json"}).json()["subsonic-response"]["status"] == "ok"


def test_browse(client):
    arts = call(client, "getArtists")["artists"]["index"]
    names = {a["name"] for i in arts for a in i["artist"]}
    assert names == {"TestGroup", "Tester"}          # keygen artist = group; handle without /Group
    folders = call(client, "getMusicFolders")["musicFolders"]["musicFolder"]
    assert [f["name"] for f in folders] == ["keygen", "Collection"]
    kg = call(client, "search3", post=True, query="", albumCount=10, songCount=0, artistCount=0, musicFolderId=1)
    album = kg["searchResult3"]["album"][0]
    assert album["name"] == "keygen – small groups"         # groups with under 3 tunes share an album
    assert album["genre"] == "Amiga"                         # the genre is the system the format came from
    songs = call(client, "getAlbum", id=album["id"])["album"]["song"]
    assert [s["title"] for s in songs] == ["Some App 1.0 kg"]
    assert songs[0]["displayComposer"] == "Hubbard" and songs[0]["duration"] == 8


def test_systems(client):
    genres = {g["value"] for g in call(client, "getGenres")["genres"]["genre"]}
    assert genres <= {"Amiga", "PC (DOS)", "Commodore 64", "General MIDI", "Other"} and "Amiga" in genres
    web = TestClient(client.app)
    web.post("/web/login", data={"username": "u", "password": "secret"})
    systems = web.get("/web/systems").json()["systems"]
    amiga = next(s for s in systems if s["name"] == "Amiga")
    assert amiga["formats"][0]["name"] == "ProTracker module"
    r = web.get("/web/tracks", params={"system": "Amiga", "fmt": "mod"}).json()
    assert r["total"] == amiga["formats"][0]["count"]


def test_duplicates_hidden(client):
    r = call(client, "search3", query="alpha", songCount=10)
    assert len(r["searchResult3"]["song"]) == 1


def test_star_and_scrobble(client):
    sid = call(client, "search3", query="", songCount=1)["searchResult3"]["song"][0]["id"]
    call(client, "star", id=sid)
    assert len(call(client, "getStarred2")["starred2"]["song"]) == 1
    call(client, "unstar", id=sid)
    call(client, "scrobble", post=True, id=sid, submission="true")
    assert call(client, "getSong", id=sid)["song"]["playCount"] == 1


def test_lyrics_show_sample_names(client):
    sid = call(client, "search3", query="keygen tune", songCount=1)["searchResult3"]["song"][0]["id"]
    lines = [l["value"] for l in call(client, "getLyricsBySongId", id=sid)["lyricsList"]["structuredLyrics"][0]["line"]]
    assert "music by Hubbard" in lines


def test_xml_default(client):
    params = {k: v for k, v in creds().items() if k != "f"}
    r = client.get("/rest/getGenres", params=params)
    assert r.headers["content-type"].startswith("application/xml") and 'status="ok"' in r.text


def test_no_made_up_cover_art(client):
    # modules carry no pictures: no coverArt on songs or albums, and getCoverArt says not found
    song = call(client, "search3", query="alpha", songCount=1)["searchResult3"]["song"][0]
    assert "coverArt" not in song
    assert "coverArt" not in call(client, "getAlbum", id=song["albumId"])["album"]
    assert call(client, "getCoverArt", id=song["albumId"])["error"]["code"] == 70


@pytest.mark.skipif(not shutil.which("ffprobe"), reason="needs ffmpeg")
def test_stream_renders_audio(client, tmp_path):
    sid = call(client, "search3", query="alpha", songCount=1)["searchResult3"]["song"][0]["id"]
    for fmt, codec in (("raw", "opus"), ("mp3", "mp3")):
        r = client.get("/rest/stream", params=creds(id=sid, format=fmt))
        assert r.status_code == 200 and r.headers["content-type"].startswith("audio/")
        out = tmp_path / f"s.{fmt}"
        out.write_bytes(r.content)
        probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(out)],
                                          capture_output=True, text=True).stdout)
        assert probe["streams"][0]["codec_name"] == codec


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_render_cache_and_range(client):
    sid = call(client, "search3", query="keygen tune", songCount=1)["searchResult3"]["song"][0]["id"]
    first = client.get("/rest/stream", params=creds(id=sid))
    assert first.status_code == 200 and first.content
    second = client.get("/rest/stream", params=creds(id=sid))        # now from the cache
    assert second.headers.get("content-length") == str(len(second.content)) and second.content == first.content
    part = client.get("/rest/stream", params=creds(id=sid), headers={"Range": "bytes=10-19"})
    assert part.status_code == 206 and part.content == first.content[10:20]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_download_rendered_flac(client):
    sid = call(client, "search3", query="keygen tune", songCount=1)["searchResult3"]["song"][0]["id"]
    r = client.get("/rest/download", params=creds(id=sid, format="flac"))
    assert r.status_code == 200 and r.content[:4] == b"fLaC"
    assert "TestGroup - Some App 1.0 kg.flac" in urllib.parse.unquote(r.headers["content-disposition"])
    raw = client.get("/rest/download", params=creds(id=sid))
    assert raw.content[1080:1084] == b"M.K."


def test_playlists(client):
    ids = [s["id"] for s in call(client, "search3", query="", songCount=10)["searchResult3"]["song"]]
    pl = call(client, "createPlaylist", name="mine", songId=ids)["playlist"]
    assert pl["songCount"] == len(ids) and [e["id"] for e in pl["entry"]] == ids
    call(client, "updatePlaylist", playlistId=pl["id"], name="renamed", songIndexToRemove=0)
    got = call(client, "getPlaylist", id=pl["id"])["playlist"]
    assert got["name"] == "renamed" and [e["id"] for e in got["entry"]] == ids[1:]
    assert [p["name"] for p in call(client, "getPlaylists")["playlists"]["playlist"]] == ["renamed"]
    call(client, "deletePlaylist", id=pl["id"])
    assert call(client, "getPlaylists")["playlists"].get("playlist", []) == []


def test_web_session(client):
    page = client.get("/")
    assert page.status_code == 200 and b"chipserver" in page.content and b"static/app.js" in page.content
    js = client.get("/static/app.js")
    assert js.status_code == 200 and js.headers["cache-control"] == "no-cache"
    fresh = TestClient(client.app)
    assert fresh.get("/web/me").json()["user"] is None
    assert fresh.post("/web/login", data={"username": "u", "password": "nope"}).status_code == 401
    r = fresh.post("/web/login", data={"username": "u", "password": "secret"})
    cookie = r.headers["set-cookie"]
    assert r.status_code == 200 and "HttpOnly" in cookie and "SameSite=strict" in cookie.replace("Strict", "strict")
    assert fresh.get("/web/me").json()["user"] == "u"
    # the cookie stands in for u/t/s on the API
    body = fresh.get("/rest/ping", params={"f": "json"}).json()["subsonic-response"]
    assert body["status"] == "ok"
    fresh.cookies.clear()
    fresh.cookies.set("chipserver_session", "u:9999999999:forged")
    assert fresh.get("/rest/ping", params={"f": "json"}).json()["subsonic-response"]["status"] == "failed"
    fresh.post("/web/logout")


def test_web_play_route(client):
    web = TestClient(client.app)
    sid = call(client, "search3", query="keygen tune", songCount=1)["searchResult3"]["song"][0]["id"]
    assert web.get(f"/web/play/{sid}").status_code == 401
    web.post("/web/login", data={"username": "u", "password": "secret"})
    info = web.get(f"/web/play/{sid}").json()
    assert info["engine"] == "openmpt" and info["subsong"] == 0 and info["size"] > 0
    assert web.get("/web/play/nope").json()["engine"] == "server"
    wasm = web.get("/static/vendor/libopenmpt/libopenmpt.wasm")
    assert wasm.status_code == 200 and wasm.content[:4] == b"\0asm"
