"""Turning a track into audio on request, with a disk cache.

A *plan* says how to get PCM for a track: ffmpeg's libopenmpt demuxer, an audio file, or a child
process that writes raw PCM (libgme via chipserver.pcm, sidpcm for SID, fluidsynth for MIDI).
ffmpeg then encodes it.

The first request for a (track, format, bitrate) starts a render job. Its output is written to the
cache as it's produced, and the request streams the growing file, so playback starts at once.
Later requests, and Range requests (seeking), get the finished file with Content-Length. The
cache is capped by size; the least recently used renders are removed first.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import shutil
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from starlette.responses import FileResponse, Response, StreamingResponse

from .. import helpers, tools
from ..decoders import xmp

log = logging.getLogger("chipserver.render")

RENDER_VERSION = "2"     # bump when render settings change, so old cache entries aren't reused
RATE = 48000
FADE_SECONDS = 8

FORMATS = {
    # name: (ffmpeg output args builder, suffix, content type, streamable while rendering)
    "opus": (lambda br: ["-c:a", "libopus", "-b:a", f"{br}k", "-f", "ogg"], "opus", "audio/ogg", True),
    "mp3": (lambda br: ["-c:a", "libmp3lame", "-b:a", f"{br}k", "-f", "mp3"], "mp3", "audio/mpeg", True),
    "flac": (lambda br: ["-c:a", "flac", "-f", "flac"], "flac", "audio/flac", False),
    "wav": (lambda br: ["-c:a", "pcm_s16le", "-f", "wav"], "wav", "audio/wav", False),
}
ALIASES = {"ogg": "opus", "oga": "opus"}
AUDIO_TYPES = {"mp3": "audio/mpeg", "ogg": "audio/ogg", "opus": "audio/ogg", "wav": "audio/wav",
               "flac": "audio/flac", "m4a": "audio/mp4", "aac": "audio/aac", "wma": "audio/x-ms-wma"}
SOUNDFONTS = ["/usr/share/soundfonts/FluidR3_GM.sf2", "/usr/share/sounds/sf2/FluidR3_GM.sf2",
              "/usr/share/soundfonts/default.sf2", "/usr/share/sounds/sf2/default-GM.sf2",
              "/usr/share/sounds/sf2/TimGM6mb.sf2"]


class NotPlayable(Exception):
    pass


@dataclass
class Plan:
    """How to make audio for one track."""
    tag: str                          # openmpt | file | gme | xmp | sid | hvl | sc68 | midi (part of the cache key)
    input_args: list[str]             # ffmpeg input arguments
    path: str                         # the file read (module, recording, ...)
    producer: list[str] | None = None # command writing raw PCM to stdout, piped to ffmpeg
    filters: list[str] = field(default_factory=list)
    is_audio_file: bool = False       # an audio file that can be sent as is for format=raw


def original_type(fmt: str) -> str:
    if fmt in AUDIO_TYPES:
        return AUDIO_TYPES[fmt]
    if fmt in ("mid", "midi", "kar", "rmi"):
        return "audio/midi"
    return f"audio/x-{fmt}"


def transcoded(default_fmt: str) -> tuple[str, str]:
    _, suffix, ctype, _ = FORMATS.get(ALIASES.get(default_fmt, default_fmt), FORMATS["opus"])
    return suffix, ctype


def choose_format(requested: str | None, max_bitrate: int, default_fmt: str, default_br: int) -> tuple[str, int]:
    fmt = ALIASES.get((requested or "").lower(), (requested or "").lower())
    if fmt not in FORMATS:
        fmt = ALIASES.get(default_fmt, default_fmt)
        fmt = fmt if fmt in FORMATS else "opus"
    br = default_br
    if max_bitrate and 0 < max_bitrate < br:
        br = max(32, max_bitrate)
    return fmt, br


class Renderers:
    """Finds the external tools once: sidpcm, fluidsynth and a soundfont."""

    def __init__(self, sidpcm: str | None = None, soundfont: str | None = None,
                 prefer_recordings: tuple[str, ...] = ("midi",), hvlpcm: str | None = None,
                 sc68pcm: str | None = None):
        self.sidpcm = tools.find("sidpcm", sidpcm)
        self.hvlpcm = tools.find("hvlpcm", hvlpcm)
        self.sc68pcm = tools.find("sc68pcm", sc68pcm)
        self.helpers = {h.decoder: tools.find(h.tool) for h in helpers.HELPERS}
        self.fluidsynth = shutil.which("fluidsynth")
        self.soundfont = soundfont or next((p for p in SOUNDFONTS if os.path.exists(p)), None)
        self.prefer_recordings = prefer_recordings

    def summary(self) -> str:
        return (f"sid: {self.sidpcm or 'missing (build native/sidpcm)'}; "
                f"ahx/hvl: {self.hvlpcm or 'missing (build native/hvlpcm)'}; "
                f"sc68: {self.sc68pcm or 'missing (build native/sc68pcm)'}; "
                f"libxmp: {'yes' if xmp.available() else 'missing (libxmp4)'}; "
                + "".join(f"{h.decoder}: {self.helpers[h.decoder] or f'missing (build native/{h.tool})'}; "
                          for h in helpers.HELPERS) +
                f"midi: {self.fluidsynth or 'fluidsynth missing'} + {self.soundfont or 'no soundfont'}")

    def plan(self, track, file_path: str, render_path: str | None) -> Plan:
        pb, sub = track["playback"], track["subsong"]
        seconds = float(track["duration"])
        known = bool(track["duration_known"])
        fade = [] if known else [f"afade=t=out:st={max(0.0, seconds - FADE_SECONDS):.2f}:d={FADE_SECONDS}"]
        if pb == "openmpt":
            return Plan("openmpt", ["-f", "libopenmpt", "-subsong", str(sub), "-i", file_path], file_path)
        if pb == "direct":
            return Plan("file", ["-i", file_path], file_path, is_audio_file=True)
        recording = Plan("file", ["-i", render_path], render_path, is_audio_file=True) if render_path else None
        if recording and (pb in self.prefer_recordings or pb == "render"):
            return recording
        pcm = lambda ch: ["-f", "s16le", "-ar", str(RATE), "-ac", str(ch), "-i", "pipe:0"]
        if pb == "xmp":
            return Plan("xmp", pcm(2), file_path, filters=fade, producer=[
                sys.executable, "-m", "chipserver.pcm", "xmp", file_path, f"{seconds:.2f}"])
        if pb == "gme":
            return Plan("gme", pcm(2), file_path, producer=[
                sys.executable, "-m", "chipserver.pcm", "gme", file_path, str(sub), f"{seconds:.2f}", "0" if known else "1"])
        if pb == "sid" and self.sidpcm:
            return Plan("sid", pcm(1), file_path, filters=fade,
                        producer=[self.sidpcm, file_path, str(sub + 1), f"{seconds:.2f}", str(RATE)])
        if pb == "hvl" and self.hvlpcm:
            return Plan("hvl", pcm(2), file_path, filters=fade,
                        producer=[self.hvlpcm, file_path, str(sub), f"{seconds:.2f}", str(RATE)])
        if pb == "sc68" and self.sc68pcm:
            return Plan("sc68", pcm(2), file_path, filters=fade,
                        producer=[self.sc68pcm, file_path, str(sub + 1), f"{seconds:.2f}", str(RATE)])
        if pb in self.helpers and self.helpers[pb]:
            h = helpers.BY_DECODER[pb]
            rate = h.rate or RATE
            return Plan(pb, ["-f", "s16le", "-ar", str(rate), "-ac", "2", "-i", "pipe:0"], file_path, filters=fade,
                        producer=[self.helpers[pb], file_path, str(sub), f"{seconds:.2f}"]
                        + ([] if h.rate else [str(RATE)]))
        if pb == "midi" and self.fluidsynth and self.soundfont:
            # -F renders to stdout as fast as possible; the file driver means no sound device is opened
            return Plan("midi", pcm(2), file_path, producer=[
                self.fluidsynth, "-q", "-ni", "-a", "file", "-o", "audio.file.name=/dev/null", "-g", "0.35",
                "-r", str(RATE), "-O", "s16", "-T", "raw", "-F", "-", self.soundfont, file_path])
        if recording:
            return recording
        raise NotPlayable(f"no decoder here for {track['format']} ({pb})")


def ffmpeg_args(plan: Plan, fmt: str, bitrate: int, offset: float = 0.0, out: str = "pipe:1") -> list[str]:
    build = FORMATS[fmt][0]
    args = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y"]
    if offset > 0 and not plan.producer:
        args += ["-ss", f"{offset:.3f}"]          # input seek: fast for files and modules
    args += plan.input_args
    if offset > 0 and plan.producer:
        args += ["-ss", f"{offset:.3f}"]          # PCM from a pipe: decode and drop
    args += ["-map", "0:a:0", "-vn", "-map_metadata", "-1", "-ac", "2"]
    if plan.filters:
        args += ["-af", ",".join(plan.filters)]
    if fmt == "opus":
        args += ["-ar", str(RATE)]
    return args + build(bitrate) + [out]


async def spawn(plan: Plan, args: list[str], stdout=asyncio.subprocess.PIPE):
    """Start ffmpeg, fed by the plan's PCM producer if it has one. Returns (ffmpeg, producer)."""
    producer = None
    stdin = asyncio.subprocess.DEVNULL
    r = w = None
    if plan.producer:
        r, w = os.pipe()
        env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)}
        producer = await asyncio.create_subprocess_exec(*plan.producer, stdout=w, stderr=asyncio.subprocess.PIPE,
                                                        stdin=asyncio.subprocess.DEVNULL, env=env)
        os.close(w)
        stdin = r
    try:
        ff = await asyncio.create_subprocess_exec(*args, stdin=stdin, stdout=stdout,
                                                  stderr=asyncio.subprocess.PIPE)
    finally:
        if r is not None:
            os.close(r)
    return ff, producer


