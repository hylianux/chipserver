"""`chipserver sampler`: one track per file extension (and per way it plays), as a playlist.

Counts every extension in the sources (including files the scanner skips), picks a playable
track for each (extension, playback route), saves a public "Format sampler" playlist, and writes
a report to data/format-sampler.md.
"""

from __future__ import annotations

import os
import threading
import time
from collections import Counter, defaultdict

from . import db
from .api.subsonic import create_playlist
from .config import Config
from .scanner import AUDIO_EXTS, SKIP_EXTS, SKIP_NAMES

NAME = "Format sampler"
ROUTES = {
    "openmpt": "libopenmpt",
    "gme": "libgme (native)",
    "sid": "libsidplayfp (native)",
    "midi": "FluidSynth (native)",
    "hvl": "HivelyTracker replayer (native)",
    "sc68": "libsc68 (native)",
    "xmp": "libxmp (native)",
    "direct": "audio file",
    "recording": "Winamp recording",
}


def survey(cfg: Config) -> dict[str, Counter]:
    """Extension counts per source, from a fresh listing (sources are only read)."""
    out = {}
    for src in cfg.sources:
        c = Counter()
        for dirpath, _dirs, files in os.walk(src.path):
            for f in files:
                c[f.rsplit(".", 1)[-1].lower() if "." in f else "(none)"] += 1
        out[src.name] = c
    return out


def route(row, prefer_recordings: tuple[str, ...]) -> str:
    pb = row["playback"]
    if pb == "render" or (row["render_file_id"] and pb in prefer_recordings):
        return "recording"
    return pb


def build(cfg: Config, owner: str | None = None, walk: bool = True) -> str:
    con = db.connect(cfg.db_path)
    owner = owner or next((u.name for u in cfg.users if u.admin), None) or (cfg.users[0].name if cfg.users else "admin")
    counts = survey(cfg) if walk else {}

    # candidates: visible tracks; per (ext, route) prefer a known length between 1 and 4 minutes
    picks: dict[tuple[str, str], object] = {}
    for r in con.execute("""SELECT t.*, f.ext FROM tracks t JOIN files f ON f.id = t.file_id WHERE t.visible = 1
                            ORDER BY (t.duration_known = 1 AND t.duration BETWEEN 60 AND 240) DESC, t.id"""):
        key = (r["ext"], route(r, cfg.prefer_recordings))
        picks.setdefault(key, r)
        if r["playback"] == "midi" and r["render_file_id"] is None:
            picks.setdefault((r["ext"], "midi"), r)
    # what the catalog holds but can't show (no decoder, no recording)
    hidden = Counter((r["ext"], r["source"]) for r in con.execute(
        "SELECT f.ext, t.source FROM tracks t JOIN files f ON f.id = t.file_id WHERE t.playback = 'none' AND t.dup_of IS NULL"))
    indexed = Counter((r["ext"], r["source"]) for r in con.execute("SELECT ext, source FROM files"))

    ordered = sorted(picks.items(), key=lambda kv: (kv[0][0], kv[0][1]))
    lock = threading.Lock()
    for r in con.execute("SELECT id FROM playlists WHERE name=? AND owner=?", (NAME, owner)).fetchall():
        con.execute("DELETE FROM playlist_tracks WHERE playlist=?", (r["id"],))
        con.execute("DELETE FROM playlists WHERE id=?", (r["id"],))
    con.commit()
    pid = create_playlist(con, lock, owner, NAME, [r["id"] for _, r in ordered],
                          comment="One track per file extension and playback route (chipserver sampler)", public=True)

    # report
    lines = [f"# {NAME}", "",
             f"Built {time.strftime('%Y-%m-%d %H:%M')} by `chipserver sampler`. Playlist **{NAME}** "
             f"(id `{pid}`, owner `{owner}`, public): {len(ordered)} tracks, one per extension and playback route.",
             f"Recordings preferred over native emulation for: **{', '.join(cfg.prefer_recordings) or 'nothing'}** "
             "(`[render] prefer_recordings`).", "",
             "SOFA King has no playlist view: search for the titles below instead.", "",
             "## Playlist", "",
             "| # | ext | plays via | title | artist | album | length |", "|---|---|---|---|---|---|---|"]
    for n, ((ext, rt), r) in enumerate(ordered, 1):
        m, s = divmod(int(r["duration"]), 60)
        est = "" if r["duration_known"] else " (est.)"
        lines.append(f"| {n} | {ext} | {ROUTES.get(rt, rt)} | {r['title']} | {r['artist']} | {r['album']} | {m}:{s:02d}{est} |")
    lines += ["", "## Not playable yet (hidden from clients)", ""]
    if hidden:
        lines += ["| ext | source | files |", "|---|---|---|"]
        lines += [f"| {e} | {s} | {n} |" for (e, s), n in sorted(hidden.items(), key=lambda kv: -kv[1])]
    else:
        lines.append("Nothing.")
    if counts:
        lines += ["", "## Every extension in the sources", "",
                  "Counted from a fresh listing. *skipped* = not music (pictures, text, scripts); "
                  "*recordings* = the renders source, used as a fallback, never shown on its own.", "",
                  "| source | ext | files | indexed |", "|---|---|---|---|"]
        for src in cfg.sources:
            for ext, n in counts[src.name].most_common():
                if src.kind == "renders":
                    note = "recordings" if ext in AUDIO_EXTS else "skipped"
                elif ext in SKIP_EXTS or ext in {x.split(".")[-1] for x in SKIP_NAMES}:
                    note = "skipped"
                else:
                    note = str(indexed.get((ext, src.name), 0))
                lines.append(f"| {src.name} | {ext} | {n} | {note} |")
    report = cfg.data_dir / "format-sampler.md"
    report.write_text("\n".join(lines) + "\n")
    con.close()
    return f"playlist {pid} with {len(ordered)} tracks; report: {report}"
