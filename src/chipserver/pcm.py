"""PCM producers run as child processes: raw s16le stereo at 48 kHz on stdout, piped into ffmpeg.

    python -m chipserver.pcm gme <file> <track> <seconds> <fade 0|1>
    python -m chipserver.pcm xmp <file> <seconds>          (libxmp; stops at the module's end)

Kept in their own process so a misbehaving emulator can't stall or crash the server.
"""

from __future__ import annotations

import ctypes
import sys

RATE = 48000
FADE_SECONDS = 8


def gme(path: str, track: int, seconds: float, fade: bool) -> int:
    from .decoders import gme as g
    lib = g._load()
    lib.gme_start_track.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.gme_start_track.restype = ctypes.c_char_p
    lib.gme_play.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_short)]
    lib.gme_play.restype = ctypes.c_char_p
    lib.gme_set_fade.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.gme_set_fade.restype = None
    lib.gme_track_ended.argtypes = [ctypes.c_void_p]
    lib.gme_track_ended.restype = ctypes.c_int

    data = open(path, "rb").read()
    emu = ctypes.c_void_p()
    err = lib.gme_open_data(data, len(data), ctypes.byref(emu), RATE)
    if err:
        print(f"gme: {err.decode(errors='replace')}", file=sys.stderr)
        return 1
    try:
        err = lib.gme_start_track(emu, track)
        if err:
            print(f"gme: {err.decode(errors='replace')}", file=sys.stderr)
            return 1
        total = int(seconds * RATE) * 2            # stereo samples
        if fade:
            lib.gme_set_fade(emu, max(0, int((seconds - FADE_SECONDS) * 1000)))
        chunk = 8192                               # samples (must be even: stereo)
        buf = (ctypes.c_short * chunk)()
        out = sys.stdout.buffer
        done = 0
        while done < total and not lib.gme_track_ended(emu):
            n = min(chunk, total - done)
            n -= n % 2
            if lib.gme_play(emu, n, buf):
                break
            out.write(memoryview(buf).cast("B")[: n * 2])
            done += n
        out.flush()
        return 0
    except BrokenPipeError:
        return 0
    finally:
        lib.gme_delete(emu)


def xmp(path: str, seconds: float) -> int:
    from .decoders import xmp as x
    try:
        mod = x.Module(path=path)           # from the path: a companion .nt next to it is read too
    except x.XmpError as e:
        print(e, file=sys.stderr)
        return 1
    left = int(seconds * RATE) * 4                 # bytes
    out = sys.stdout.buffer
    with mod:
        for chunk in mod.pcm(RATE):
            out.write(chunk[:left])
            left -= len(chunk)
            if left <= 0:
                break
    out.flush()
    return 0


def main(argv: list[str]) -> int:
    if len(argv) >= 5 and argv[0] == "gme":
        _, path, track, seconds, fade = argv[:5]
        return gme(path, int(track), float(seconds), fade == "1")
    if len(argv) >= 3 and argv[0] == "xmp":
        return xmp(argv[1], float(argv[2]))
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except BrokenPipeError:
        sys.exit(0)
