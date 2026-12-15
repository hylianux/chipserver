"""The Subsonic / OpenSubsonic API: /rest/<method>[.view], GET or form POST.

Covers what SOFA King and Feishin call (see docs/design.md). Everything read comes from the
catalog that `chipserver scan` builds; stars and play counts are kept per user.
"""

from __future__ import annotations

import hashlib
import json
import hmac
import logging
import os
import subprocess
import random
import secrets
import re
import sqlite3
import threading
import time
import urllib.parse
from datetime import datetime, timezone

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, Response

from .. import classify, companions, db, scanner, unwrap
from ..config import Config
from . import streaming
from .. import users as users_mod
from .responses import (GENERIC, MISSING_PARAM, NOT_AUTHORIZED, NOT_FOUND, AUTH_NOT_SUPPORTED,
                        WRONG_CREDENTIALS, ApiError, error, ok)

log = logging.getLogger("chipserver.api")

IGNORED_ARTICLES = ["The", "El", "La", "Los", "Las", "Le", "Les"]
MAX_PAGE = 500

SONG_SQL = """SELECT t.*, f.relpath, f.size, f.released, f.channels, f.mtime AS file_mtime, f.extra AS file_extra
              FROM tracks t JOIN files f ON f.id = t.file_id"""


def _iso(ts: int | float | None) -> str | None:
    if not ts:
        return None
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _year(released: str | None) -> int | None:
    m = re.search(r"\b(19[6-9]\d|20[0-4]\d)\b", released or "")
    return int(m.group(1)) if m else None


def _sort_name(name: str) -> str:
    for art in IGNORED_ARTICLES:
        if name.lower().startswith(art.lower() + " "):
            return name[len(art) + 1:]
    return name


def _index_letter(name: str) -> str:
    n = _sort_name(name).lstrip("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~ ")
    c = n[:1].upper()
    return c if "A" <= c <= "Z" else "#"


