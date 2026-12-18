"""Builds `tracks` (what clients see) from `files` (what the scanner read).

Rules:
- keygen sources: one folder per cracking group. Artist = the group (from the folder), album =
  "<Group> – Keygen Music", title = file name without the "Group - " prefix (keeps kg/crk/trn).
  The tune's real composer, when the module names one, goes in `composer`.
- collection sources: title = module title (else file name), artist = module artist or a composer
  found in the comment / sample names, else "Unknown Artist". Known artists get one album each;
  unknown ones are grouped per top-level folder ("modCollection – A").
- renders sources: no tracks of their own; a recording whose group/name matches a keygen file is
  linked to it (render_file_id) so formats we can't synthesize yet still play.
- duplicates (same md5): one copy is shown, the others get dup_of. Keygen copies win.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
import unicodedata

from . import systems
from .config import Config

DEFAULT_DURATION = 180.0
LOOP_CAP, LOOP_PLAY = 600.0, 300.0   # see "looping tune" below
# bump when build() sorts things differently: the server re-sorts an older catalog on start
VERSION = "3"
MIN_ALBUM = 3              # an artist's own album needs at least this many tunes
ALBUM_CHUNK = 250          # unknown-artist buckets are split into albums of about this size
UNKNOWN_ARTIST = "Unknown Artist"

# How each decoder will play (milestone 3); 'render' = only via a matching recording.
PLAYBACK = {"openmpt": "openmpt", "gme": "gme", "sid": "sid", "midi": "midi", "hvl": "hvl", "sc68": "sc68",
            "xmp": "xmp", "audio": "direct", "adplug": "adplug", "asap": "asap", "v2m": "v2m", "uade": "uade"}

_TAG_RE = re.compile(r"\s+(kg|keygen|crk|crack|trn|trainer|intro|patch|installer|loader|dox|unp|cr)\.?$", re.I)


def _silent_recording(con, cfg, file_id) -> bool:
    """True if a recording has no sound above -60 dBFS (checked only for the rare tunes an
    emulator renders as silence)."""
    import subprocess
    r = con.execute("SELECT source, relpath FROM files WHERE id=?", (file_id,)).fetchone()
    src = next((x for x in cfg.sources if r and x.name == r["source"]), None)
    if not src:
        return False
    out = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-i", str(src.path / r["relpath"]),
                          "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True)
    m = re.search(r"max_volume: (-?[\d.]+) dB", out.stderr)
    return bool(m) and float(m.group(1)) < -60


def stable_id(*parts) -> str:
    return hashlib.sha1("\x1f".join(map(str, parts)).encode()).hexdigest()[:16]


def norm_key(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "", s)


# ---- composer heuristics -------------------------------------------------------------------

_NAME = r"([A-Za-z0-9][\w.'&/\\$!^*+-]*(?:[ _][A-Za-z0-9][\w.'&/\\$!^*+-]*){0,2})"
# "composed by X" beats a bare "by X"; "ripped / extracted / sampled / played by X" never names the composer.
_STRONG_RE = re.compile(
    r"(?:music|tune|song|module|composed|written|made|done|created|tracked|remixed|arranged|composition)"
    r"\s+by\s*[:\-=~]?\s*" + _NAME, re.I)
_BY_RE = re.compile(r"(?<![a-z])(?:(\w+)\s+)?by\s*[:\-=~]?\s*" + _NAME, re.I)
_NOT_COMPOSER = {"ripped", "extracted", "extracked", "sampled", "samples", "sample", "converted", "conv",
                 "ported", "uploaded", "played", "distributed", "released", "sung", "performed", "sponsored",
                 "spread", "cracked", "coded", "code", "gfx", "graphics", "logo", "drawn", "presented",
                 "brought", "supplied", "sent", "fixed", "edited", "hacked", "translated", "mastered"}
# Tool credits that look like composer credits ("Ripped'n'Converted with Pro-Wizard 2.20 written by Gryzor!")
_TOOL_CREDIT_RE = re.compile(r"(?is)pro-?wi(?:zard|z)\b.{0,60}?\bby\s+\S+")
_COPY_RE = re.compile(r"(?:\(c\)|©|copyright)\s*(?:\d{2,4}\s*[,/-]?\s*)?(?:by\s+)?" + _NAME, re.I)
_STOP = {
    "me", "the", "a", "an", "my", "myself", "using", "use", "far", "now", "way", "this", "that", "it",
    "him", "her", "them", "us", "you", "your", "someone", "somebody", "anyone", "nobody", "unknown",
    "and", "of", "in", "on", "for", "to", "with", "from", "at", "is", "was", "be", "all", "some",
    "hand", "night", "day", "default", "fasttracker", "impulse", "protracker", "screamtracker",
    "modplug", "openmpt", "milkytracker", "renoise", "sample", "samples", "instrument", "instruments",
    "greetings", "greets", "greetz", "thanks", "everyone", "everybody", "people", "friends", "god",
    "request", "accident", "mistake", "chance", "heart", "ear", "hands", "default", "itself",
}


def _clean_name(raw: str) -> str | None:
    words = re.split(r"[ _]+", raw.strip())
    # stop at words that end a name ("by Foo in 1995", "by Foo of Bar" is kept whole below)
    out = []
    for w in words:
        lw = w.lower().strip(".,;:!-")
        if out and (lw in {"in", "on", "at", "for", "from", "with", "and", "using", "to", "is", "was",
                           "done", "made", "music", "greets", "greetings", "call", "contact", "email",
                           "tel", "phone", "http", "www"} or re.fullmatch(r"\d{2,4}", lw)):
            break
        out.append(w)
    while len(out) > 1 and out[-1].lower().strip(".,;:!") in {"of", "and", "&", "from", "/", "-", "the"}:
        out.pop()   # "pink of" <next sample name> -> "pink"
    name = " ".join(out).strip(" .,;:!-_=~*'\"")
    name = name.replace("\\", "/").rstrip("/")
    if not name or len(name) < 2 or len(name) > 32:
        return None
    if name.lower() in _STOP or name.lower().startswith("the ") or not re.search(r"[A-Za-z]", name):
        return None
    if re.fullmatch(r"\d{2,4}", name):
        return None
    return name


_ARTIST_TAIL_RE = re.compile(
    r"(?:['’]s\s+(?:works?|tunes?|mods?|modules?)|\s+(?:works?|tunes?)|[\s,(/\-]*(?:\(c\)|©)?\s*'?(?:19|20)?\d\d"
    r"(?:\s*[-–/]\s*'?(?:19|20)?\d\d)?\)?)\s*$", re.I)


def tidy_artist(name: str) -> str:
    """'Purple Motion 1994-95' / 'Purple Motion's works' / 'foo (c) 1996' -> the bare name."""
    prev = None
    name = name.strip()
    while name != prev:
        prev = name
        cut = _ARTIST_TAIL_RE.sub("", name).strip(" .,;:-_/")
        if len(cut) >= 2:
            name = cut
    return name