async def _reap(ff, producer, ok: bool):
    for p in (ff, producer):
        if p and p.returncode is None and not ok:
            p.kill()
    errs = []
    for p in (producer, ff):
        if p:
            await p.wait()
            if p.stderr:
                e = (await p.stderr.read()).decode("utf-8", "replace").strip()
                if e:
                    errs.append(e[-400:])
    return errs


class Job:
    def __init__(self, key: str, part: Path, final: Path, ctype: str, streamable: bool):
        self.key, self.part, self.final, self.ctype, self.streamable = key, part, final, ctype, streamable
        self.size = 0
        self.done = asyncio.Event()
        self.failed: str | None = None
        self.changed = asyncio.Event()

    def notify(self):
        self.changed.set()
        self.changed = asyncio.Event()


class RenderCache:
    def __init__(self, root: Path, max_bytes: int, max_jobs: int = 8, job_timeout: float = 900):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.max_bytes = max_bytes
        self.jobs: dict[str, Job] = {}
        self.job_timeout = job_timeout
        self._sem: asyncio.Semaphore | None = None
        self.max_jobs = max_jobs
        for p in self.root.glob("*.part"):
            p.unlink(missing_ok=True)

    @property
    def sem(self) -> asyncio.Semaphore:
        if self._sem is None:
            self._sem = asyncio.Semaphore(self.max_jobs)
        return self._sem

    @staticmethod
    def key(track, file_mtime: int, plan: Plan, fmt: str, bitrate: int) -> str:
        br = bitrate if FORMATS[fmt][3] else 0
        raw = f"{RENDER_VERSION}|{track['id']}|{track['subsong']}|{file_mtime}|{plan.tag}|{plan.path}|{fmt}|{br}"
        return hashlib.sha1(raw.encode()).hexdigest()[:24]

    def path(self, key: str, fmt: str) -> Path:
        return self.root / f"{key}.{FORMATS[fmt][1]}"

    def cached(self, key: str, fmt: str) -> Path | None:
        p = self.path(key, fmt)
        if p.exists():
            now = time.time()
            os.utime(p, (now, now))        # LRU: mark as recently used
            return p
        return None

    def job(self, key: str, plan: Plan, fmt: str, bitrate: int) -> Job:
        if key in self.jobs:
            return self.jobs[key]
        final = self.path(key, fmt)
        _, _, ctype, streamable = FORMATS[fmt]
        job = Job(key, final.with_name(final.name + ".part"), final, ctype, streamable)
        self.jobs[key] = job
        asyncio.get_running_loop().create_task(self._run(job, plan, fmt, bitrate))
        return job

    async def _run(self, job: Job, plan: Plan, fmt: str, bitrate: int):
        try:
            async with self.sem:
                await asyncio.wait_for(self._render(job, plan, fmt, bitrate), self.job_timeout)
            os.replace(job.part, job.final)
            self.evict()
        except Exception as e:   # noqa: BLE001
            job.failed = job.failed or f"{type(e).__name__}: {e}"
            log.warning("render failed (%s): %s", plan.path, job.failed)
            job.part.unlink(missing_ok=True)
        finally:
            job.done.set()
            job.notify()
            self.jobs.pop(job.key, None)

    async def _render(self, job: Job, plan: Plan, fmt: str, bitrate: int):
        if job.streamable:
            ff, producer = await spawn(plan, ffmpeg_args(plan, fmt, bitrate))
            ok = False
            try:
                with open(job.part, "wb") as out:
                    while chunk := await ff.stdout.read(64 * 1024):
                        out.write(chunk)
                        out.flush()
                        job.size += len(chunk)
                        job.notify()
                ok = True
            finally:
                errs = await _reap(ff, producer, ok)
        else:   # flac / wav: ffmpeg needs a seekable file to write correct headers
            ff, producer = await spawn(plan, ffmpeg_args(plan, fmt, bitrate, out=str(job.part)),
                                       stdout=asyncio.subprocess.DEVNULL)
            ok = False
            try:
                await ff.wait()
                ok = True
            finally:
                errs = await _reap(ff, producer, ok)
            job.size = job.part.stat().st_size if job.part.exists() else 0
        if ff.returncode != 0 or job.size == 0:
            job.failed = "; ".join(errs) or f"ffmpeg exited with {ff.returncode}"
            raise RuntimeError(job.failed)

    def evict(self):
        files = [(p.stat().st_mtime, p.stat().st_size, p) for p in self.root.iterdir()
                 if p.is_file() and not p.name.endswith(".part")]
        total = sum(s for _, s, _ in files)
        for _, size, p in sorted(files):
            if total <= self.max_bytes:
                break
            p.unlink(missing_ok=True)
            total -= size

    def stats(self) -> dict:
        files = [p for p in self.root.iterdir() if p.is_file() and not p.name.endswith(".part")]
        return {"files": len(files), "bytes": sum(p.stat().st_size for p in files),
                "max_bytes": self.max_bytes, "rendering": len(self.jobs)}


