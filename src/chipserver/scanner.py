"""Walks the source folders and records each file's metadata in `files`.

Sources are only ever read. Files whose size and mtime are unchanged since the last scan are
skipped; vanished files are dropped. Reading is the slow part on NFS, so files are read, hashed
and probed on a thread pool (hashlib and the ctypes calls release the GIL).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import companions, db, helpers, tools, unwrap
from .config import Config, Source
from .decoders import gme, openmpt, simple, xmp

AUDIO_EXTS = {"mp3", "ogg", "opus", "wav", "flac", "m4a", "aac", "wma"}
MIDI_EXTS = {"mid", "midi", "rmi", "kar"}
SKIP_EXTS = {"jpg", "jpeg", "png", "gif", "bmp", "ico", "txt", "nfo", "diz", "html", "htm", "sh",
             "info", "url", "ini", "db", "md5", "sfv", "m3u", "m3u8", "pls", "cue", "log", "readme",
             "pdf", "doc", "exe", "com", "bat", "zip", "rar", "7z", "lha", "lzh"}
SKIP_NAMES = {".ds_store", "thumbs.db", "desktop.ini", "readme", "extract.sh"}
MAX_FILE = 64 * 1024 * 1024


def _ext(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def walk(src: Source):
    """Yield (relpath, size, mtime_ns) for every candidate file under a source."""
    root = str(src.path)
    stack = [root]
    while stack:
        d = stack.pop()
        try:
            it = os.scandir(d)
        except OSError as e:
            print(f"  ! cannot list {d}: {e}", file=sys.stderr)
            continue
        with it:
            for e in it:
                if e.name.startswith("."):
                    continue
                if e.is_dir(follow_symlinks=False):
                    stack.append(e.path)
                    continue
                if not e.is_file(follow_symlinks=False):
                    continue
                ext = _ext(e.name)
                if ext in SKIP_EXTS or e.name.lower() in SKIP_NAMES:
                    continue
                if src.kind == "renders" and ext not in AUDIO_EXTS:
                    continue
                st = e.stat(follow_symlinks=False)
                yield os.path.relpath(e.path, root).replace(os.sep, "/"), st.st_size, st.st_mtime_ns


def _ffprobe(path: str) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
        capture_output=True, timeout=60, check=False,
    )
    if out.returncode:
        raise RuntimeError(out.stderr.decode("utf-8", "replace").strip()[:300] or "ffprobe failed")
    return json.loads(out.stdout)


def _probe_audio(path: str, row: dict) -> None:
    j = _ffprobe(path)
    fmt = j.get("format", {})
    tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
    for s in j.get("streams", []):
        if s.get("codec_type") == "audio":
            row["channels"] = s.get("channels")
            row["format_long"] = s.get("codec_long_name") or s.get("codec_name")
            tags.update({k.lower(): v for k, v in (s.get("tags") or {}).items()})
            break
    row.update(decoder="audio", format=row["ext"], duration=float(fmt.get("duration") or 0) or None,
               title=tags.get("title"), artist=tags.get("artist"), released=tags.get("date"),
               message=tags.get("comment"))
    if any((s.get("disposition") or {}).get("attached_pic") for s in j.get("streams", [])):
        row["extra"] = json.dumps({"picture": True})       # cover art embedded in the file


def _probe_openmpt(data: bytes, row: dict) -> None:
    i = openmpt.probe(data)
    names = [n for n in i.sample_names + i.instrument_names if n.strip()]
    row.update(decoder="openmpt", format=i.type or row["ext"], format_long=i.type_long, tracker=i.tracker,
               title=i.title, artist=i.artist, released=i.date, message=i.message,
               names_text="\n".join(names), channels=i.channels, subsongs=i.subsongs, duration=i.duration,
               extra=json.dumps({"subsong_durations": [round(d, 2) for d in i.subsong_durations]})
               if i.subsongs > 1 else None)


def _probe_xmp(data: bytes | None, row: dict, path: str | None = None) -> None:
    i = xmp.probe(data) if path is None else xmp.probe_path(path)
    row.update(decoder="xmp", format=row["ext"], format_long=i.type, title=i.title or None, message=i.comment,
               names_text="\n".join(n for n in i.sample_names if n.strip()) or None,
               channels=i.channels, subsongs=1, duration=i.duration or None)


def _probe_gme(data: bytes, row: dict) -> None:
    tracks = gme.probe(data)
    if not tracks:
        raise gme.GmeError("no tracks")
    start = min(gme.default_track(data), len(tracks) - 1)
    t = tracks[start]
    if not t.length_known:   # no stated length: find where the tune really ends (None = it loops)
        measured = gme.measure(data, start)
        if measured:
            t.duration, t.length_known = measured, True
    row.update(decoder="gme", format=row["ext"], format_long=t.system, title=t.game, artist=t.author,
               released=t.copyright, message=t.comment, subsongs=len(tracks), start_subsong=start,
               duration=t.duration if t.length_known else None,
               extra=json.dumps({"tracks": [{"song": x.song, "duration": x.duration if x.length_known else None}
                                            for x in tracks]}))


def _probe_header(kind: str, fn, data: bytes, row: dict, fmt_long: str) -> None:
    h = fn(data)
    row.update(decoder=kind, format=row["ext"], format_long=fmt_long, title=h.title, artist=h.artist,
               released=h.released, subsongs=h.subsongs, start_subsong=h.start_subsong,
               duration=h.duration or None, extra=json.dumps(h.extra) if h.extra else None)


def _probe_hvl(path: str, row: dict) -> None:
    """AHX / HVL through native/hvlpcm --info: title, subsongs, and where each subsong ends."""
    tool = tools.find("hvlpcm", HVLPCM)
    if not tool:
        raise RuntimeError("hvlpcm not built")
    out = subprocess.run([tool, "--info", path], capture_output=True, text=True, timeout=120)
    if out.returncode:
        raise RuntimeError(out.stderr.strip() or "hvlpcm failed")
    info = json.loads(out.stdout)
    lengths = info["lengths"]
    row.update(decoder="hvl", format=row["ext"],
               format_long="HivelyTracker" if row["ext"] == "hvl" else "AHX (Amiga)",
               title=info["title"] or None, subsongs=info["subsongs"], start_subsong=0,
               duration=lengths[0] if lengths else None,
               extra=json.dumps({"tracks": [{"song": i, "duration": d} for i, d in enumerate(lengths)]}))


def _probe_sc68(path: str, data: bytes, row: dict) -> None:
    """SC68 through native/sc68pcm: the header first (title, length; keeps track ids stable),
    then libsc68's view, and a few seconds of audio to catch tunes it renders as silence."""
    _probe_header("sc68", simple.sc68, data, row, "SC68 (Atari ST)")
    tool = tools.find("sc68pcm", SC68PCM)
    if not tool:
        return                                         # header only: plays from a recording
    out = subprocess.run([tool, "--info", path], capture_output=True, text=True, timeout=60)
    if out.returncode:
        return
    info = json.loads(out.stdout)
    track = min(max(row["start_subsong"], 0), max(info["tracks"] - 1, 0))
    ti = (info["track_info"][track] or {}) if info["track_info"] else {}
    pcm = subprocess.run([tool, path, str(track + 1), "15", "8000"], capture_output=True, timeout=60).stdout
    samples = memoryview(pcm[: len(pcm) // 2 * 2]).cast("h")
    silent = max((abs(x) for x in samples), default=0) < 33        # below -60 dBFS for 15 s
    row.update(decoder="sc68", format_long=f"SC68 ({info['hardware'] or 'Atari ST'})",
               title=row["title"] or ti.get("title") or info["album"],
               duration=row["duration"] or ti.get("seconds"),
               subsongs=max(row["subsongs"] or 1, info["tracks"]),
               extra=json.dumps({"tracks": [{"song": i, "duration": (t or {}).get("seconds")}
                                            for i, t in enumerate(info["track_info"])],
                                 "hardware": info["hardware"], "silent": silent}))


def _probe_helper(h: helpers.Helper, path: str, row: dict) -> None:
    """One of the native/*pcm players: what it says about the file, and each subsong's length."""
    tool = tools.find(h.tool)
    if not tool:
        raise RuntimeError(f"{h.tool} not built")
    out = subprocess.run([tool, "--info", path], capture_output=True, text=True, timeout=600,
                         errors="replace")
    if out.returncode:
        raise RuntimeError(out.stderr.strip() or f"{h.tool} failed")
    info = json.loads(out.stdout)
    lengths = info.get("lengths") or [None]
    start = min(max(int(info.get("default") or 0), 0), len(lengths) - 1)
    fmt = (info.get("format") or info.get("player") or "").strip()
    if fmt.lower() == row["ext"]:
        fmt = h.label
    row.update(decoder=h.decoder, format=row["ext"], format_long=fmt or h.label,
               tracker=(info.get("player") or None), title=(info.get("title") or "").strip() or None,
               artist=(info.get("author") or "").strip() or None, subsongs=len(lengths), start_subsong=start,
               duration=lengths[start],
               extra=json.dumps({"tracks": [{"song": i, "duration": d} for i, d in enumerate(lengths)],
                                 **({"era": info["era"]} if info.get("era") else {})}))


HVLPCM: str | None = None     # set from [render] hvlpcm by the caller, else found on PATH / native/
SC68PCM: str | None = None    # likewise, [render] sc68pcm
UNWRAP_DIR = None             # the data folder, for unwrapped copies (data/unwrapped/)

HEADER_PROBES = {
    "sid": ("sid", simple.sid, "Commodore 64 SID"),
    "psid": ("sid", simple.sid, "Commodore 64 SID"),
    "ym": ("ym", simple.ym, "YM (AY-3-8910 register dump)"),
    "sc68": ("sc68", simple.sc68, "SC68 (Atari ST)"),
    "ahx": ("ahx", simple.ahx, "AHX (Amiga)"),
    "hvl": ("ahx", simple.ahx, "HivelyTracker"),
}


def probe_file(src: Source, relpath: str, size: int, mtime: int) -> dict:
    path = os.path.join(str(src.path), relpath)
    ext = _ext(relpath)
    row = dict(source=src.name, relpath=relpath, size=size, mtime=mtime, md5=None, ext=ext,
               decoder="none", error=None, format=ext, format_long=None, tracker=None, title=None,
               artist=None, released=None, message=None, names_text=None, channels=None, subsongs=1,
               start_subsong=0, duration=None, extra=None, scanned_at=int(time.time()))
    try:
        if src.kind == "renders" or ext in AUDIO_EXTS:
            if src.kind != "renders":
                with open(path, "rb") as f:
                    row["md5"] = hashlib.md5(f.read(MAX_FILE)).hexdigest()
            _probe_audio(path, row)
            return row
        with open(path, "rb") as f:
            data = f.read(MAX_FILE)
        row["md5"] = hashlib.md5(data).hexdigest()
        if companions.is_companion(data):          # StarTrekker .nt: belongs to a module, no track
            partner = next((m for m in companions.modules_for(relpath)
                            if os.path.isfile(os.path.join(str(src.path), m))), None)
            row.update(decoder="companion", format="nt", format_long="StarTrekker AM instruments (companion file)",
                       extra=json.dumps({"companion_of": partner, "instruments": companions.has_instruments(data)}))
            return row
        comp = companions.find_companion(path) if xmp.available() and UNWRAP_DIR else None
        if comp:                                   # a module with a companion: libxmp, from a pair in the cache
            try:
                _probe_xmp(None, row, path=companions.paired(UNWRAP_DIR, row["md5"], path, comp))
                with open(comp, "rb") as f:
                    has_am = companions.has_instruments(f.read())
                extra = json.loads(row["extra"]) if row["extra"] else {}
                extra["companion"] = {"relpath": os.path.relpath(comp, str(src.path)), "instruments": has_am}
                row["extra"] = json.dumps(extra)
                return row
            except Exception:  # noqa: BLE001 - fall back to the module alone
                pass
        errors = _probe_data(path, ext, data, row)
        if not errors:
            return row
        if _looks_like_audio(data):                   # an MP3 (or WAV, OGG, FLAC) with a module's name
            _probe_audio(path, row)
            row["format"] = _looks_like_audio(data)
            row["extra"] = json.dumps({**json.loads(row["extra"] or "{}"), "misnamed": True})
            return row
        u = unwrap.unwrap(data)
        if u and UNWRAP_DIR:
            copy = unwrap.store(UNWRAP_DIR, row["md5"], relpath, u)
            inner_ext = _ext(u.name or "") or ext
            if _looks_like_audio(u.data) or inner_ext in AUDIO_EXTS:
                _probe_audio(copy, row)
                inner_errors = []
            else:
                inner_errors = _probe_data(copy, inner_ext, u.data, row)
            if not inner_errors:
                extra = json.loads(row["extra"]) if row["extra"] else {}
                extra["wrapped"] = {"layers": u.layers, "name": u.name}
                row["extra"] = json.dumps(extra)
                return row
            errors.append(f"inside {' + '.join(u.layers)}: " + "; ".join(inner_errors))
            shutil.rmtree(os.path.dirname(copy), ignore_errors=True)   # nothing playable inside
        row["error"] = "; ".join(dict.fromkeys(errors))[:500]
    except Exception as e:  # noqa: BLE001
        row["error"] = f"{type(e).__name__}: {e}"[:500]
    return row


def _looks_like_audio(data: bytes) -> str | None:
    """The audio format a file's first bytes announce (mp3 with an ID3 tag, ogg, flac, wav), if any."""
    if data[:3] == b"ID3":
        return "mp3"
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "wav"
    return {b"OggS": "ogg", b"fLaC": "flac"}.get(data[:4])


def _probe_data(path: str, ext: str, data: bytes, row: dict) -> list[str]:
    """Try the decoders that fit ext (libopenmpt last, for anything); [] once one worked, else
    their errors."""
    errors = []
    attempts = []
    for h in helpers.HELPERS:
        if ext in h.first:
            attempts.append(lambda h=h: _probe_helper(h, path, row))
    if ext in gme.EXTENSIONS:
        attempts.append(lambda: _probe_gme(data, row))
    if ext in MIDI_EXTS:
        attempts.append(lambda: _probe_header("midi", simple.midi, data, row, "Standard MIDI"))
    if ext in ("ahx", "hvl"):
        attempts.append(lambda: _probe_hvl(path, row))
    if ext == "sc68":
        attempts.append(lambda: _probe_sc68(path, data, row))
    if ext in HEADER_PROBES and ext not in ("ahx", "hvl", "sc68"):
        attempts.append(lambda: _probe_header(*HEADER_PROBES[ext][:2], data, row, HEADER_PROBES[ext][2]))
    attempts.append(lambda: _probe_openmpt(data, row))  # libopenmpt sniffs content, so try it for anything
    if ext not in AUDIO_EXTS and xmp.available():
        attempts.append(lambda: _probe_xmp(data, row))  # then libxmp: old MED, packed Amiga modules, …
    if ext in ("ahx", "hvl"):
        attempts.append(lambda: _probe_header(*HEADER_PROBES[ext][:2], data, row, HEADER_PROBES[ext][2]))
    if ext in helpers.SECOND:
        h = helpers.BY_DECODER[helpers.SECOND[ext]]
        attempts.append(lambda h=h: _probe_helper(h, path, row))
    if ext not in AUDIO_EXTS:     # nothing else knew it: AdPlug, then the Amiga's own replayers
        for h in helpers.HELPERS:
            if h.fallback and ext not in h.first and tools.find(h.tool):
                attempts.append(lambda h=h: _probe_helper(h, path, row))
    for attempt in attempts:
        try:
            attempt()
            return []
        except Exception as e:  # noqa: BLE001 - every decoder has its own error type
            errors.append(str(e) or type(e).__name__)
    return errors


COLUMNS = ["source", "relpath", "size", "mtime", "md5", "ext", "decoder", "error", "format", "format_long",
           "tracker", "title", "artist", "released", "message", "names_text", "channels", "subsongs",
           "start_subsong", "duration", "extra", "scanned_at"]
UPSERT = (f"INSERT INTO files ({','.join(COLUMNS)}) VALUES ({','.join('?' * len(COLUMNS))}) "
          f"ON CONFLICT(source, relpath) DO UPDATE SET "
          + ",".join(f"{c}=excluded.{c}" for c in COLUMNS[2:]))


def scan(cfg: Config, only: list[str] | None = None, full: bool = False, limit: int | None = None,
         exts: set[str] | None = None, failed: bool = False, progress=None, stop=None) -> dict:
    """Reads new and changed files. progress(dict), when given, is called as the scan goes:
    {source, phase: listing|reading, files, total, done, unreadable}. stop: a threading.Event;
    when set, the scan ends after the files being read (what's read is kept, the rest is read by
    the next scan) and the result has stopped=True."""
    report = progress or (lambda d: None)
    global HVLPCM, SC68PCM, UNWRAP_DIR
    HVLPCM, SC68PCM, UNWRAP_DIR = cfg.hvlpcm, cfg.sc68pcm, cfg.data_dir
    unwrap.DEPACK = cfg.depack
    con = db.connect(cfg.db_path)
    stats = {}
    for src in cfg.sources:
        if only and src.name not in only:
            continue
        if stop is not None and stop.is_set():
            break
        if not src.path.is_dir():
            print(f"[{src.name}] missing: {src.path}", file=sys.stderr)
            continue
        t0 = time.time()
        report(dict(source=src.name, phase="listing", files=0, total=0, done=0, unreadable=0))
        known = {r["relpath"]: (r["size"], r["mtime"]) if not (failed and r["error"]) else None
                 for r in con.execute("SELECT relpath, size, mtime, error FROM files WHERE source=?", (src.name,))}
        seen, todo, listing = set(), [], {}
        for rel, size, mtime in walk(src):
            seen.add(rel)
            listing[rel] = (size, mtime)
            if full or known.get(rel) != (size, mtime) or (exts and _ext(rel) in exts):
                todo.append((rel, size, mtime))
        # a new or changed companion file: read its module again too, so it picks the companion up
        queued = {t[0] for t in todo}
        for rel in list(queued):
            if "nt" in rel.lower().rsplit("/", 1)[-1]:
                for m in companions.modules_for(rel):
                    if m in listing and m not in queued:
                        todo.append((m, *listing[m])); queued.add(m)
        if limit:
            todo = todo[:limit]
        gone = [r for r in known if r not in seen] if not limit else []
        print(f"[{src.name}] {len(seen)} files, {len(todo)} to read, {len(gone)} gone "
              f"(listed in {time.time() - t0:.0f}s)", flush=True)
        for i in range(0, len(gone), 500):
            con.executemany("DELETE FROM files WHERE source=? AND relpath=?", [(src.name, r) for r in gone[i:i + 500]])
        done = failed = 0
        report(dict(source=src.name, phase="reading", files=len(seen), total=len(todo), done=0, unreadable=0))
        t1 = last = shown = time.time()
        ex = ThreadPoolExecutor(cfg.scan_threads)
        stopped = False
        try:
            for row in ex.map(lambda a: probe_file(src, *a), todo):
                con.execute(UPSERT, [row[c] for c in COLUMNS])
                done += 1
                failed += row["decoder"] == "none"
                if time.time() - shown > 0.5:
                    shown = time.time()
                    report(dict(source=src.name, phase="reading", files=len(seen), total=len(todo),
                                done=done, unreadable=failed))
                if time.time() - last > 1 or done == len(todo):   # short write locks: others write too
                    con.commit()
                    last = time.time()
                    rate = done / max(last - t1, 1e-6)
                    eta = (len(todo) - done) / rate if rate else 0
                    print(f"[{src.name}] {done}/{len(todo)}  {rate:.0f}/s  eta {eta / 60:.0f} min  "
                          f"unreadable {failed}", flush=True)
                if stop is not None and stop.is_set():
                    stopped = True
                    break
        finally:
            ex.shutdown(wait=True, cancel_futures=True)
        con.commit()
        stats[src.name] = dict(files=len(seen), read=done, unreadable=failed, removed=len(gone),
                               seconds=round(time.time() - t0), stopped=stopped)
        if stopped:
            print(f"[{src.name}] stopped after {done} of {len(todo)}", flush=True)
            break
    con.execute("INSERT OR REPLACE INTO meta VALUES ('last_scan', ?)", (str(int(time.time())),))
    con.commit()
    con.close()
    return stats
