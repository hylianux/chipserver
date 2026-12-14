import pytest

from chipserver.decoders import xmp

pytestmark = pytest.mark.skipif(not xmp.available(), reason="libxmp not installed")


def _mod() -> bytes:
    """A minimal 4-channel M.K. module: one sample, one pattern with a note on every row."""
    head = bytearray(b"test song".ljust(20, b"\0"))
    head += b"square".ljust(22, b"\0") + (32).to_bytes(2, "big") + bytes([0, 64]) + (0).to_bytes(2, "big") + (32).to_bytes(2, "big")
    head += bytes(30) * 30
    head += bytes([1, 127]) + bytes(128) + b"M.K."
    cell = bytes([0x01, 0xAC, 0x10, 0x00])                # period 428 (C-2), sample 1
    pattern = (cell + bytes(12)) * 64
    sample = bytes([100] * 32 + [156] * 32)
    return bytes(head) + pattern + sample


def test_probe_and_render():
    info = xmp.probe(_mod())
    assert info.channels == 4 and info.title == "test song" and 5 < info.duration < 10
    with xmp.Module(_mod()) as m:
        pcm = b"".join(m.pcm(48000))
    assert 5 * 48000 * 4 < len(pcm) < 10 * 48000 * 4 and any(pcm)


def test_rejects_junk():
    with pytest.raises(xmp.XmpError):
        xmp.probe(b"\x01\x02" * 4000)


def test_xmp_plan():
    from chipserver.api import streaming
    track = {"playback": "xmp", "subsong": 0, "duration": 120.0, "duration_known": 1, "format": "med"}
    plan = streaming.Renderers().plan(track, "/music/x.med", None)
    assert plan.tag == "xmp" and plan.producer[-3:] == ["xmp", "/music/x.med", "120.00"]