async def tail(job: Job):
    """Stream a render as it is written."""
    with open(job.part, "rb") as f:
        pos = 0
        while True:
            changed = job.changed
            if pos < job.size:
                data = f.read(job.size - pos)
                pos += len(data)
                if data:
                    yield data
                    continue
            if job.done.is_set():
                rest = f.read()       # the file may have been renamed: the open handle still works
                if rest:
                    yield rest
                return
            try:
                await asyncio.wait_for(changed.wait(), 5)
            except asyncio.TimeoutError:
                pass


def _range_start(range_header: str | None) -> int:
    m = re.match(r"bytes=(\d*)-", range_header or "")
    return int(m.group(1)) if m and m.group(1) else 0


async def respond(cache: RenderCache, key: str, plan: Plan, fmt: str, bitrate: int, duration: float,
                  range_header: str | None, offset: float = 0.0, raw: bool = False,
                  download_name: str | None = None) -> Response:
    headers = {"X-Content-Duration": f"{max(0.0, duration - offset):.2f}"}
    if raw and plan.is_audio_file and not offset:
        ext = plan.path.rsplit(".", 1)[-1].lower()
        return FileResponse(plan.path, media_type=AUDIO_TYPES.get(ext, "application/octet-stream"),
                            headers=headers, filename=download_name)
    _, suffix, ctype, _ = FORMATS[fmt]
    if offset > 0:
        # timeOffset: cut from the cached render if there is one, else render from that point
        done = cache.cached(key, fmt)
        if done:
            src = Plan("file", ["-i", str(done)], str(done))
            args = ffmpeg_args(src, fmt, bitrate, offset)
        else:
            src, args = plan, ffmpeg_args(plan, fmt, bitrate, offset)
        return await _pipe_response(src, args, ctype, headers)
    done = cache.cached(key, fmt)
    if done:
        return FileResponse(done, media_type=ctype, headers=headers, filename=download_name)
    job = cache.job(key, plan, fmt, bitrate)
    if download_name or not job.streamable or _range_start(range_header) > 0:
        await job.done.wait()          # a download, flac/wav, or a seek: wait for the whole file
        if job.failed or not job.final.exists():
            raise NotPlayable(f"render failed: {job.failed}")
        return FileResponse(job.final, media_type=ctype, headers=headers, filename=download_name)
    # first play: stream the render as it's produced
    for _ in range(100):               # wait briefly for the first bytes (or a quick failure)
        if job.size or job.done.is_set():
            break
        await asyncio.sleep(0.05)
    if job.done.is_set() and job.failed:
        raise NotPlayable(f"render failed: {job.failed}")
    return StreamingResponse(tail(job), media_type=ctype, headers={**headers, "Cache-Control": "no-store"})


async def _pipe_response(plan: Plan, args: list[str], ctype: str, headers: dict) -> Response:
    ff, producer = await spawn(plan, args)

    async def body():
        ok = False
        try:
            while chunk := await ff.stdout.read(64 * 1024):
                yield chunk
            ok = True
        finally:
            await _reap(ff, producer, ok)

    return StreamingResponse(body(), media_type=ctype, headers={**headers, "Cache-Control": "no-store"})
