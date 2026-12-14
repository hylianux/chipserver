"""Generated cover art: a symmetric 'pixel sprite' per album/artist id, as a PNG.

No image library needed: the PNG is written by hand (zlib + crc), and cached per id and size.
"""

from __future__ import annotations

import colorsys
import hashlib
import struct
import zlib
from functools import lru_cache

GRID = 8   # 8x8 cells, left half mirrored


def _png(width: int, height: int, rows: list[bytes]) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + r for r in rows)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def _rgb(h: float, l: float, s: float) -> bytes:
    return bytes(int(c * 255) for c in colorsys.hls_to_rgb(h % 1.0, l, s))


@lru_cache(maxsize=2048)
def cover_png(key: str, size: int = 300) -> bytes:
    size = max(32, min(int(size or 300), 1200))
    d = hashlib.sha256(key.encode()).digest()
    hue = d[0] / 255
    bg = _rgb(hue + 0.5, 0.10, 0.35)
    fg = _rgb(hue, 0.60, 0.80)
    fg2 = _rgb(hue + 0.12, 0.72, 0.90)
    bits = int.from_bytes(d[1:9], "big")
    cells = []
    for y in range(GRID):
        row = []
        for x in range(GRID // 2):
            v = (bits >> (y * 4 + x) * 2) & 3
            row.append(bg if v <= 1 else fg if v == 2 else fg2)   # half the cells empty
        cells.append(row + row[::-1])
    # margin of one cell around the sprite
    cell = size / (GRID + 2)
    edges = [round(i * cell) for i in range(GRID + 3)]
    edges[-1] = size
    spans = [edges[i + 1] - edges[i] for i in range(GRID + 2)]   # pixel width of each cell column
    blank = bg * size
    lines = []
    for cy in range(GRID):
        lines.append(bg * spans[0] + b"".join(cells[cy][cx] * spans[cx + 1] for cx in range(GRID)) + bg * spans[-1])
    rows = []
    for i in range(GRID + 2):
        line = lines[i - 1] if 1 <= i <= GRID else blank
        rows.extend([line] * spans[i])
    return _png(size, size, rows)
