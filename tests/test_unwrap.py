import gzip
import io
import os
import struct
import zipfile

import pytest

from chipserver import tools, unwrap

MOD = b"fake module " * 100


def _zip(members: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in members.items():
            z.writestr(name, data)
    return buf.getvalue()


def _applesingle(fork: bytes, name: bytes) -> bytes:
    head = b"\x00\x05\x16\x00" + struct.pack(">I", 0x20000) + b"\0" * 16 + struct.pack(">H", 2)
    off = len(head) + 24
    entries = struct.pack(">III", 3, off, len(name)) + struct.pack(">III", 1, off + len(name), len(fork))
    return head + entries + name + fork


def test_zip_picks_the_music():
    u = unwrap.unwrap(_zip({"readme.txt": b"x" * 5000, "SONG.MOD": MOD}))
    assert u.data == MOD and u.layers == ["zip"] and u.name == "SONG.MOD"


def test_zip_without_music_is_not_unwrapped():
    assert unwrap.unwrap(_zip({"a.txt": b"1", "b.txt": b"2"})) is None


def test_applesingle_inside_zip():
    u = unwrap.unwrap(_zip({"song": _applesingle(MOD, b"SIRKUS.MOD")}))
    assert u.data == MOD and u.layers == ["zip", "AppleSingle"] and u.name == "SIRKUS.MOD"


def test_plain_data_is_not_wrapped(monkeypatch):
    monkeypatch.setattr(unwrap, "DEPACK", "/nonexistent")
    monkeypatch.setattr(tools, "find", lambda name, configured=None: None)
    assert unwrap.unwrap(MOD) is None


def test_store_and_cached(tmp_path):
    u = unwrap.unwrap(_zip({"x/SONG.MOD": MOD}))
    p = unwrap.store(tmp_path, "ab" * 16, "s/song_1.mod", u)
    assert p.endswith("SONG.MOD") and open(p, "rb").read() == MOD
    assert unwrap.cached(tmp_path, "ab" * 16, "s/song_1.mod", "/unused") == p
    src = tmp_path / "orig.zip"
    src.write_bytes(_zip({"OTHER.MOD": MOD}))
    p2 = unwrap.cached(tmp_path, "cd" * 16, "o/other.mod", str(src))    # cache lost: remade
    assert os.path.basename(p2) == "OTHER.MOD"


@pytest.mark.skipif(not tools.find("depack"), reason="native/depack not built")
def test_depack_gzip():
    u = unwrap.unwrap(gzip.compress(MOD))
    assert u.data == MOD and len(u.layers) == 1
