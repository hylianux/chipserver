"""Turning a track into audio on request.

Milestone 2: uncached ffmpeg renders, streamed as they're produced. Milestone 3 adds the render
cache (so Range requests and Content-Length work), and native libgme / SID / MIDI playback.
"""

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass

from starlette.responses import FileResponse, Response, StreamingResponse

FORMATS = {
    # name: (ffmpeg output args builder, suffix, content type)
    "opus": (lambda br: ["-c:a", "libopus", "-b:a", f"{br}k", "-f", "ogg"], "opus", "audio/ogg"),
    "ogg": (lambda br: ["-c:a", "libopus", "-b:a", f"{br}k", "-f", "ogg"], "opus", "audio/ogg"),
    "mp3": (lambda br: ["-c:a", "libmp3lame", "-b:a", f"{br}k", "-f", "mp3"], "mp3", "audio/mpeg"),
    "flac": (lambda br: ["-c:a", "flac", "-f", "flac"], "flac", "audio/flac"),
    "wav": (lambda br: ["-c:a", "pcm_s16le", "-f", "wav"], "wav", "audio/wav"),
}
AUDIO_TYPES = {"mp3": "audio/mpeg", "ogg": "audio/ogg", "opus": "audio/ogg", "wav": "audio/wav",
               "flac": "audio/flac", "m4a": "audio/mp4", "aac": "audio/aac", "wma": "audio/x-ms-wma"}

_renders = asyncio.Semaphore(int(os.environ.get("CHIPSERVER_MAX_RENDERS", "8")))


class NotPlayable(Exception):
    pass


@dataclass
class Source:
    """What to feed ffmpeg for a track."""
    path: str
    input_args: list[str]
    is_audio_file: bool      # already an audio file (can be sent as is for format=raw)


def original_type(fmt: str) -> str:
    if fmt in AUDIO_TYPES:
        return AUDIO_TYPES[fmt]
    if fmt in ("mid", "midi", "kar", "rmi"):
        return "audio/midi"
    return f"audio/x-{fmt}"


def source_for(track, file_path: str, render_path: str | None) -> Source:
    pb = track["playback"]
    if pb == "openmpt":
        return Source(file_path, ["-f", "libopenmpt", "-subsong", str(track["subsong"]), "-i", file_path], False)
    if pb == "direct":
        return Source(file_path, ["-i", file_path], True)
    # 'render', and (until milestone 3) gme / sid / midi: the matching recording when there is one
    if render_path:
        return Source(render_path, ["-i", render_path], True)
    raise NotPlayable(f"{track['format']} playback arrives in a later version")


def choose_format(requested: str | None, max_bitrate: int, default_fmt: str, default_br: int) -> tuple[str, int]:
    fmt = (requested or "").lower()
    if fmt not in FORMATS:
        fmt = default_fmt if default_fmt in FORMATS else "opus"
    br = default_br
    if max_bitrate and 0 < max_bitrate < br:
        br = max(32, max_bitrate)
    return fmt, br


def transcoded(default_fmt: str) -> tuple[str, str]:
    _, suffix, ctype = FORMATS.get(default_fmt, FORMATS["opus"])
    return suffix, ctype


async def stream(src: Source, fmt: str, bitrate: int, offset: float, duration: float,
                 raw: bool = False) -> Response:
    if raw and src.is_audio_file and not offset:
        ext = src.path.rsplit(".", 1)[-1].lower()
        return FileResponse(src.path, media_type=AUDIO_TYPES.get(ext, "application/octet-stream"))
    build, _suffix, ctype = FORMATS[fmt]
    args = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error"]
    if offset > 0:
        args += ["-ss", f"{offset:.3f}"]
    args += src.input_args + ["-map", "0:a:0", "-vn", "-map_metadata", "-1"] + build(bitrate) + ["pipe:1"]

    await _renders.acquire()
    try:
        proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.DEVNULL,
                                                    stdin=asyncio.subprocess.DEVNULL)
    except BaseException:
        _renders.release()
        raise

    async def body():
        try:
            while chunk := await proc.stdout.read(64 * 1024):
                yield chunk
        finally:
            if proc.returncode is None:
                proc.kill()
            await proc.wait()
            _renders.release()

    headers = {"X-Content-Duration": f"{max(0.0, duration - offset):.2f}", "Cache-Control": "no-store"}
    return StreamingResponse(body(), media_type=ctype, headers=headers)