def handle(credit: str) -> str:
    """Scene credits are 'handle/group' or 'handle of group': artists are grouped by the handle."""
    h = re.split(r"\s*/\s*|\s+of\s+|\s*\^\s*", credit, maxsplit=1, flags=re.I)[0].strip(" .,-_")
    return h if len(h) >= 2 else credit


def find_composer(artist: str | None, message: str | None, names: str | None) -> tuple[str | None, str | None]:
    if artist and _clean_name(artist.split("\n")[0][:40]) is not None:
        return tidy_artist(artist.split("\n")[0])[:64], "artist-field"
    texts = []
    for text, origin in ((message, "message"), (names, "names")):
        if text:
            text = _TOOL_CREDIT_RE.sub(" ", text)
            texts.append((text, origin))
            if origin == "names":   # 22-char fragments: also try them joined, so phrases can span lines
                texts.append((" ".join(l.strip() for l in text.splitlines()), origin))
    for text, origin in texts:
        for m in _STRONG_RE.finditer(text):
            if n := _clean_name(m.group(1)):
                return tidy_artist(n), origin
    for text, origin in texts:
        for m in _BY_RE.finditer(text):
            if (m.group(1) or "").lower() in _NOT_COMPOSER:
                continue
            if n := _clean_name(m.group(2)):
                return tidy_artist(n), origin
        for m in _COPY_RE.finditer(text):
            if n := _clean_name(m.group(1)):
                return tidy_artist(n), origin
    return None, None


