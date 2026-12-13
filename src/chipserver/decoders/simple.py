"""Header readers for formats with no library binding yet: SID (PSID/RSID), MIDI, YM, SC68, AHX/HVL.

These give the catalog titles, authors, subsong counts and (for MIDI) a duration. Playback
for them comes later (milestone 3+): libsidplayfp, a soundfont synth, or a matching render.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field


@dataclass
class HeaderInfo:
    title: str = ""
    artist: str = ""
    released: str = ""
    duration: float = 0.0          # 0 = unknown
    subsongs: int = 1
    start_subsong: int = 0
    extra: dict = field(default_factory=dict)


def _cstr(b: bytes, enc: str = "latin-1") -> str:
    return b.split(b"\0", 1)[0].decode(enc, "replace").strip()


def sid(data: bytes) -> HeaderInfo:
    """PSID/RSID header (C64). Durations need HVSC's Songlengths database, so stay 0 here."""
    if len(data) < 0x76 or data[:4] not in (b"PSID", b"RSID"):
        raise ValueError("not a PSID/RSID file")
    version, = struct.unpack(">H", data[4:6])
    songs, start = struct.unpack(">HH", data[0x0E:0x12])
    info = HeaderInfo(
        title=_cstr(data[0x16:0x36]), artist=_cstr(data[0x36:0x56]), released=_cstr(data[0x56:0x76]),
        subsongs=max(1, songs), start_subsong=max(0, start - 1),
    )
    info.extra = {"sid_type": data[:4].decode(), "sid_version": version}
    return info


def midi(data: bytes) -> HeaderInfo:
    """Standard MIDI file: duration from the tempo map, title from the first track-name event."""
    if data[:4] != b"MThd":
        # RIFF-wrapped MIDI (RMID)
        i = data.find(b"MThd")
        if i < 0:
            raise ValueError("not a MIDI file")
        data = data[i:]
    hlen, fmt, ntrk, div = struct.unpack(">IHHH", data[4:14])
    pos = 8 + hlen
    events = []   # (tick, kind, value)  kind: 't' tempo, 'e' end-ish (any event)
    title = ""
    for trk in range(ntrk):
        if data[pos:pos + 4] != b"MTrk":
            break
        tlen, = struct.unpack(">I", data[pos + 4:pos + 8])
        p, end = pos + 8, min(pos + 8 + tlen, len(data))
        pos = end
        tick, status = 0, 0
        while p < end:
            delta = 0
            while p < end:
                c = data[p]; p += 1
                delta = (delta << 7) | (c & 0x7F)
                if not c & 0x80:
                    break
            tick += delta
            if p >= end:
                break
            c = data[p]
            if c == 0xFF:
                mtype = data[p + 1]; p += 2
                ln = 0
                while p < end:
                    b = data[p]; p += 1
                    ln = (ln << 7) | (b & 0x7F)
                    if not b & 0x80:
                        break
                payload = data[p:p + ln]; p += ln
                if mtype == 0x51 and ln == 3:
                    events.append((tick, "t", int.from_bytes(payload, "big")))
                elif mtype == 0x03 and not title and (trk == 0 or fmt == 0):
                    title = _cstr(payload)
                elif mtype == 0x2F:
                    events.append((tick, "e", 0))
                    break
                continue
            if c in (0xF0, 0xF7):
                p += 1
                ln = 0
                while p < end:
                    b = data[p]; p += 1
                    ln = (ln << 7) | (b & 0x7F)
                    if not b & 0x80:
                        break
                p += ln
                continue
            if c & 0x80:
                status = c; p += 1
            hi = status & 0xF0
            p += 1 if hi in (0xC0, 0xD0) else 2
            events.append((tick, "e", 0))
    if div & 0x8000:   # SMPTE timing
        fps = 256 - (div >> 8)
        tpf = div & 0xFF
        last = max((t for t, _, _ in events), default=0)
        dur = last / (fps * tpf)
    else:
        events.sort(key=lambda e: e[0])
        tempo, last_tick, secs = 500000, 0, 0.0
        for t, kind, val in events:
            secs += (t - last_tick) * tempo / 1e6 / div
            last_tick = t
            if kind == "t":
                tempo = val
        dur = secs
    return HeaderInfo(title=title, duration=dur, extra={"midi_format": fmt, "midi_tracks": ntrk})


def ym(data: bytes) -> HeaderInfo:
    """YM (Atari ST / Amstrad); usually LHA-compressed, in which case only the format is known."""
    if data[2:5] == b"-lh":
        return HeaderInfo(extra={"ym_packed": True})
    if not data[:2] == b"YM" or data[4:12] != b"LeOnArD!":
        raise ValueError("not a YM file")
    nframes, = struct.unpack(">I", data[12:16])
    if data[:4] in (b"YM5!", b"YM6!"):
        attrs, ndigi, clock, rate, loop, extra = struct.unpack(">IHIHIH", data[16:34])
        p = 34
        for _ in range(ndigi):
            n, = struct.unpack(">I", data[p:p + 4]); p += 4 + n
        parts = data[p:].split(b"\0", 3)
        return HeaderInfo(title=_cstr(parts[0]), artist=_cstr(parts[1]),
                          duration=nframes / rate if rate else 0.0, extra={"ym_comment": _cstr(parts[2])})
    return HeaderInfo(duration=nframes / 50.0)


def sc68(data: bytes) -> HeaderInfo:
    """SC68 (Atari ST): chunked; title in TI/MN chunks, author in AN."""
    if not data.startswith(b"SC68"):
        raise ValueError("not an SC68 file")
    # Chunks are "SC" + 2-char id + LE size. FN = disk name, MN = track name, AN = author,
    # TI = track time in seconds (0xFFFFFFFF = unknown), FR/FQ = frames and replay rate.
    info = HeaderInfo()
    p = data.find(b"SC68", 4)
    tracks, first = 0, {}
    while 0 <= p < len(data) - 8 and data[p:p + 2] == b"SC":
        cid = data[p + 2:p + 4]
        size, = struct.unpack("<I", data[p + 4:p + 8])
        body = data[p + 8:p + 8 + size]
        if cid == b"FN":
            info.title = _cstr(body)
        elif cid == b"AN" and not info.artist:
            info.artist = _cstr(body)
        elif cid == b"MU":
            tracks += 1
        elif tracks == 1 and cid in (b"MN", b"TI", b"FR", b"FQ") and size >= 1:
            first[cid] = _cstr(body) if cid == b"MN" else struct.unpack("<I", body[:4])[0]
        elif cid == b"EF":
            break
        p += 8 if cid in (b"68", b"MU") else 8 + size   # SC68 and MU are containers
    if not info.title and first.get(b"MN"):
        info.title = first[b"MN"]
    t = first.get(b"TI")
    if t and t != 0xFFFFFFFF:
        info.duration = float(t)
    elif first.get(b"FR") and first.get(b"FQ"):
        info.duration = first[b"FR"] / first[b"FQ"]
    info.subsongs = max(1, tracks)
    return info


def ahx(data: bytes) -> HeaderInfo:
    """AHX / HivelyTracker: the song title is the first string in the name table."""
    if data[:3] == b"THX":
        off, = struct.unpack(">H", data[4:6])
        return HeaderInfo(title=_cstr(data[off:off + 128]))
    if data[:3] == b"HVL":
        off, = struct.unpack(">H", data[4:6])
        return HeaderInfo(title=_cstr(data[off:off + 128]))
    raise ValueError("not an AHX/HVL file")