class Api:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.local = threading.local()
        self.write_lock = threading.Lock()
        self.folders = [s for s in cfg.sources if s.kind != "renders"]
        self.paths = {s.name: str(s.path) for s in cfg.sources}
        self.now_playing: dict[tuple[str, str], tuple[str, float]] = {}  # (user, client) -> (track, when)
        self.scan_thread: threading.Thread | None = None
        self.cache: dict = {}
        self.covers: dict = {}
        self.renderers = streaming.Renderers(cfg.sidpcm, cfg.soundfont, cfg.prefer_recordings, cfg.hvlpcm,
                                             cfg.sc68pcm)
        self.renders = streaming.RenderCache(cfg.data_dir / "cache", cfg.cache_max_mb * 1024 * 1024, cfg.max_renders)
        log.info("renderers: %s", self.renderers.summary())
        db.connect(cfg.db_path).close()   # create / migrate the schema once
        self.users = users_mod.Users(cfg)
        if not cfg.open and not self.users.all():
            log.warning("no [[user]] in the config, no users in the catalog and open = false: nobody can sign in")

    # ---- plumbing -----------------------------------------------------------------------

    @property
    def con(self) -> sqlite3.Connection:
        c = getattr(self.local, "con", None)
        if c is None:
            c = sqlite3.connect(self.cfg.db_path, check_same_thread=False, timeout=10)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA busy_timeout=10000")
            self.local.con = c
        return c

    def q(self, sql, *params):
        return self.con.execute(sql, params).fetchall()

    def q1(self, sql, *params):
        return self.con.execute(sql, params).fetchone()

    def write(self, sql, *params):
        with self.write_lock:
            self.con.execute(sql, params)
            self.con.commit()

    def auth(self, p: dict) -> "users_mod.Who":
        """Subsonic sign-in: the account password, or one of the user's app passwords (which makes
        the request read-only)."""
        user = p.get("u")
        if p.get("apiKey"):
            raise ApiError(AUTH_NOT_SUPPORTED, "API keys are not supported; use a user name and password")
        if not user:
            raise ApiError(MISSING_PARAM, "Required parameter is missing: u")
        if self.cfg.open:
            return users_mod.Who(self.users.get(user) or self.users.open_account(user))
        if p.get("t") and p.get("s"):
            who = self.users.check_token(user, p["s"], p["t"])
            if who:
                return who
        elif p.get("p"):
            pw = p["p"]
            if pw.startswith("enc:"):
                try:
                    pw = bytes.fromhex(pw[4:]).decode()
                except ValueError:
                    pw = ""
            who = self.users.check_password(user, pw)
            if who:
                return who
        else:
            raise ApiError(MISSING_PARAM, "Required parameter is missing: t and s, or p")
        raise ApiError(WRONG_CREDENTIALS, "Wrong username or password")

    def folder_sources(self, p: dict) -> list[str]:
        fid = p.get("musicFolderId")
        if fid in (None, ""):
            return [s.name for s in self.folders]
        try:
            return [self.folders[int(fid) - 1].name]
        except (ValueError, IndexError):
            raise ApiError(NOT_FOUND, "Music folder not found")

    @staticmethod
    def _in(names: list[str]) -> str:
        return "(" + ",".join("?" * len(names)) + ")"

    # ---- object shapes ------------------------------------------------------------------

    def _stars(self, user: str, ids) -> dict[str, int]:
        # a user's stars are few: read them all once rather than probing thousands of ids
        all_stars = {r["item"]: r["starred_at"] for r in self.q("SELECT item, starred_at FROM stars WHERE user=?", user)}
        if not all_stars:
            return {}
        return {i: all_stars[i] for i in ids if i in all_stars}

    def _plays(self, user: str, ids) -> dict[str, tuple[int, int]]:
        ids = list(ids)
        out = {}
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            for r in self.q(f"SELECT track, count, last_played FROM plays WHERE user=? AND track IN {self._in(part)}", user, *part):
                out[r["track"]] = (r["count"], r["last_played"])
        return out

    def songs(self, user: str, rows) -> list[dict]:
        rows = list(rows)
        stars = self._stars(user, (r["id"] for r in rows))
        plays = self._plays(user, (r["id"] for r in rows))
        tsuffix, tctype = streaming.transcoded(self.cfg.stream_format)
        out = []
        for r in rows:
            fmt = r["format"]
            direct = r["playback"] == "direct"
            s = {
                "id": r["id"], "parent": r["album_id"], "isDir": False, "title": r["title"],
                "album": r["album"], "artist": r["artist"], "track": r["track_no"],
                "year": _year(r["released"]), "genre": r["genre"],
                "size": r["size"], "contentType": streaming.original_type(fmt), "suffix": fmt,
                "duration": int(round(r["duration"])), "bitRate": self.cfg.stream_bitrate,
                "path": f"{r['source']}/{r['relpath']}", "isVideo": False, "discNumber": 1,
                "created": _iso(r["created"]), "albumId": r["album_id"], "artistId": r["artist_id"],
                "type": "music", "mediaType": "song",
                "playCount": plays.get(r["id"], (0, 0))[0],
                "played": _iso(plays.get(r["id"], (0, 0))[1]),
                "starred": _iso(stars.get(r["id"])),
                "channelCount": 2, "samplingRate": 48000,
                "displayArtist": r["artist"], "artists": [{"id": r["artist_id"], "name": r["artist"]}],
                "displayAlbumArtist": r["artist"], "albumArtists": [{"id": r["artist_id"], "name": r["artist"]}],
                "displayComposer": r["composer"] or "",
                "genres": [{"name": r["genre"]}],
                "sortName": r["title"],
            }
            if not direct:
                s["transcodedSuffix"], s["transcodedContentType"] = tsuffix, tctype
            if r["file_extra"] and '"picture": true' in r["file_extra"]:
                s["coverArt"] = r["id"]           # only files with embedded art have a picture
            out.append(s)
        return out

    def albums(self, user: str, rows, child_style: bool = False) -> list[dict]:
        rows = list(rows)
        stars = self._stars(user, (r["id"] for r in rows))
        out = []
        for r in rows:
            a = {
                "id": r["id"], "name": r["name"], "artist": r["artist"], "artistId": r["artist_id"],
                "songCount": r["song_count"], "duration": r["duration"],
                "created": _iso(r["created"]), "genre": r["genre"], "starred": _iso(stars.get(r["id"])),
                "displayArtist": r["artist"], "artists": [{"id": r["artist_id"], "name": r["artist"]}],
                "genres": [{"name": r["genre"]}], "isCompilation": False, "releaseTypes": ["Album"],
                "recordLabels": [], "sortName": r["name"], "musicBrainzId": "", "userRating": 0,
            }
            if r["cover"]:
                a["coverArt"] = r["cover"]
            if child_style:   # getAlbumList (v1) / getMusicDirectory children
                a.update({"title": r["name"], "album": r["name"], "parent": r["artist_id"], "isDir": True})
            out.append(a)
        return out

    def artists(self, user: str, rows) -> list[dict]:
        rows = list(rows)
        stars = self._stars(user, (r["id"] for r in rows))
        return [{"id": r["id"], "name": r["name"], "albumCount": r["album_count"],
                 "starred": _iso(stars.get(r["id"])), "sortName": _sort_name(r["name"]),
                 "roles": ["artist", "albumartist"]} for r in rows]

    def cover_art(self, cid: str, size: int) -> bytes | None:
        """The picture embedded in a track's file (or, for an album, in one of its tracks)."""
        key = (cid, size)
        if key in self.covers:
            return self.covers[key]
        if cid.startswith("al-"):
            r = self.q1("SELECT cover FROM albums WHERE id=?", cid)
            cid = r and r["cover"]
        r = self.q1(SONG_SQL + " WHERE t.id = ?", cid) if cid else None
        jpg = None
        if r and r["file_extra"] and '"picture": true' in r["file_extra"]:
            path = os.path.join(self.paths.get(r["source"], ""), r["relpath"])
            out = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", path, "-an", "-map", "0:v:0", "-frames:v", "1",
                                  "-vf", f"scale={size}:{size}:force_original_aspect_ratio=decrease",
                                  "-f", "image2", "-c:v", "mjpeg", "-q:v", "3", "pipe:1"],
                                 capture_output=True, timeout=30, check=False)
            jpg = out.stdout or None
        if len(self.covers) > 500:
            self.covers.clear()
        self.covers[key] = jpg
        return jpg

    def song_row(self, sid: str):
        r = self.q1(SONG_SQL + " WHERE t.id = ?", sid)
        if not r:
            raise ApiError(NOT_FOUND, "Song not found")
        return r

    def cached(self, key, fn):
        """fn() until the catalog is next rebuilt by classify."""
        stamp = self.q1("SELECT value FROM meta WHERE key='last_classify'")
        stamp = stamp and stamp["value"]
        hit = self.cache.get(key)
        if hit and hit[0] == stamp:
            return hit[1]
        value = fn()
        self.cache[key] = (stamp, value)
        return value

    def artist_rows(self, sources: list[str]):
        return self.cached(("artists", tuple(sources)), lambda: self._artist_rows(sources))

    def _artist_rows(self, sources: list[str]):
        return self.q(f"""SELECT artist_id AS id, artist AS name, COUNT(*) AS album_count
                          FROM albums WHERE source IN {self._in(sources)} GROUP BY artist_id
                          ORDER BY artist COLLATE NOCASE""", *sources)

    def indexed(self, user: str, sources: list[str]) -> list[dict]:
        groups: dict[str, list] = {}
        for a in sorted(self.artists(user, self.artist_rows(sources)), key=lambda a: a["sortName"].lower()):
            groups.setdefault(_index_letter(a["name"]), []).append(a)
        return [{"name": k, "artist": groups[k]} for k in sorted(groups, key=lambda k: (k == "#", k))]

    # ---- endpoints ----------------------------------------------------------------------

    def ping(self, user, p):
        return {}

    def getLicense(self, user, p):
        return {"license": {"valid": True, "email": "", "licenseExpires": "2099-12-31T00:00:00.000Z"}}

    def getOpenSubsonicExtensions(self, user, p):
        return {"openSubsonicExtensions": [{"name": "formPost", "versions": [1]},
                                           {"name": "transcodeOffset", "versions": [1]},
                                           {"name": "songLyrics", "versions": [1]}]}

    @staticmethod
    def _admin(user) -> bool:
        return bool(getattr(user, "account", None) and user.account.admin and not user.app)

    def _writes(self, user, what="change this"):
        """App passwords are read-only."""
        if getattr(user, "app", False):
            raise ApiError(NOT_AUTHORIZED, f"Signed in with an app password, which can't {what}")

    def getUser(self, user, p):
        name = p.get("username") or user
        if name != user and not self._admin(user):
            raise ApiError(NOT_AUTHORIZED, "Not allowed to see other users")
        a = user.account if name == user else self.users.get(name)
        if not a:
            raise ApiError(NOT_FOUND, "User not found")
        return {"user": self._user(a, app=getattr(user, "app", False) and name == user)}

    def getUsers(self, user, p):
        if not self._admin(user):
            raise ApiError(NOT_AUTHORIZED, "Only admins can list users")
        return {"users": {"user": [self._user(a) for a in self.users.all()]}}

    def _user(self, a, app=False):
        return {"username": a.name, "email": a.email or "", "scrobblingEnabled": True,
                "adminRole": a.admin and not app, "settingsRole": not app,
                "downloadRole": a.dl_original or a.dl_rendered, "uploadRole": False,
                "playlistRole": not app, "coverArtRole": False, "commentRole": False, "podcastRole": False,
                "streamRole": True, "jukeboxRole": False, "shareRole": False, "videoConversionRole": False,
                "folder": list(range(1, len(self.folders) + 1))}

    def getMusicFolders(self, user, p):
        return {"musicFolders": {"musicFolder": [{"id": i + 1, "name": s.label} for i, s in enumerate(self.folders)]}}

    def getArtists(self, user, p):
        return {"artists": {"ignoredArticles": " ".join(IGNORED_ARTICLES),
                            "index": self.indexed(user, self.folder_sources(p))}}

    def getIndexes(self, user, p):
        last = self.q1("SELECT value FROM meta WHERE key='last_classify'")
        return {"indexes": {"ignoredArticles": " ".join(IGNORED_ARTICLES),
                            "lastModified": int(last["value"]) * 1000 if last else 0,
                            "index": self.indexed(user, self.folder_sources(p))}}

    def getArtist(self, user, p):
        aid = self._need(p, "id")
        rows = self.q("SELECT * FROM albums WHERE artist_id=? ORDER BY name COLLATE NOCASE", aid)
        if not rows:
            raise ApiError(NOT_FOUND, "Artist not found")
        art = self.artists(user, [{"id": aid, "name": rows[0]["artist"], "album_count": len(rows)}])[0]
        art["album"] = self.albums(user, rows)
        return {"artist": art}

    def getAlbum(self, user, p):
        aid = self._need(p, "id")
        r = self.q1("SELECT * FROM albums WHERE id=?", aid)
        if not r:
            raise ApiError(NOT_FOUND, "Album not found")
        album = self.albums(user, [r])[0]
        album["song"] = self.songs(user, self.q(SONG_SQL + " WHERE t.album_id=? AND t.visible = 1 ORDER BY t.track_no", aid))
        return {"album": album}

    def getSong(self, user, p):
        return {"song": self.songs(user, [self.song_row(self._need(p, "id"))])[0]}

    def getMusicDirectory(self, user, p):
        did = self._need(p, "id")
        if did.startswith("al-"):
            r = self.q1("SELECT * FROM albums WHERE id=?", did)
            if not r:
                raise ApiError(NOT_FOUND, "Directory not found")
            songs = self.songs(user, self.q(SONG_SQL + " WHERE t.album_id=? AND t.visible = 1 ORDER BY t.track_no", did))
            return {"directory": {"id": did, "name": r["name"], "parent": r["artist_id"], "child": songs}}
        if did.startswith("ar-"):
            rows = self.q("SELECT * FROM albums WHERE artist_id=? ORDER BY name COLLATE NOCASE", did)
            if not rows:
                raise ApiError(NOT_FOUND, "Directory not found")
            return {"directory": {"id": did, "name": rows[0]["artist"], "child": self.albums(user, rows, child_style=True)}}
        if did.isdigit() and 1 <= int(did) <= len(self.folders):
            arts = self.artist_rows([self.folders[int(did) - 1].name])
            return {"directory": {"id": did, "name": self.folders[int(did) - 1].label,
                                  "child": [{"id": a["id"], "title": a["name"], "name": a["name"], "isDir": True,
                                             "parent": did} for a in arts]}}
        raise ApiError(NOT_FOUND, "Directory not found")

    def _album_list(self, user, p):
        kind = p.get("type") or "alphabeticalByName"
        size = self._int(p, "size", 10, 1, MAX_PAGE)
        offset = self._int(p, "offset", 0, 0, None)
        sources = self.folder_sources(p)
        where, params = [f"a.source IN {self._in(sources)}"], list(sources)
        join, order = "", "a.name COLLATE NOCASE"
        if kind == "random":
            order = "random()"
        elif kind == "newest":
            order = "a.created DESC, a.name COLLATE NOCASE"
        elif kind == "alphabeticalByArtist":
            order = "a.artist COLLATE NOCASE, a.name COLLATE NOCASE"
        elif kind in ("frequent", "recent"):
            join = ("JOIN (SELECT t.album_id, SUM(pl.count) n, MAX(pl.last_played) last FROM plays pl "
                    "JOIN tracks t ON t.id = pl.track WHERE pl.user = ? GROUP BY t.album_id) pa ON pa.album_id = a.id")
            params.insert(0, user)
            order = "pa.n DESC" if kind == "frequent" else "pa.last DESC"
        elif kind == "starred":
            join = "JOIN stars st ON st.item = a.id AND st.user = ?"
            params.insert(0, user)
            order = "st.starred_at DESC"
        elif kind == "byGenre":
            where.append("a.genre = ?")
            params.append(self._need(p, "genre"))
        elif kind in ("byYear", "highest"):
            return []    # no years or ratings on modules
        elif kind != "alphabeticalByName":
            raise ApiError(GENERIC, f"Unknown list type: {kind}")
        sql = f"SELECT a.* FROM albums a {join} WHERE {' AND '.join(where)} ORDER BY {order} LIMIT ? OFFSET ?"
        return self.q(sql, *params, size, offset)

    def getAlbumList2(self, user, p):
        return {"albumList2": {"album": self.albums(user, self._album_list(user, p))}}

    def getAlbumList(self, user, p):
        return {"albumList": {"album": self.albums(user, self._album_list(user, p), child_style=True)}}

    def getRandomSongs(self, user, p):
        size = self._int(p, "size", 10, 1, MAX_PAGE)
        sources = self.folder_sources(p)
        where, params = [f"t.visible = 1 AND t.source IN {self._in(sources)}"], list(sources)
        if p.get("genre"):
            where.append("t.genre = ?")
            params.append(p["genre"])
        # random() over 160k rows is fine; pick rowids first so the join stays small
        ids = [r[0] for r in self.q(f"SELECT t.id FROM tracks t WHERE {' AND '.join(where)} ORDER BY random() LIMIT ?", *params, size)]
        rows = self.q(SONG_SQL + f" WHERE t.id IN {self._in(ids)}", *ids) if ids else []
        random.shuffle(rows)
        return {"randomSongs": {"song": self.songs(user, rows)}}

    def getSongsByGenre(self, user, p):
        genre = self._need(p, "genre")
        count = self._int(p, "count", 10, 1, MAX_PAGE)
        offset = self._int(p, "offset", 0, 0, None)
        sources = self.folder_sources(p)
        rows = self.q(SONG_SQL + f" WHERE t.visible = 1 AND t.genre = ? AND t.source IN {self._in(sources)} "
                      "ORDER BY t.sort_rank LIMIT ? OFFSET ?", genre, *sources, count, offset)
        return {"songsByGenre": {"song": self.songs(user, rows)}}

    def getGenres(self, user, p):
        rows = self.cached("genres", lambda: self.q(
            """SELECT genre, COUNT(*) songs, COUNT(DISTINCT album_id) albums FROM tracks
               WHERE visible = 1 GROUP BY genre ORDER BY genre"""))
        return {"genres": {"genre": [{"value": r["genre"], "songCount": r["songs"], "albumCount": r["albums"]} for r in rows]}}

    def search3(self, user, p, key="searchResult3", child_style=False):
        query = (p.get("query") or "").strip().strip('"').strip()
        words = [w.lower() for w in re.split(r"\s+", query) if w and w != "*"]
        sources = self.folder_sources(p)
        ac, ao = self._int(p, "artistCount", 20, 0, MAX_PAGE), self._int(p, "artistOffset", 0, 0, None)
        bc, bo = self._int(p, "albumCount", 20, 0, MAX_PAGE), self._int(p, "albumOffset", 0, 0, None)
        sc, so = self._int(p, "songCount", 20, 0, MAX_PAGE), self._int(p, "songOffset", 0, 0, None)
        like = lambda col: (" AND ".join([f"{col} LIKE ?"] * len(words)) or "1", [f"%{w}%" for w in words])
        out = {}
        if ac:
            cond, wp = like("lower(artist)")
            out["artist"] = self.artists(user, self.q(
                f"""SELECT artist_id AS id, artist AS name, COUNT(*) AS album_count FROM albums
                    WHERE source IN {self._in(sources)} AND {cond} GROUP BY artist_id
                    ORDER BY artist COLLATE NOCASE LIMIT ? OFFSET ?""", *sources, *wp, ac, ao))
        if bc:
            cond, wp = like("lower(name || ' ' || artist)")
            out["album"] = self.albums(user, self.q(
                f"""SELECT * FROM albums WHERE source IN {self._in(sources)} AND {cond}
                    ORDER BY name COLLATE NOCASE LIMIT ? OFFSET ?""", *sources, *wp, bc, bo), child_style)
        if sc:
            cond, wp = like("search")
            # pick the page's ids from the covering index first; join files only for those
            ids = [r[0] for r in self.q(
                f"""SELECT id FROM tracks WHERE visible = 1 AND source IN {self._in(sources)} AND {cond}
                    ORDER BY sort_rank LIMIT ? OFFSET ?""", *sources, *wp, sc, so)]
            rows = self.q(SONG_SQL + f" WHERE t.id IN {self._in(ids)} ORDER BY t.sort_rank", *ids) if ids else []
            out["song"] = self.songs(user, rows)
        return {key: out}

    def search2(self, user, p):
        return self.search3(user, p, key="searchResult2", child_style=True)

    def getStarred2(self, user, p, key="starred2", child_style=False):
        arts = self.q("""SELECT a.id, a.name, a.album_count FROM stars s JOIN artists a ON a.id = s.item
                         WHERE s.user=? AND s.kind='artist' ORDER BY s.starred_at DESC""", user)
        albs = self.q("""SELECT a.* FROM stars s JOIN albums a ON a.id = s.item
                         WHERE s.user=? AND s.kind='album' ORDER BY s.starred_at DESC""", user)
        songs = self.q(SONG_SQL + """ JOIN stars s ON s.item = t.id AND s.user = ? WHERE s.kind='song'
                         ORDER BY s.starred_at DESC""", user)
        return {key: {"artist": self.artists(user, arts), "album": self.albums(user, albs, child_style),
                      "song": self.songs(user, songs)}}

    def getStarred(self, user, p):
        return self.getStarred2(user, p, key="starred", child_style=True)

    def _star_targets(self, p):
        for i in p.getall("id"):
            kind = "album" if i.startswith("al-") else "artist" if i.startswith("ar-") else "song"
            yield i, kind
        for i in p.getall("albumId"):
            yield i, "album"
        for i in p.getall("artistId"):
            yield i, "artist"

    def star(self, user, p):
        self._writes(user, "star things")
        now = int(time.time())
        for item, kind in self._star_targets(p):
            self.write("INSERT OR IGNORE INTO stars (user, item, kind, starred_at) VALUES (?,?,?,?)", user, item, kind, now)
        return {}

    def unstar(self, user, p):
        self._writes(user, "unstar things")
        for item, _ in self._star_targets(p):
            self.write("DELETE FROM stars WHERE user=? AND item=?", user, item)
        return {}

    def setRating(self, user, p):
        self._writes(user, "rate things")
        return {}

    def scrobble(self, user, p):
        submission = str(p.get("submission", "true")).lower() != "false"
        times = p.getall("time")
        for n, sid in enumerate(p.getall("id")):
            when = int(times[n]) // 1000 if n < len(times) and times[n].isdigit() else int(time.time())
            if submission:
                self.write("""INSERT INTO plays (user, track, count, last_played) VALUES (?,?,1,?)
                              ON CONFLICT(user, track) DO UPDATE SET count = count + 1, last_played = excluded.last_played""",
                           user, sid, when)
            else:
                self.now_playing[(user, p.get("c") or "")] = (sid, time.time())
        return {}

    def getNowPlaying(self, user, p):
        entries = []
        for (u, client), (sid, when) in list(self.now_playing.items()):
            if time.time() - when > 3600:
                continue
            r = self.q1(SONG_SQL + " WHERE t.id=?", sid)
            if r:
                e = self.songs(user, [r])[0]
                e.update(username=u, minutesAgo=int((time.time() - when) // 60), playerId=0, playerName=client)
                entries.append(e)
        return {"nowPlaying": {"entry": entries}}

    def getTopSongs(self, user, p):
        name = self._need(p, "artist")
        count = self._int(p, "count", 50, 1, MAX_PAGE)
        rows = self.q(SONG_SQL + """ LEFT JOIN plays pl ON pl.track = t.id AND pl.user = ?
                      WHERE t.visible = 1 AND t.artist = ? ORDER BY COALESCE(pl.count, 0) DESC, t.title LIMIT ?""",
                      user, name, count)
        return {"topSongs": {"song": self.songs(user, rows)}}

    def getSimilarSongs2(self, user, p, key="similarSongs2"):
        iid = self._need(p, "id")
        count = self._int(p, "count", 50, 1, MAX_PAGE)
        if iid.startswith("ar-"):
            artist_id = iid
        elif iid.startswith("al-"):
            r = self.q1("SELECT artist_id FROM albums WHERE id=?", iid)
            artist_id = r and r["artist_id"]
        else:
            r = self.q1("SELECT artist_id FROM tracks WHERE id=?", iid)
            artist_id = r and r["artist_id"]
        if not artist_id:
            raise ApiError(NOT_FOUND, "Not found")
        rows = self.q(SONG_SQL + " WHERE t.visible = 1 AND t.artist_id=? AND t.id != ? ORDER BY random() LIMIT ?",
                      artist_id, iid, count)
        return {key: {"song": self.songs(user, rows)}}

    def getSimilarSongs(self, user, p):
        return self.getSimilarSongs2(user, p, key="similarSongs")

    def getArtistInfo2(self, user, p, key="artistInfo2"):
        aid = self._need(p, "id")
        r = self.q1("SELECT * FROM artists WHERE id=?", aid)
        if not r:
            raise ApiError(NOT_FOUND, "Artist not found")
        return {key: {"biography": "", "similarArtist": []}}

    def getArtistInfo(self, user, p):
        return self.getArtistInfo2(user, p, key="artistInfo")

    def getAlbumInfo2(self, user, p):
        self._need(p, "id")
        return {"albumInfo": {"notes": ""}}

    getAlbumInfo = getAlbumInfo2

    def _lyrics_lines(self, sid: str) -> tuple[dict, list[str]]:
        r = self.q1("""SELECT t.title, t.artist, t.composer, f.message, f.names_text, f.tracker, f.format_long
                       FROM tracks t JOIN files f ON f.id = t.file_id WHERE t.id=?""", sid)
        if not r:
            raise ApiError(NOT_FOUND, "Song not found")
        lines = []
        if r["message"] and r["message"].strip():
            lines += [l.rstrip() for l in r["message"].strip("\n").splitlines()] + [""]
        names = [l.rstrip() for l in (r["names_text"] or "").splitlines() if l.strip()]
        if names:
            lines += ["— samples / instruments —"] + names + [""]
        info = " · ".join(x for x in (r["format_long"], r["tracker"]) if x)
        if r["composer"]:
            info = f"composer: {r['composer']}" + (f" · {info}" if info else "")
        if info:
            lines.append(info)
        return r, lines

    def getLyricsBySongId(self, user, p):
        r, lines = self._lyrics_lines(self._need(p, "id"))
        if not lines:
            return {"lyricsList": {"structuredLyrics": []}}
        return {"lyricsList": {"structuredLyrics": [{
            "displayArtist": r["artist"], "displayTitle": r["title"], "lang": "xxx", "synced": False,
            "offset": 0, "line": [{"value": l} for l in lines]}]}}

    def getLyrics(self, user, p):
        artist, title = p.get("artist") or "", p.get("title") or ""
        r = self.q1("SELECT id FROM tracks WHERE visible = 1 AND title=? AND (artist=? OR ?='') LIMIT 1", title, artist, artist)
        if not r:
            return {"lyrics": {"artist": artist, "title": title}}
        _, lines = self._lyrics_lines(r["id"])
        return {"lyrics": {"artist": artist, "title": title, "value": "\n".join(lines)}}

    def getScanStatus(self, user, p):
        n = self.cached("count", lambda: self.q1("SELECT COUNT(*) FROM tracks WHERE visible = 1")[0])
        return {"scanStatus": {"scanning": bool(self.scan_thread and self.scan_thread.is_alive()), "count": n}}

    def startScan(self, user, p):
        if not self._admin(user):
            raise ApiError(NOT_AUTHORIZED, "Only admins can start a scan")
        if not (self.scan_thread and self.scan_thread.is_alive()):
            def run():
                try:
                    scanner.scan(self.cfg)
                    with self.write_lock:
                        con = db.connect(self.cfg.db_path)
                        classify.build(con, self.cfg)
                        con.close()
                except Exception:   # noqa: BLE001
                    log.exception("scan failed")
            self.scan_thread = threading.Thread(target=run, name="scan", daemon=True)
            self.scan_thread.start()
        return self.getScanStatus(user, p)

    # playlists, play queue, radio, podcasts, shares, bookmarks: empty for now
    # ---- playlists (stored per owner; public ones are visible to everyone) ----------------

    def _playlist_row(self, user, pid, write=False):
        r = self.q1("SELECT * FROM playlists WHERE id=?", pid)
        if not r or (r["owner"] != user and not (r["public"] and not write)):
            raise ApiError(NOT_FOUND, "Playlist not found")
        return r

    def _playlist(self, r):
        agg = self.q1("""SELECT COUNT(t.id) n, COALESCE(SUM(t.duration), 0) d FROM playlist_tracks pt
                         JOIN tracks t ON t.id = pt.track WHERE pt.playlist=?""", r["id"])
        return {"id": r["id"], "name": r["name"], "comment": r["comment"], "owner": r["owner"],
                "public": bool(r["public"]), "songCount": agg["n"], "duration": int(agg["d"]),
                "created": _iso(r["created"]), "changed": _iso(r["changed"])}

    def getPlaylists(self, user, p):
        rows = self.q("SELECT * FROM playlists WHERE owner=? OR public=1 ORDER BY name COLLATE NOCASE", user)
        return {"playlists": {"playlist": [self._playlist(r) for r in rows]}}

    def getPlaylist(self, user, p):
        r = self._playlist_row(user, self._need(p, "id"))
        rows = self.q(SONG_SQL + " JOIN playlist_tracks pt ON pt.track = t.id WHERE pt.playlist=? ORDER BY pt.pos", r["id"])
        return {"playlist": {**self._playlist(r), "entry": self.songs(user, rows)}}

    def _set_tracks(self, pid, tracks):
        with self.write_lock:
            self.con.execute("DELETE FROM playlist_tracks WHERE playlist=?", (pid,))
            self.con.executemany("INSERT INTO playlist_tracks (playlist, pos, track) VALUES (?,?,?)",
                                 [(pid, i, t) for i, t in enumerate(tracks)])
            self.con.execute("UPDATE playlists SET changed=? WHERE id=?", (int(time.time()), pid))
            self.con.commit()

    def createPlaylist(self, user, p):
        self._writes(user, "change playlists")
        songs = p.getall("songId")
        if p.get("playlistId"):       # replaces an existing playlist's songs (and optionally its name)
            r = self._playlist_row(user, p["playlistId"], write=True)
            if p.get("name"):
                self.write("UPDATE playlists SET name=? WHERE id=?", p["name"], r["id"])
            self._set_tracks(r["id"], songs)
            pid = r["id"]
        else:
            pid = create_playlist(self.con, self.write_lock, user, self._need(p, "name"), songs)
        return self.getPlaylist(user, Params([("id", pid)]))

    def updatePlaylist(self, user, p):
        self._writes(user, "change playlists")
        r = self._playlist_row(user, self._need(p, "playlistId"), write=True)
        if p.get("name") is not None:
            self.write("UPDATE playlists SET name=? WHERE id=?", p["name"], r["id"])
        if p.get("comment") is not None:
            self.write("UPDATE playlists SET comment=? WHERE id=?", p["comment"], r["id"])
        if p.get("public") is not None:
            if str(p["public"]).lower() == "true" and not user.account.public_playlists:
                raise ApiError(NOT_AUTHORIZED, "You're not allowed to make playlists public")
            self.write("UPDATE playlists SET public=? WHERE id=?", int(str(p["public"]).lower() == "true"), r["id"])
        tracks = [x["track"] for x in self.q("SELECT track FROM playlist_tracks WHERE playlist=? ORDER BY pos", r["id"])]
        remove = {int(i) for i in p.getall("songIndexToRemove") if i.isdigit()}
        tracks = [t for i, t in enumerate(tracks) if i not in remove] + p.getall("songIdToAdd")
        self._set_tracks(r["id"], tracks)
        return {}

    def deletePlaylist(self, user, p):
        self._writes(user, "change playlists")
        r = self._playlist_row(user, self._need(p, "id"), write=True)
        with self.write_lock:
            self.con.execute("DELETE FROM playlist_tracks WHERE playlist=?", (r["id"],))
            self.con.execute("DELETE FROM playlists WHERE id=?", (r["id"],))
            self.con.commit()
        return {}

    def getPlayQueue(self, user, p):
        return {}

    getPlayQueueByIndex = getPlayQueue

    def savePlayQueue(self, user, p):
        self._writes(user, "save the play queue")
        return {}

    savePlayQueueByIndex = savePlayQueue

    def getInternetRadioStations(self, user, p):
        return {"internetRadioStations": {"internetRadioStation": []}}

    def getPodcasts(self, user, p):
        return {"podcasts": {"channel": []}}

    def getNewestPodcasts(self, user, p):
        return {"newestPodcasts": {"episode": []}}

    def getBookmarks(self, user, p):
        return {"bookmarks": {"bookmark": []}}

    def getShares(self, user, p):
        return {"shares": {"share": []}}

    def getChatMessages(self, user, p):
        return {"chatMessages": {"chatMessage": []}}

    # ---- helpers --------------------------------------------------------------------------

    @staticmethod
    def _need(p, name):
        v = p.get(name)
        if v in (None, ""):
            raise ApiError(MISSING_PARAM, f"Required parameter is missing: {name}")
        return v

    @staticmethod
    def _int(p, name, default, lo, hi):
        try:
            v = int(p.get(name, default))
        except (TypeError, ValueError):
            v = default
        v = max(lo, v)
        return min(v, hi) if hi is not None else v

    # ---- binary endpoints -----------------------------------------------------------------

    def file_paths(self, sid: str, original: bool = False):
        """The track's row, the file to play (a wrapped module's unwrapped copy, unless original),
        and its recording if it has one."""
        r = self.song_row(sid)
        path = os.path.join(self.paths[r["source"]], r["relpath"])
        f = self.q1("SELECT md5, extra FROM files WHERE id=?", r["file_id"])
        if not original and f and f["extra"] and '"wrapped"' in f["extra"]:
            path = unwrap.cached(self.cfg.data_dir, f["md5"], r["relpath"], path) or path
        elif not original and f and f["extra"] and '"companion"' in f["extra"]:
            comp = json.loads(f["extra"])["companion"]["relpath"]
            comp_path = os.path.join(self.paths[r["source"]], comp)
            if os.path.isfile(comp_path):     # played from a pair in the cache, so libxmp finds the .nt
                path = companions.paired(self.cfg.data_dir, f["md5"], path, comp_path)
        render = None
        if r["render_file_id"]:
            rf = self.q1("SELECT source, relpath FROM files WHERE id=?", r["render_file_id"])
            if rf:
                render = os.path.join(self.paths[rf["source"]], rf["relpath"])
        return r, path, render


def create_playlist(con, lock, owner: str, name: str, tracks: list[str], comment: str = "", public: bool = False) -> str:
    pid = "pl-" + secrets.token_hex(8)
    now = int(time.time())
    with lock:
        con.execute("INSERT INTO playlists (id, name, owner, comment, public, created, changed) VALUES (?,?,?,?,?,?,?)",
                    (pid, name, owner, comment, int(public), now, now))
        con.executemany("INSERT INTO playlist_tracks (playlist, pos, track) VALUES (?,?,?)",
                        [(pid, i, t) for i, t in enumerate(tracks)])
        con.commit()
    return pid


class Params:
    """Query + form parameters, with repeated keys (id=1&id=2)."""

    def __init__(self, items: list[tuple[str, str]]):
        self.items = items
        self.first = {}
        for k, v in items:
            self.first.setdefault(k, v)

    def get(self, k, default=None):
        return self.first.get(k, default)

    def __getitem__(self, k):
        return self.first[k]

    def getall(self, k):
        return [v for kk, v in self.items if kk == k]


BINARY = {"stream", "download", "getCoverArt", "getAvatar", "getTranscodeStream"}
ENDPOINTS = {
    "ping", "getLicense", "getOpenSubsonicExtensions", "getUser", "getUsers", "getMusicFolders",
    "getArtists", "getIndexes", "getArtist", "getAlbum", "getSong", "getMusicDirectory",
    "getAlbumList", "getAlbumList2", "getRandomSongs", "getSongsByGenre", "getGenres",
    "search2", "search3", "getStarred", "getStarred2", "star", "unstar", "setRating", "scrobble",
    "getNowPlaying", "getTopSongs", "getSimilarSongs", "getSimilarSongs2", "getArtistInfo",
    "getArtistInfo2", "getAlbumInfo", "getAlbumInfo2", "getLyrics", "getLyricsBySongId",
    "getScanStatus", "startScan", "getPlaylists", "getPlaylist", "createPlaylist", "updatePlaylist",
    "deletePlaylist", "getPlayQueue", "getPlayQueueByIndex", "savePlayQueue", "savePlayQueueByIndex",
    "getInternetRadioStations", "getPodcasts", "getNewestPodcasts", "getBookmarks", "getShares",
    "getChatMessages",
}


def make_endpoint(api: Api, sessions=None):
    async def endpoint(request: Request) -> Response:
        method = request.path_params["method"]
        if method.endswith(".view"):
            method = method[:-5]
        items = list(request.query_params.multi_items())
        if request.method == "POST":
            ctype = request.headers.get("content-type", "")
            if "application/x-www-form-urlencoded" in ctype:   # OpenSubsonic formPost
                body = (await request.body()).decode("utf-8", "replace")
                items += urllib.parse.parse_qsl(body, keep_blank_values=True)
        p = Params(items)
        fmt, cb = p.get("f"), p.get("callback")
        try:
            # the web player signs in once and sends a session cookie instead of u/t/s
            cookie_user = sessions.user(request) if sessions and not p.get("u") else None
            user = cookie_user or api.auth(p)
            if method in BINARY:
                return await binary(api, method, user, p, request)
            if method not in ENDPOINTS:
                raise ApiError(NOT_FOUND, f"Unknown method: {method}")
            fn = getattr(api, method)
            payload = await run_in_threadpool(fn, user, p)
            return ok(fmt, cb, **payload)
        except ApiError as e:
            return error(fmt, e.code, e.message, cb)
        except Exception as e:  # noqa: BLE001
            log.exception("%s failed", method)
            return error(fmt, GENERIC, f"{type(e).__name__}: {e}", cb)
    return endpoint


async def binary(api: Api, method: str, user: str, p: Params, request: Request) -> Response:
    if method == "getCoverArt":
        cid = api._need(p, "id")
        size = Api._int(p, "size", 600, 32, 1200)
        jpg = await run_in_threadpool(api.cover_art, cid, size)
        if not jpg:
            raise ApiError(NOT_FOUND, "No cover art")
        return Response(jpg, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=604800"})
    if method == "getAvatar":
        raise ApiError(NOT_FOUND, "No avatar")
    sid = api._need(p, "id")
    requested = (p.get("format") or "").lower()
    raw = method == "download" and requested in ("", "raw")
    if method == "download":
        right, what = ("dl_original", "the original files") if raw else ("dl_rendered", "rendered audio")
        if not user.account.__getattribute__(right):
            raise ApiError(NOT_AUTHORIZED, f"You're not allowed to download {what}")
    track, path, render = await run_in_threadpool(api.file_paths, sid, raw)   # raw: the file as it is on disk
    if raw:
        return FileResponse(path, filename=os.path.basename(path), media_type="application/octet-stream")
    # stream / getTranscodeStream, or download?format=opus|mp3|flac|wav (a rendered file)
    try:
        plan = api.renderers.plan(track, path, render)
    except streaming.NotPlayable as e:
        raise ApiError(GENERIC, str(e))
    fmt, br = streaming.choose_format(requested, Api._int(p, "maxBitRate", 0, 0, None),
                                      api.cfg.stream_format, api.cfg.stream_bitrate)
    try:
        offset = max(0.0, float(p.get("timeOffset") or 0))
    except ValueError:
        offset = 0.0
    name = None
    if method == "download":
        offset = 0.0
        stem = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", f"{track['artist']} - {track['title']}").strip(" ._") or track["id"]
        name = f"{stem[:150]}.{streaming.FORMATS[fmt][1]}"
    key = streaming.RenderCache.key(track, track["file_mtime"], plan, fmt, br)
    try:
        return await streaming.respond(api.renders, key, plan, fmt, br, float(track["duration"]),
                                       request.headers.get("range"), offset, raw=requested == "raw",
                                       download_name=name)
    except streaming.NotPlayable as e:
        raise ApiError(GENERIC, str(e))
