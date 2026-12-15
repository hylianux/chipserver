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
    dup_of          TEXT,                 -- id of the copy we show instead (same md5)
    visible         INTEGER NOT NULL,     -- shown by the API: not a duplicate, and playable
    genre           TEXT NOT NULL,
    created         INTEGER NOT NULL,     -- file mtime, unix seconds
    search          TEXT NOT NULL,        -- lowercased title/artist/album/composer/file name
    sort_rank       INTEGER NOT NULL      -- position in the global title order
);
CREATE INDEX IF NOT EXISTS tracks_order ON tracks(visible, sort_rank, source, id);
CREATE INDEX IF NOT EXISTS tracks_genre ON tracks(genre, sort_rank);

-- Derived from visible tracks by classify.
CREATE TABLE IF NOT EXISTS albums (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    artist      TEXT NOT NULL,
    artist_id   TEXT NOT NULL,
    source      TEXT NOT NULL,
    song_count  INTEGER NOT NULL,
    duration    INTEGER NOT NULL,
    genre       TEXT NOT NULL,
    created     INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS albums_artist ON albums(artist_id);
CREATE TABLE IF NOT EXISTS artists (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    album_count INTEGER NOT NULL,
    song_count  INTEGER NOT NULL
);

-- Per-user state; never touched by scan or classify.
CREATE TABLE IF NOT EXISTS stars (
    user TEXT NOT NULL, item TEXT NOT NULL, kind TEXT NOT NULL, starred_at INTEGER NOT NULL,
    PRIMARY KEY (user, item)
);
CREATE TABLE IF NOT EXISTS playlists (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, owner TEXT NOT NULL, comment TEXT NOT NULL DEFAULT '',
    public INTEGER NOT NULL DEFAULT 0, created INTEGER NOT NULL, changed INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS playlist_tracks (
    playlist TEXT NOT NULL, pos INTEGER NOT NULL, track TEXT NOT NULL, PRIMARY KEY (playlist, pos)
);
CREATE TABLE IF NOT EXISTS plays (
    user TEXT NOT NULL, track TEXT NOT NULL, count INTEGER NOT NULL, last_played INTEGER NOT NULL,
    PRIMARY KEY (user, track)
);
CREATE INDEX IF NOT EXISTS tracks_album ON tracks(album_id);
CREATE INDEX IF NOT EXISTS tracks_artist ON tracks(artist_id);
CREATE INDEX IF NOT EXISTS tracks_file ON tracks(file_id);

CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);

-- Folders added in the web player (the config file's [[source]] blocks are the others).
CREATE TABLE IF NOT EXISTS sources (
    name        TEXT PRIMARY KEY,
    label       TEXT NOT NULL,
    path        TEXT NOT NULL,
    kind        TEXT NOT NULL,
    renders_of  TEXT,
    added       INTEGER NOT NULL
);
"""


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute("PRAGMA foreign_keys=ON")
    cols = {r[1] for r in con.execute("PRAGMA table_info(tracks)")}
    idx = {r[1]: r for r in con.execute("PRAGMA index_list(tracks)")}
    if idx.get("tracks_order") and len(con.execute("PRAGMA index_info(tracks_order)").fetchall()) != 4:
        con.execute("DROP INDEX tracks_order")
    if cols and "sort_rank" not in cols:   # derived table from an older version: rebuilt by classify
        con.execute("DROP TABLE tracks")
    con.executescript(SCHEMA)
    return con


def connect_readonly(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con
