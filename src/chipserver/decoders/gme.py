"""ctypes binding to Game_Music_Emu (libgme): NSF, SPC, VGM/VGZ, GBS, HES, KSS, AY, SAP, GYM."""

from __future__ import annotations

import ctypes
import re
import ctypes.util
from dataclasses import dataclass

EXTENSIONS = {"nsf", "nsfe", "spc", "vgm", "vgz", "gbs", "hes", "kss", "ay", "sap", "gym"}
GME_INFO_ONLY = -1

_lib = None


class _Info(ctypes.Structure):
    _fields_ = (
        [(n, ctypes.c_int) for n in ("length", "intro_length", "loop_length", "play_length")]
        + [(f"i{n}", ctypes.c_int) for n in range(4, 16)]
        + [(n, ctypes.c_char_p) for n in ("system", "game", "song", "author", "copyright", "comment", "dumper")]
        + [(f"s{n}", ctypes.c_char_p) for n in range(7, 16)]
    )


def _load():
    global _lib
    if _lib is None:
        lib = ctypes.CDLL(ctypes.util.find_library("gme") or "libgme.so.0")
        vp = ctypes.c_void_p
        lib.gme_open_data.argtypes = [ctypes.c_char_p, ctypes.c_long, ctypes.POINTER(vp), ctypes.c_int]
        lib.gme_open_data.restype = ctypes.c_char_p
        lib.gme_track_count.argtypes = [vp]
        lib.gme_track_count.restype = ctypes.c_int
        lib.gme_track_info.argtypes = [vp, ctypes.POINTER(ctypes.POINTER(_Info)), ctypes.c_int]
        lib.gme_track_info.restype = ctypes.c_char_p
        lib.gme_free_info.argtypes = [ctypes.POINTER(_Info)]
        lib.gme_free_info.restype = None
        lib.gme_delete.argtypes = [vp]
        lib.gme_delete.restype = None
        _lib = lib
    return _lib


@dataclass
class GmeTrack:
    index: int
    system: str
    game: str
    song: str
    author: str
    copyright: str
    comment: str
    duration: float     # seconds; libgme's play_length (defaults to 150 s when the file has none)
    length_known: bool  # the file itself gave a length


class GmeError(Exception):
    pass


def _s(b: bytes | None) -> str:
    return (b or b"").decode("utf-8", "replace").strip() if isinstance(b, bytes) else (b or "")


def default_track(data: bytes) -> int:
    """The track a player starts with (0-based). libgme numbers from the first, not the default."""
    if data[:5] == b"NESM\x1a" and len(data) > 7:          # NSF header: starting song, 1-based
        return max(0, data[7] - 1)
    if data[:4] == b"SAP\r":                              # SAP text header: DEFSONG n (0-based)
        head = data[:data.find(b"\xff\xff")] if b"\xff\xff" in data else data[:2048]
        m = re.search(rb"^DEFSONG\s+(\d+)", head, re.M)
        return int(m.group(1)) if m else 0
    return 0


def measure(data: bytes, track: int, max_seconds: float = 600, rate: int = 22050) -> float | None:
    """Emulate a track until libgme reports its end (it ends tracks after a few seconds of
    silence); returns the length in seconds, or None if it is still playing at max_seconds
    (a looping tune). Runs well above realtime, at a low sample rate."""
    lib = _load()
    lib.gme_start_track.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.gme_start_track.restype = ctypes.c_char_p
    lib.gme_play.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_short)]
    lib.gme_play.restype = ctypes.c_char_p
    lib.gme_track_ended.argtypes = [ctypes.c_void_p]
    lib.gme_track_ended.restype = ctypes.c_int
    lib.gme_tell.argtypes = [ctypes.c_void_p]
    lib.gme_tell.restype = ctypes.c_int
    emu = ctypes.c_void_p()
    if lib.gme_open_data(data, len(data), ctypes.byref(emu), rate):
        return None
    try:
        if lib.gme_start_track(emu, track):
            return None
        buf = (ctypes.c_short * (rate * 2))()          # one second, stereo
        for _ in range(int(max_seconds)):
            if lib.gme_play(emu, rate * 2, buf):
                return None
            if lib.gme_track_ended(emu):
                return lib.gme_tell(emu) / 1000.0
        return None
    finally:
        lib.gme_delete(emu)


def probe(data: bytes) -> list[GmeTrack]:
    lib = _load()
    emu = ctypes.c_void_p()
    err = lib.gme_open_data(data, len(data), ctypes.byref(emu), GME_INFO_ONLY)
    if err:
        raise GmeError(err.decode("utf-8", "replace"))
    try:
        tracks = []
        for t in range(lib.gme_track_count(emu)):
            ip = ctypes.POINTER(_Info)()
            if lib.gme_track_info(emu, ctypes.byref(ip), t):
                continue
            i = ip.contents
            known = i.length > 0 or i.loop_length > 0
            tracks.append(GmeTrack(
                index=t, system=_s(i.system), game=_s(i.game), song=_s(i.song), author=_s(i.author),
                copyright=_s(i.copyright), comment=_s(i.comment),
                duration=max(i.play_length, 0) / 1000.0, length_known=known,
            ))
            lib.gme_free_info(ip)
        return tracks
    finally:
        lib.gme_delete(emu)