# ---- title helpers -------------------------------------------------------------------------

def _stem(relpath: str) -> str:
    name = relpath.rsplit("/", 1)[-1]
    return name.rsplit(".", 1)[0] if "." in name else name


def _usable_title(t: str | None) -> bool:
    if not t:
        return False
    t = t.strip()
    return len(t) >= 2 and bool(re.search(r"[A-Za-z0-9]", t)) and not re.fullmatch(r"[-_.~=* ]+|untitled|noname|new song", t, re.I)


def keygen_title(group: str, relpath: str) -> str:
    stem = _stem(relpath)
    if " - " in stem:
        head, rest = stem.split(" - ", 1)
        if norm_key(head) == norm_key(group) or len(head) <= 24:
            stem = rest
    return stem.strip() or _stem(relpath)


def album_letter(relpath: str) -> str:
    top = relpath.split("/", 1)[0] if "/" in relpath else ""
    if top == "_":
        return "hex-named"
    return (top or "misc").upper()


# ---- build ---------------------------------------------------------------------------------

def outdated(con: sqlite3.Connection) -> bool:
    """True when the catalog has files sorted by an older version of build()."""
    if not con.execute("SELECT 1 FROM files LIMIT 1").fetchone():
        return False
    r = con.execute("SELECT value FROM meta WHERE key='classify_version'").fetchone()
    return not r or r[0] != VERSION


