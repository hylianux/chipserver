"""SQLite catalog.

`files` holds what the scanner read from each file (one row per file, raw metadata).
`tracks` is derived from `files` by classify.py (one row per playable song, with the artist /
album / title the API shows). Rebuilding `tracks` never needs a rescan.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    id            INTEGER PRIMARY KEY,
    source        TEXT NOT NULL,          -- config source name
    relpath       TEXT NOT NULL,          -- path inside the source, '/'-separated
    size          INTEGER NOT NULL,
    mtime         INTEGER NOT NULL,       -- ns
    md5           TEXT,                   -- NULL for renders (not hashed)
    ext           TEXT NOT NULL,
    decoder       TEXT NOT NULL,          -- openmpt | gme | sid | midi | ym | sc68 | ahx | audio | none
    error         TEXT,                   -- why no decoder could read it
    format        TEXT,                   -- short format id (xm, it, nsf, ...)
    format_long   TEXT,
    tracker       TEXT,
    title         TEXT,
    artist        TEXT,
    released      TEXT,
    message       TEXT,                   -- module comment / song message
    names_text    TEXT,                   -- sample + instrument names, one per line
    channels      INTEGER,
    subsongs      INTEGER NOT NULL DEFAULT 1,
    start_subsong INTEGER NOT NULL DEFAULT 0,
    duration      REAL,                   -- seconds, default subsong; NULL/0 = unknown
    extra         TEXT,                   -- JSON: decoder-specific details
    scanned_at    INTEGER NOT NULL,
    UNIQUE (source, relpath)
);
CREATE INDEX IF NOT EXISTS files_md5 ON files(md5);

CREATE TABLE IF NOT EXISTS tracks (
    id              TEXT PRIMARY KEY,     -- stable: hash of source + relpath + subsong
    file_id         INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    subsong         INTEGER NOT NULL DEFAULT 0,
    source          TEXT NOT NULL,
    title           TEXT NOT NULL,
    artist          TEXT NOT NULL,        -- shown artist (keygen: the cracking group)
    composer        TEXT,                 -- who wrote the tune, when we can tell
    composer_from   TEXT,                 -- artist-field | message | names | header
    album           TEXT NOT NULL,
    album_id        TEXT NOT NULL,
    artist_id       TEXT NOT NULL,
    track_no        INTEGER,
    duration        REAL NOT NULL,        -- seconds, never 0 (estimated when unknown)
    duration_known  INTEGER NOT NULL,
    format          TEXT NOT NULL,        -- shown as the song's suffix
    playback        TEXT NOT NULL,        -- openmpt | gme | sid | midi | direct | render | none
    render_file_id  INTEGER REFERENCES files(id),  -- a matching recording in a renders source
    dup_of          TEXT                  -- id of the copy we show instead (same md5)
);
CREATE INDEX IF NOT EXISTS tracks_album ON tracks(album_id);
CREATE INDEX IF NOT EXISTS tracks_artist ON tracks(artist_id);
CREATE INDEX IF NOT EXISTS tracks_file ON tracks(file_id);

CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript(SCHEMA)
    return con
