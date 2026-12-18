"""Web player endpoints beyond Subsonic: the tune list, folder browsing, and (admins) managing the
library's folders and scans.

Folders added here are kept in the catalog's `sources` table; the config file's [[source]]
blocks are listed too but can only be changed in the file.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from pathlib import Path

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response

from .. import classify, config, db, helpers, scanner, systems, tools
from ..config import KINDS, Source
from .subsonic import SONG_SQL, Api

log = logging.getLogger(__name__)

SORTS = {   # name -> ORDER BY (t = tracks)
    "title": "t.sort_rank",
    "artist": "t.artist COLLATE NOCASE, t.sort_rank",
    "added": "t.created DESC, t.sort_rank",
    "length": "t.duration DESC, t.sort_rank",
    "format": "t.format, t.sort_rank",
    "system": "t.genre, t.fmt_key, t.sort_rank",
}
KIND_LABELS = {
    "collection": "Music collection",
    "keygen": "Keygen music (one folder per group)",
    "renders": "Recordings of another folder's tunes",
}
MAX_PAGE = 500


class Scans:
    """Scans run one at a time in a worker thread; asking for more while one runs queues them.
    Each queued item is one folder; tunes are re-sorted after every folder, so each one's tunes
    show up as soon as it's read."""

    def __init__(self, api: Api):
        self.api = api
        self.thread: threading.Thread | None = None
        self.lock = threading.Lock()
        self.queue: list[tuple[str, bool, bool]] = []      # (source, full, failed)
        self.stop_event = threading.Event()
        self.state: dict = {"running": False, "queued": []}

    def running(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    def start(self, only: list[str] | None = None, full: bool = False, failed: bool = False) -> list[str]:
        """Queues the folders (all when only is None); returns the queue's folder names."""
        names = only or [s.name for s in self.api.cfg.sources]
        with self.lock:
            current = self.state.get("source") if self.running() else None
            for n in names:
                if not any(q[0] == n for q in self.queue) and not (n == current and not (full or failed)):
                    self.queue.append((n, full, failed))
            self.state["queued"] = [q[0] for q in self.queue]
            if not self.running():
                self.stop_event.clear()
                self.state = {"running": True, "phase": "starting", "source": None, "done": 0, "total": 0,
                              "files": 0, "unreadable": 0, "started": time.time(), "finished": None,
                              "error": None, "results": {}, "queued": self.state["queued"]}
                self.thread = threading.Thread(target=self._work, name="web-scan", daemon=True)
                self.api.scan_thread = self.thread      # so Subsonic's getScanStatus sees it too
                self.thread.start()
            return list(self.state["queued"])

    def stop(self) -> None:
        """Ends the running scan after the files being read and drops the queue. What was read is
        kept and sorted into tunes; the next scan of that folder reads the rest."""
        with self.lock:
            self.queue.clear()
            self.state["queued"] = []
            if self.running():
                self.stop_event.set()
                self.state["stopping"] = True

    def cancel(self, name: str) -> None:
        with self.lock:
            self.queue = [q for q in self.queue if q[0] != name]
            self.state["queued"] = [q[0] for q in self.queue]

    def _work(self) -> None:
        cfg = self.api.cfg
        errors = []
        try:
            while True:
                with self.lock:
                    if not self.queue:
                        break
                    name, full, failed = self.queue.pop(0)
                    self.state["queued"] = [q[0] for q in self.queue]
                if name not in {s.name for s in cfg.sources}:    # removed while it waited
                    continue
                self.state.update(source=name, phase="listing", done=0, total=0, unreadable=0)
                try:
                    stats = scanner.scan(cfg, only=[name], full=full, failed=failed, progress=self.state.update,
                                         stop=self.stop_event)
                    self.state["results"].update(stats)
                    self.state.update(phase="organizing")
                    with self.api.write_lock:
                        con = db.connect(cfg.db_path)
                        try:
                            self.state["tracks"] = classify.build(con, cfg)
                        finally:
                            con.close()
                    self.api.cache.clear()
                except Exception as e:  # noqa: BLE001 - go on with the next folder
                    log.exception("scan of %s failed", name)
                    errors.append(f"{name}: {type(e).__name__}: {e}")
            stopped = self.stop_event.is_set()
            self.state.update(phase="failed" if errors else "stopped" if stopped else "done", source=None,
                              error="; ".join(errors) or None, stopping=False)
        finally:
            self.state.update(running=False, finished=time.time())


def _read_again_with_new_players(api: Api, scans: Scans) -> None:
    """Once per helpers.VERSION: files nothing could read are read again (in the background),
    since a player added since may know them now."""
    if not any(tools.find(h.tool) for h in helpers.HELPERS):
        return
    with api.write_lock:
        con = db.connect(api.cfg.db_path)
        try:
            seen = con.execute("SELECT value FROM meta WHERE key='helpers_version'").fetchone()
            if seen and seen[0] == helpers.VERSION:
                return
            names = [r[0] for r in con.execute("SELECT DISTINCT source FROM files WHERE decoder = 'none'")]
            con.execute("INSERT OR REPLACE INTO meta VALUES ('helpers_version', ?)", (helpers.VERSION,))
            con.commit()
        finally:
            con.close()
    names = [n for n in names if n in {s.name for s in api.cfg.sources}]
    if names:
        log.info("New players: reading the files nothing could read before again (%s)", ", ".join(names))
        scans.start(only=names, failed=True)


def _slug(text: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "folder"
    name, n = base, 2
    while name in taken:
        name, n = f"{base}-{n}", n + 1
    return name


def _start_dir() -> str:
    for p in ("/music", "/srv/music", "/media", "/mnt", str(Path.home()), "/"):
        if os.path.isdir(p):
            return p
    return "/"


def routes(api: Api, sessions) -> list:
    """(path, handler, methods) for app.py."""
    from starlette.routing import Route
    scans = Scans(api)
    _read_again_with_new_players(api, scans)

    def user_of(request: Request):
        user = sessions.user(request)
        if not user:
            return None, JSONResponse({"error": "Not signed in"}, status_code=401)
        return user, None

    def is_admin(user) -> bool:
        return user.account.admin

    def admin_of(request: Request):
        user, err = user_of(request)
        if err:
            return None, err
        if not is_admin(user):
            return None, JSONResponse({"error": "Only admins can change the library"}, status_code=403)
        return user, None

    def refresh_sources():
        api.folders = [s for s in api.cfg.sources if s.kind != "renders"]
        api.paths = {s.name: str(s.path) for s in api.cfg.sources}
        api.cache.clear()

    # ---- tunes and folders (any signed-in user) -------------------------------------------

    def _tracks(user: str, q: dict) -> dict:
        where, params = ["t.visible = 1"], []
        words = [w.lower() for w in (q.get("q") or "").split() if w]
        for w in words:
            where.append("t.search LIKE ?")
            params.append(f"%{w}%")
        if q.get("format"):
            where.append("t.format = ?")
            params.append(q["format"])
        if q.get("system"):
            where.append("t.genre = ?")
            params.append(q["system"])
        if q.get("fmt"):
            where.append("t.fmt_key = ?")
            params.append(q["fmt"])
        if q.get("source"):
            where.append("t.source = ?")
            params.append(q["source"])
        if q.get("artist"):
            where.append("t.artist_id = ?")
            params.append(q["artist"])
        order = SORTS.get(q.get("sort") or "title", SORTS["title"])
        if q.get("sort") == "played":      # this user's recently played
            sql_from = "tracks t JOIN plays pl ON pl.track = t.id AND pl.user = ?"
            params.insert(0, user)
            order = "pl.last_played DESC"
        else:
            sql_from = "tracks t"
        size = max(1, min(int(q.get("size") or 100), MAX_PAGE))
        offset = max(0, int(q.get("offset") or 0))
        cond = " AND ".join(where)
        total = api.q1(f"SELECT COUNT(*) FROM {sql_from} WHERE {cond}", *params)[0]
        ids = [r[0] for r in api.q(f"SELECT t.id FROM {sql_from} WHERE {cond} ORDER BY {order} LIMIT ? OFFSET ?",
                                   *params, size, offset)]
        rows = api.q(SONG_SQL + f" WHERE t.id IN {api._in(ids)}", *ids) if ids else []
        pos = {i: n for n, i in enumerate(ids)}
        rows.sort(key=lambda r: pos[r["id"]])
        return {"total": total, "offset": offset, "song": api.songs(user, rows)}

    async def tracks(request: Request) -> Response:
        user, err = user_of(request)
        if err:
            return err
        return JSONResponse(await run_in_threadpool(_tracks, user, dict(request.query_params)))

    def _filters() -> dict:
        def build():
            fmts = api.q("SELECT format, COUNT(*) n FROM tracks WHERE visible = 1 GROUP BY format ORDER BY n DESC")
            srcs = api.q("SELECT source, COUNT(*) n FROM tracks WHERE visible = 1 GROUP BY source")
            counts = {r["source"]: r["n"] for r in srcs}
            total = sum(counts.values())
            return {"total": total,
                    "formats": [{"name": r["format"], "count": r["n"]} for r in fmts],
                    "sources": [{"name": s.name, "label": s.label, "count": counts.get(s.name, 0)}
                                for s in api.cfg.sources if s.kind != "renders"]}
        return api.cached("web-filters", build)

    def _systems() -> dict:
        def build():
            rows = api.q("SELECT genre, fmt_key, COUNT(*) n, CAST(SUM(duration) AS INTEGER) secs FROM tracks "
                         "WHERE visible = 1 GROUP BY genre, fmt_key")
            out: dict[str, dict] = {}
            for r in rows:
                s = out.setdefault(r["genre"], {"name": r["genre"], "count": 0, "seconds": 0, "formats": []})
                s["count"] += r["n"]
                s["seconds"] += r["secs"] or 0
                s["formats"].append({"key": r["fmt_key"], "name": systems.format_name(r["fmt_key"]),
                                     "count": r["n"]})
            for s in out.values():
                s["formats"].sort(key=lambda f: -f["count"])
            return {"systems": sorted(out.values(), key=lambda s: -s["count"])}
        return api.cached("web-systems", build)

    async def systems_list(request: Request) -> Response:
        user, err = user_of(request)
        if err:
            return err
        return JSONResponse(await run_in_threadpool(_systems))

    async def filters(request: Request) -> Response:
        user, err = user_of(request)
        if err:
            return err
        return JSONResponse(await run_in_threadpool(_filters))

    def _tree(source: str) -> dict:
        """dir -> {"dirs": {name: tune count below}, "ids": [track ids directly inside]}."""
        def build():
            tree: dict[str, dict] = {}
            rows = api.q("SELECT t.id, f.relpath FROM tracks t JOIN files f ON f.id = t.file_id "
                         "WHERE t.visible = 1 AND t.source = ? ORDER BY f.relpath COLLATE NOCASE, t.subsong",
                         source)
            for tid, rel in rows:
                parts = rel.split("/")
                d = ""
                for name in parts[:-1]:
                    node = tree.setdefault(d, {"dirs": {}, "ids": []})
                    node["dirs"][name] = node["dirs"].get(name, 0) + 1
                    d = f"{d}/{name}" if d else name
                tree.setdefault(d, {"dirs": {}, "ids": []})["ids"].append(tid)
            return tree
        return api.cached(("web-tree", source), build)

    def _folder(user: str, q: dict) -> dict:
        source = q.get("source") or ""
        if not source:
            f = _filters()
            return {"source": None, "path": "", "dirs": [{"name": s["label"], "source": s["name"], "path": "",
                                                          "count": s["count"]} for s in f["sources"]],
                    "total": 0, "song": []}
        if source not in api.paths:
            return {"error": "No such folder"}
        path = (q.get("path") or "").strip("/")
        node = _tree(source).get(path, {"dirs": {}, "ids": []})
        size = max(1, min(int(q.get("size") or 200), MAX_PAGE))
        offset = max(0, int(q.get("offset") or 0))
        ids = node["ids"][offset:offset + size]
        rows = api.q(SONG_SQL + f" WHERE t.id IN {api._in(ids)}", *ids) if ids else []
        pos = {i: n for n, i in enumerate(ids)}
        rows.sort(key=lambda r: pos[r["id"]])
        label = next((s.label for s in api.cfg.sources if s.name == source), source)
        dirs = sorted(node["dirs"].items(), key=lambda kv: kv[0].lower())
        return {"source": source, "label": label, "path": path,
                "dirs": [{"name": n, "source": source, "path": f"{path}/{n}" if path else n, "count": c} for n, c in dirs],
                "total": len(node["ids"]), "offset": offset, "song": api.songs(user, rows)}

    async def folder(request: Request) -> Response:
        user, err = user_of(request)
        if err:
            return err
        return JSONResponse(await run_in_threadpool(_folder, user, dict(request.query_params)))

    # ---- library admin ------------------------------------------------------------------

    def _sources() -> dict:
        files = {r["source"]: (r["n"], r["bad"]) for r in api.q(
            "SELECT source, COUNT(*) n, SUM(decoder = 'none') bad FROM files GROUP BY source")}
        tunes = {r["source"]: r["n"] for r in api.q("SELECT source, COUNT(*) n FROM tracks WHERE visible = 1 GROUP BY source")}
        last = api.q1("SELECT value FROM meta WHERE key='last_scan'")
        return {"sources": [{"name": s.name, "label": s.label, "path": str(s.path), "kind": s.kind,
                             "kind_label": KIND_LABELS.get(s.kind, s.kind), "renders_of": s.renders_of,
                             "origin": s.origin, "exists": s.path.is_dir(),
                             "files": files.get(s.name, (0, 0))[0], "unreadable": files.get(s.name, (0, 0))[1] or 0,
                             "tunes": tunes.get(s.name, 0)} for s in api.cfg.sources],
                "kinds": [{"value": k, "label": v} for k, v in KIND_LABELS.items()],
                "last_scan": int(last["value"]) if last else None,
                "scan": scans.state}

    async def sources(request: Request) -> Response:
        user, err = admin_of(request)
        if err:
            return err
        return JSONResponse(await run_in_threadpool(_sources))

    async def browse(request: Request) -> Response:
        user, err = admin_of(request)
        if err:
            return err
        path = request.query_params.get("path") or _start_dir()
        p = Path(path).expanduser()
        try:
            p = p.resolve(strict=True)
            dirs = sorted((e.name for e in os.scandir(p) if not e.name.startswith(".")
                           and e.is_dir(follow_symlinks=True)), key=str.lower)
        except (OSError, RuntimeError) as e:
            return JSONResponse({"path": str(p), "error": e.strerror or str(e)}, status_code=400)
        return JSONResponse({"path": str(p), "parent": str(p.parent) if p.parent != p else None, "dirs": dirs})

    async def add_source(request: Request) -> Response:
        user, err = admin_of(request)
        if err:
            return err
        body = await request.json()
        path = Path(str(body.get("path") or "")).expanduser()
        kind = body.get("kind") or "collection"
        if not path.is_absolute() or not path.is_dir():
            return JSONResponse({"error": "Pick an existing folder"}, status_code=400)
        if kind not in KINDS:
            return JSONResponse({"error": "Unknown kind"}, status_code=400)
        path = path.resolve()
        for s in api.cfg.sources:
            sp = s.path.resolve() if s.path.exists() else s.path
            if sp == path or path.is_relative_to(sp) or sp.is_relative_to(path):
                return JSONResponse({"error": f"That overlaps “{s.label}” ({s.path})"}, status_code=400)
        renders_of = body.get("renders_of") if kind == "renders" else None
        if kind == "renders" and renders_of not in {s.name for s in api.cfg.sources if s.kind != "renders"}:
            return JSONResponse({"error": "Pick the folder these are recordings of"}, status_code=400)
        label = (str(body.get("label") or "").strip() or path.name)[:80]
        name = _slug(label, {s.name for s in api.cfg.sources})
        api.cfg.sources.append(Source(name=name, path=path, kind=kind, label=label, renders_of=renders_of, origin="web"))
        config.write_web_sources(api.cfg)
        refresh_sources()
        queued = scans.start(only=[name]) if body.get("scan", True) else []
        return JSONResponse({"name": name, "queued": queued, "scanning_now": scans.state.get("source")})

    async def remove_source(request: Request) -> Response:
        user, err = admin_of(request)
        if err:
            return err
        name = (await request.json()).get("name")
        src = next((s for s in api.cfg.sources if s.name == name), None)
        if not src:
            return JSONResponse({"error": "No such folder"}, status_code=404)
        if src.origin != "web":
            return JSONResponse({"error": "This folder is set in the config file; remove it there"}, status_code=400)
        if scans.running() and scans.state.get("source") == name:
            return JSONResponse({"error": "That folder is being scanned; wait for it to finish"}, status_code=409)
        scans.cancel(name)
        api.cfg.sources[:] = [s for s in api.cfg.sources if s.name != name]
        config.write_web_sources(api.cfg)
        refresh_sources()

        def run():
            with api.write_lock:
                con = db.connect(api.cfg.db_path)
                try:
                    con.execute("DELETE FROM files WHERE source = ?", (name,))
                    con.commit()
                    classify.build(con, api.cfg)
                finally:
                    con.close()
            api.cache.clear()
        await run_in_threadpool(run)
        return JSONResponse({})

    async def scan(request: Request) -> Response:
        user, err = admin_of(request)
        if err:
            return err
        if request.method == "POST":
            body = await request.json()
            only = [body["source"]] if body.get("source") else None
            if only and only[0] not in api.paths:
                return JSONResponse({"error": "No such folder"}, status_code=404)
            if not api.cfg.sources:
                return JSONResponse({"error": "Add a folder first"}, status_code=400)
            if body.get("stop"):
                scans.stop()
            else:
                scans.start(only=only, full=bool(body.get("full")), failed=bool(body.get("failed")))
        return JSONResponse(scans.state)

    # ---- unreadable files: why each one couldn't be read ------------------------------------

    def _unreadable(source: str) -> list[dict]:
        """Every unreadable file of a source, with its reason. The first bytes are looked at only
        where the extension and message don't already say why."""
        from .. import unreadable as why
        root = api.paths.get(source)
        out = []
        looks = 0
        for r in api.q("SELECT relpath, ext, size, mtime, error FROM files WHERE source = ? AND decoder = 'none' "
                       "ORDER BY relpath", source):
            e = why.explain(r["ext"], r["error"], r["size"])
            if e["key"] in ("damaged", "unknown") and root and looks < 2000:
                looks += 1
                e = why.explain(r["ext"], r["error"], r["size"], why.safe_path(root, r["relpath"]), look=True)
            mtime = r["mtime"] / 1e9 if r["mtime"] > 1e12 else r["mtime"]       # stored in nanoseconds
            out.append({"relpath": r["relpath"], "ext": r["ext"], "size": r["size"], "mtime": int(mtime), **e})
        return out

    async def unreadable_list(request: Request) -> Response:
        user, err = admin_of(request)
        if err:
            return err
        q = request.query_params
        source = q.get("source", "")
        src = next((s for s in api.cfg.sources if s.name == source), None)
        if not src:
            return JSONResponse({"error": f"No music folder called {source}"}, status_code=404)
        files = await run_in_threadpool(_unreadable, source)
        groups: dict[str, dict] = {}
        for f in files:
            g = groups.setdefault(f["key"], {"key": f["key"], "headline": f["headline"],
                                             "explanation": f["explanation"] if f["key"] != "not-music" else
                                             "These are other kinds of files with a music file's name.",
                                             "count": 0, "exts": {}})
            g["count"] += 1
            g["exts"][f["ext"]] = g["exts"].get(f["ext"], 0) + 1
        key = q.get("key")
        shown = [f for f in files if not key or f["key"] == key]
        offset, size = int(q.get("offset") or 0), min(int(q.get("size") or 200), 1000)
        return JSONResponse({"source": source, "label": src.label, "total": len(files),
                             "groups": sorted(groups.values(), key=lambda g: -g["count"]),
                             "key": key, "matching": len(shown), "offset": offset, "files": shown[offset:offset + size]})

    async def unreadable_file(request: Request) -> Response:
        """The original file, for a closer look (admins only)."""
        from .. import unreadable as why
        user, err = admin_of(request)
        if err:
            return err
        q = request.query_params
        root = api.paths.get(q.get("source", ""))
        path = why.safe_path(root, q.get("relpath", "")) if root else None
        if not path or not api.q1("SELECT 1 FROM files WHERE source = ? AND relpath = ?", q.get("source"), q.get("relpath")):
            return JSONResponse({"error": "No such file in the catalog"}, status_code=404)
        if not os.path.isfile(path):
            return JSONResponse({"error": "The file isn't there any more"}, status_code=404)
        return FileResponse(path, filename=os.path.basename(path), media_type="application/octet-stream")

    def safe(fn):
        """Any failure answers with JSON the page can show, never a bare 500 page."""
        async def wrapped(request: Request) -> Response:
            try:
                return await fn(request)
            except Exception as e:  # noqa: BLE001
                log.exception("%s failed", request.url.path)
                return JSONResponse({"error": f"{type(e).__name__}: {e}"}, status_code=500)
        return wrapped

    tracks, filters, folder, sources, browse, add_source, remove_source, scan, unreadable_list, unreadable_file = map(safe, (
        tracks, filters, folder, sources, browse, add_source, remove_source, scan, unreadable_list, unreadable_file))
    return [
        Route("/web/tracks", tracks),
        Route("/web/filters", filters),
        Route("/web/systems", systems_list),
        Route("/web/folder", folder),
        Route("/web/admin/sources", sources),
        Route("/web/admin/browse", browse),
        Route("/web/admin/sources/add", add_source, methods=["POST"]),
        Route("/web/admin/sources/remove", remove_source, methods=["POST"]),
        Route("/web/admin/scan", scan, methods=["GET", "POST"]),
        Route("/web/admin/unreadable", unreadable_list),
        Route("/web/admin/unreadable/file", unreadable_file),
    ]
