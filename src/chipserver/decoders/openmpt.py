"""Minimal ctypes binding to libopenmpt's C API: enough to read a module's metadata.

Rendering goes through ffmpeg's libopenmpt demuxer (milestone 3); this module only probes.
"""

from __future__ import annotations

import ctypes
import ctypes.util
from dataclasses import dataclass, field

_lib = None


def _load():
    global _lib
    if _lib is not None:
        return _lib
    name = ctypes.util.find_library("openmpt") or "libopenmpt.so.0"
    lib = ctypes.CDLL(name)
    vp, c_int, i32, dbl = ctypes.c_void_p, ctypes.c_int, ctypes.c_int32, ctypes.c_double

    lib.openmpt_module_create_from_memory2.restype = vp
    lib.openmpt_module_create_from_memory2.argtypes = [
        ctypes.c_char_p, ctypes.c_size_t, vp, vp, vp, vp,
        ctypes.POINTER(c_int), ctypes.POINTER(vp), vp,
    ]
    lib.openmpt_module_destroy.argtypes = [vp]
    lib.openmpt_module_destroy.restype = None
    lib.openmpt_free_string.argtypes = [vp]
    lib.openmpt_free_string.restype = None
    lib.openmpt_module_get_metadata.argtypes = [vp, ctypes.c_char_p]
    lib.openmpt_module_get_metadata.restype = vp
    lib.openmpt_module_get_duration_seconds.argtypes = [vp]
    lib.openmpt_module_get_duration_seconds.restype = dbl
    for fn in ("channels", "subsongs", "samples", "instruments", "patterns", "orders"):
        f = getattr(lib, f"openmpt_module_get_num_{fn}")
        f.argtypes = [vp]
        f.restype = i32
    for fn in ("sample_name", "instrument_name", "subsong_name"):
        f = getattr(lib, f"openmpt_module_get_{fn}")
        f.argtypes = [vp, i32]
        f.restype = vp
    lib.openmpt_module_select_subsong.argtypes = [vp, i32]
    lib.openmpt_module_select_subsong.restype = c_int
    lib.openmpt_get_supported_extensions.restype = vp
    lib.openmpt_error_string.argtypes = [c_int]
    lib.openmpt_error_string.restype = vp
    lib.openmpt_log_func_silent.restype = None
    lib.openmpt_error_func_ignore.restype = c_int
    _lib = lib
    return lib


class _Ctl(ctypes.Structure):
    _fields_ = [("ctl", ctypes.c_char_p), ("value", ctypes.c_char_p)]


def _take_string(ptr) -> str:
    if not ptr:
        return ""
    try:
        return ctypes.string_at(ptr).decode("utf-8", "replace")
    finally:
        _lib.openmpt_free_string(ptr)


def supported_extensions() -> set[str]:
    lib = _load()
    return set(_take_string(lib.openmpt_get_supported_extensions()).lower().split(";")) - {""}


@dataclass
class ModuleInfo:
    title: str = ""
    artist: str = ""
    message: str = ""
    tracker: str = ""
    type: str = ""          # short format, e.g. "xm"
    type_long: str = ""     # e.g. "FastTracker II"
    container: str = ""
    date: str = ""
    duration: float = 0.0
    channels: int = 0
    subsongs: int = 1
    subsong_durations: list[float] = field(default_factory=list)
    sample_names: list[str] = field(default_factory=list)
    instrument_names: list[str] = field(default_factory=list)


class OpenMPTError(Exception):
    pass


def probe(data: bytes) -> ModuleInfo:
    """Load a module from memory (sample data skipped) and read its metadata."""
    lib = _load()
    err = ctypes.c_int(0)
    errmsg = ctypes.c_void_p()
    ctls = (_Ctl * 3)(
        _Ctl(b"load.skip_samples", b"1"),
        _Ctl(b"load.skip_plugins", b"1"),
        _Ctl(None, None),
    )
    silent = ctypes.cast(lib.openmpt_log_func_silent, ctypes.c_void_p)
    ignore = ctypes.cast(lib.openmpt_error_func_ignore, ctypes.c_void_p)
    mod = lib.openmpt_module_create_from_memory2(
        data, len(data), silent, None, ignore, None,
        ctypes.byref(err), ctypes.byref(errmsg), ctypes.cast(ctls, ctypes.c_void_p),
    )
    if not mod:
        msg = _take_string(errmsg.value) if errmsg.value else _take_string(lib.openmpt_error_string(err.value))
        raise OpenMPTError(msg or "not a module libopenmpt can load")
    try:
        meta = lambda k: _take_string(lib.openmpt_module_get_metadata(mod, k.encode())).strip()
        info = ModuleInfo(
            title=meta("title"), artist=meta("artist"), message=meta("message_raw"),
            tracker=meta("tracker"), type=meta("type"), type_long=meta("type_long"),
            container=meta("container"), date=meta("date"),
            channels=lib.openmpt_module_get_num_channels(mod),
            subsongs=max(1, lib.openmpt_module_get_num_subsongs(mod)),
        )
        info.sample_names = [_take_string(lib.openmpt_module_get_sample_name(mod, i))
                             for i in range(lib.openmpt_module_get_num_samples(mod))]
        info.instrument_names = [_take_string(lib.openmpt_module_get_instrument_name(mod, i))
                                 for i in range(lib.openmpt_module_get_num_instruments(mod))]
        # Subsong -1 = "all subsongs"; select 0 so the duration is the first (main) song's.
        durations = []
        for i in range(min(info.subsongs, 64)):
            lib.openmpt_module_select_subsong(mod, i)
            durations.append(lib.openmpt_module_get_duration_seconds(mod))
        info.subsong_durations = durations
        info.duration = durations[0] if durations else 0.0
        return info
    finally:
        lib.openmpt_module_destroy(mod)
