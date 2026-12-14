"""ctypes binding to libxmp: the module formats libopenmpt doesn't read, mostly from the Amiga:
old MED (MED 2-3), packed modules (NoisePacker, The Player 4.x, ProRunner and many more), and
others. The scanner tries it only after libopenmpt has refused a file.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
from dataclasses import dataclass, field

AMP = 1          # XMP_PLAYER_AMP: 0..3, +6 dB a step
VOLUME = 75      # XMP_PLAYER_VOLUME: 0..200; with AMP 1, about as loud as libopenmpt without clipping
XMP_PLAYER_AMP, XMP_PLAYER_INTERP, XMP_PLAYER_VOLUME = 0, 2, 7
XMP_INTERP_SPLINE = 2
XMP_END = 1      # xmp_play_buffer returns -XMP_END at the end of the module

_lib = None


class _Sample(ctypes.Structure):
    _fields_ = [("name", ctypes.c_char * 32), ("len", ctypes.c_int), ("lps", ctypes.c_int),
                ("lpe", ctypes.c_int), ("flg", ctypes.c_int), ("data", ctypes.c_void_p)]


class _Module(ctypes.Structure):     # the leading fields of struct xmp_module
    _fields_ = ([("name", ctypes.c_char * 64), ("type", ctypes.c_char * 64)]
                + [(n, ctypes.c_int) for n in ("pat", "trk", "chn", "ins", "smp", "spd", "bpm", "len", "rst", "gvl")]
                + [("xxp", ctypes.c_void_p), ("xxt", ctypes.c_void_p), ("xxi", ctypes.c_void_p),
                   ("xxs", ctypes.POINTER(_Sample))])


class _Sequence(ctypes.Structure):
    _fields_ = [("entry_point", ctypes.c_int), ("duration", ctypes.c_int)]


class _ModuleInfo(ctypes.Structure):
    _fields_ = [("md5", ctypes.c_ubyte * 16), ("vol_base", ctypes.c_int), ("mod", ctypes.POINTER(_Module)),
                ("comment", ctypes.c_char_p), ("num_sequences", ctypes.c_int),
                ("seq_data", ctypes.POINTER(_Sequence))]


def _load():
    global _lib
    if _lib is None:
        lib = ctypes.CDLL(ctypes.util.find_library("xmp") or "libxmp.so.4")
        vp = ctypes.c_void_p
        lib.xmp_create_context.restype = vp
        lib.xmp_free_context.argtypes = [vp]
        lib.xmp_load_module_from_memory.argtypes = [vp, ctypes.c_char_p, ctypes.c_long]
        lib.xmp_load_module.argtypes = [vp, ctypes.c_char_p]
        lib.xmp_release_module.argtypes = [vp]
        lib.xmp_get_module_info.argtypes = [vp, ctypes.POINTER(_ModuleInfo)]
        lib.xmp_start_player.argtypes = [vp, ctypes.c_int, ctypes.c_int]
        lib.xmp_end_player.argtypes = [vp]
        lib.xmp_set_player.argtypes = [vp, ctypes.c_int, ctypes.c_int]
        lib.xmp_play_buffer.argtypes = [vp, vp, ctypes.c_int, ctypes.c_int]
        _lib = lib
    return _lib


def available() -> bool:
    try:
        _load()
        return True
    except OSError:
        return False


class XmpError(Exception):
    pass


@dataclass
class XmpInfo:
    type: str
    title: str
    channels: int
    duration: float                # seconds, libxmp's estimate for the main sequence
    comment: str | None
    sample_names: list[str] = field(default_factory=list)


def _text(b: bytes) -> str:
    return b.split(b"\0", 1)[0].decode("latin-1").strip()


class Module:
    """A loaded module (use as a context manager). Load from a path when the module may have a
    companion file next to it (StarTrekker's .nt): libxmp only finds those from a path."""

    def __init__(self, data: bytes | None = None, path: str | None = None):
        self.lib = _load()
        self.ctx = ctypes.c_void_p(self.lib.xmp_create_context())
        if path is not None:
            rc = self.lib.xmp_load_module(self.ctx, os.fsencode(path))
        else:
            rc = self.lib.xmp_load_module_from_memory(self.ctx, data, len(data))
        if rc:
            self.lib.xmp_free_context(self.ctx)
            raise XmpError("libxmp: not a module it can load" if rc == -3 else f"libxmp: load failed ({rc})")

    def info(self) -> XmpInfo:
        mi = _ModuleInfo()
        self.lib.xmp_get_module_info(self.ctx, ctypes.byref(mi))
        m = mi.mod.contents
        names = [_text(m.xxs[i].name) for i in range(m.smp)]
        dur = mi.seq_data[0].duration / 1000 if mi.num_sequences else 0.0
        comment = mi.comment.decode("latin-1").strip() if mi.comment else None
        return XmpInfo(type=_text(m.type), title=_text(m.name), channels=m.chn, duration=dur,
                       comment=comment or None, sample_names=names)

    def pcm(self, rate: int, chunk_frames: int = 4096):
        """Yield s16le stereo chunks until the module ends (played once)."""
        lib = self.lib
        if lib.xmp_start_player(self.ctx, rate, 0):
            raise XmpError("libxmp: cannot start the player")
        lib.xmp_set_player(self.ctx, XMP_PLAYER_AMP, AMP)
        lib.xmp_set_player(self.ctx, XMP_PLAYER_VOLUME, VOLUME)
        lib.xmp_set_player(self.ctx, XMP_PLAYER_INTERP, XMP_INTERP_SPLINE)
        buf = ctypes.create_string_buffer(chunk_frames * 4)
        try:
            while lib.xmp_play_buffer(self.ctx, buf, len(buf), 1) == 0:
                yield buf.raw
        finally:
            lib.xmp_end_player(self.ctx)

    def close(self):
        if self.ctx:
            self.lib.xmp_release_module(self.ctx)
            self.lib.xmp_free_context(self.ctx)
            self.ctx = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def probe(data: bytes) -> XmpInfo:
    with Module(data) as m:
        return m.info()


def probe_path(path: str) -> XmpInfo:
    with Module(path=path) as m:
        return m.info()