def build(con: sqlite3.Connection, cfg: Config) -> dict:
    t0 = time.time()
    kinds = {s.name: s for s in cfg.sources}
    con.execute("DELETE FROM tracks")

    # renders: (renders_of source, group key, name key) -> file id
    renders = {}
    render_sources = {s.name for s in cfg.sources if s.kind == "renders"}
    for r in con.execute("SELECT id, source, relpath FROM files"):
        if r["source"] not in render_sources:
            continue
        target = kinds[r["source"]].renders_of
        parts = r["relpath"].split("/")
        group = parts[0] if len(parts) > 1 else ""
        renders.setdefault((target, norm_key(group), norm_key(_stem(r["relpath"]))), r["id"])

    rows = []
    for f in con.execute("SELECT * FROM files ORDER BY source, relpath"):
        src = kinds.get(f["source"])
        if src is None or src.kind == "renders" or f["decoder"] == "companion":
            continue                       # recordings and companion files (StarTrekker .nt) get no track
        parts = f["relpath"].split("/")
        composer, composer_from = find_composer(f["artist"], f["message"], f["names_text"])
        if src.kind == "keygen":
            group = parts[0] if len(parts) > 1 else "Various"
            folder = group
            stem = _stem(f["relpath"])
            if group.startswith("!") and " - " in stem:   # "!Others": the group is in the file name
                group = stem.split(" - ", 1)[0].strip() or group
            if group.lower() == "freedoom":
                artist, album = "Freedoom", "Freedoom – MIDI"
                title = f["title"] if _usable_title(f["title"]) and not re.fullmatch(r"track \d+", f["title"] or "", re.I) else _stem(f["relpath"])
            else:
                artist, album = group, f"{group} – Keygen Music"
                title = keygen_title(group, f["relpath"])
            render_id = renders.get((src.name, norm_key(folder), norm_key(stem)))
        else:
            title = f["title"].strip() if _usable_title(f["title"]) else _stem(f["relpath"])
            artist = handle(composer) if composer else UNKNOWN_ARTIST
            album = f"{artist} – Modules" if composer else None   # bucketed below
            render_id = None
        playback = PLAYBACK.get(f["decoder"], "none")
        if playback == "sc68" and f["extra"] and json.loads(f["extra"]).get("silent"):
            playback = "none"          # libsc68 renders this one as silence: a recording or nothing
            if render_id and _silent_recording(con, cfg, render_id):
                render_id = None       # the recording is silent too: the file itself is broken
        if playback == "none" and render_id:
            playback = "render"
        dur = f["duration"] or 0.0
        if not dur and render_id:
            r = con.execute("SELECT duration FROM files WHERE id=?", (render_id,)).fetchone()
            dur = (r and r["duration"]) or 0.0
        if not (0 < dur < 4 * 3600):   # libopenmpt reports inf for some endless loops
            dur = 0.0
        known = dur > 0
        if not f["duration"] and playback in ("gme", "sid", "hvl", "sc68", "xmp", "adplug", "asap", "v2m", "uade") and dur > LOOP_CAP:
            # a looping tune whose only length is a long recording (Winamp left running):
            # emulate a few minutes and fade out instead
            dur, known = LOOP_PLAY, False
        fmt = (f["ext"] or f["format"] or "").lower()
        fkey = systems.format_key(f["ext"], f["format"])
        genre = systems.system_of(fkey, f["decoder"])
        rows.append(dict(
            id=stable_id(f["source"], f["relpath"], f["start_subsong"]), file_id=f["id"],
            subsong=f["start_subsong"], source=f["source"], title=title[:200], artist=artist,
            composer=composer, composer_from=composer_from, album=album,
            bucket=None if album else f"{src.label} – {album_letter(f['relpath'])}",
            artist_id="ar-" + stable_id(norm_key(artist) or artist),
            genre=genre, created=f["mtime"] // 1_000_000_000, module_title=(f["title"] or "").strip(),
            track_no=None, duration=round(dur if dur else DEFAULT_DURATION, 3), duration_known=int(known),
            format=fmt, fmt_key=fkey, playback=playback, render_file_id=render_id,
            md5=f["md5"], kind=src.kind, relpath=f["relpath"],
        ))

    # duplicates: keygen copies first, then the shortest path
    by_md5 = {}
    for r in sorted(rows, key=lambda r: (r["kind"] != "keygen", r["playback"] == "none", len(r["relpath"]), r["relpath"])):
        if r["md5"]:
            keep = by_md5.setdefault(r["md5"], r)
            r["dup_of"] = keep["id"] if keep is not r else None
        else:
            r["dup_of"] = None

    for r in rows:
        r["visible"] = int(r["dup_of"] is None and r["playback"] != "none")

    # one spelling per artist ("purple motion" / "Purple Motion"): the most common, preferring
    # mixed case; collection albums are named after it
    spellings: dict[str, dict[str, int]] = {}
    for r in rows:
        c = spellings.setdefault(r["artist_id"], {})
        c[r["artist"]] = c.get(r["artist"], 0) + 1
    canon = {aid: max(c, key=lambda n: (c[n], n != n.lower(), n != n.upper(), n)) for aid, c in spellings.items()}
    for r in rows:
        r["artist"] = canon[r["artist_id"]]
        if r["kind"] == "collection" and r["album"]:
            r["album"] = f"{r['artist']} – Modules"

    # an album per artist only when there is something to group: artists (and cracking groups)
    # with fewer than MIN_ALBUM tunes go into the shared buckets below
    per_artist: dict[tuple[str, str], int] = {}
    for r in rows:
        if r["visible"] and r["album"]:
            k = (r["source"], r["album"])
            per_artist[k] = per_artist.get(k, 0) + 1
    for r in rows:
        if r["album"] and per_artist.get((r["source"], r["album"]), 0) < MIN_ALBUM and r["artist"] != "Freedoom":
            r["album"] = None
            label = kinds[r["source"]].label
            r["bucket"] = (f"{label} – small groups" if r["kind"] == "keygen"
                           else f"{label} – {album_letter(r['relpath'])}")

    # unknown-artist buckets ("modCollection – S"): split the visible tracks into albums of
    # about ALBUM_CHUNK, named by number and title range: "modCollection – S 03 (san–scr)"
    buckets = {}
    for r in rows:
        if r["bucket"]:
            buckets.setdefault(r["bucket"], []).append(r)
    for bucket, items in buckets.items():
        shown = sorted((r for r in items if r["visible"]), key=lambda r: (r["title"].lower(), r["relpath"]))
        n = max(1, -(-len(shown) // ALBUM_CHUNK))
        size = -(-len(shown) // n) if shown else 1
        for k in range(n):
            part = shown[k * size:(k + 1) * size]
            if not part:
                continue
            a3, b3 = (norm_key(part[0]["title"])[:3] or "#"), (norm_key(part[-1]["title"])[:3] or "#")
            name = bucket if n == 1 else f"{bucket} {k + 1:02d} ({a3}–{b3})"
            for r in part:
                r["album"] = name
        for r in items:
            r["album"] = r["album"] or bucket
    for r in rows:
        r["album_id"] = "al-" + stable_id(r["source"], norm_key(r["album"]) or r["album"])
        r["search"] = " ".join(x for x in (r["title"], r["artist"], r["album"], r["composer"] or "",
                                          r["module_title"], r["relpath"].rsplit("/", 1)[-1]) if x).lower()

    # global title order, so "all songs" paging (search3 with an empty query) is an index walk
    for n, r in enumerate(sorted(rows, key=lambda r: (r["title"].lower(), r["id"]))):
        r["sort_rank"] = n

    # track numbers: order inside each album by title (visible tracks only)
    albums = {}
    for r in rows:
        if r["visible"]:
            albums.setdefault(r["album_id"], []).append(r)
    for items in albums.values():
        items.sort(key=lambda r: (r["title"].lower(), r["relpath"]))
        for n, r in enumerate(items, 1):
            r["track_no"] = n

    cols = ["id", "file_id", "subsong", "source", "title", "artist", "composer", "composer_from", "album",
            "album_id", "artist_id", "track_no", "duration", "duration_known", "format", "fmt_key", "playback",
            "render_file_id", "dup_of", "visible", "genre", "created", "search", "sort_rank"]
    con.executemany(f"INSERT INTO tracks ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                    [[r[c] for c in cols] for r in rows])
    con.execute("DELETE FROM albums")
    con.execute("""
        INSERT INTO albums (id, name, artist, artist_id, source, song_count, duration, genre, created, cover)
        SELECT album_id, album, artist, artist_id, source, COUNT(*), CAST(SUM(duration) AS INTEGER),
               (SELECT genre FROM tracks t2 WHERE t2.album_id = t.album_id AND t2.visible
                GROUP BY genre ORDER BY COUNT(*) DESC LIMIT 1),
               MAX(created),
               (SELECT t3.id FROM tracks t3 JOIN files f ON f.id = t3.file_id
                WHERE t3.album_id = t.album_id AND t3.visible AND f.extra LIKE '%"picture": true%'
                ORDER BY t3.track_no LIMIT 1)
        FROM tracks t WHERE visible GROUP BY album_id""")
    con.execute("DELETE FROM artists")
    con.execute("""
        INSERT INTO artists (id, name, album_count, song_count)
        SELECT artist_id, artist, COUNT(DISTINCT album_id), COUNT(*) FROM tracks WHERE visible GROUP BY artist_id""")
    con.execute("INSERT OR REPLACE INTO meta VALUES ('last_classify', ?)", (str(int(time.time())),))
    con.execute("INSERT OR REPLACE INTO meta VALUES ('classify_version', ?)", (VERSION,))
    con.commit()
    return dict(tracks=len(rows), visible=sum(r["visible"] for r in rows),
                dups=sum(r["dup_of"] is not None for r in rows), albums=len(albums),
                seconds=round(time.time() - t0, 1))
