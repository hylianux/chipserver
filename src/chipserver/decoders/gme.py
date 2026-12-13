"""ctypes binding to Game_Music_Emu (libgme): NSF, SPC, VGM/VGZ, GBS, HES, KSS, AY, SAP, GYM."""

from __future__ import annotations

import ctypes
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
