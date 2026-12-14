import json
import os

import pytest

from chipserver import companions, scanner
from chipserver.config import Source
from chipserver.decoders import xmp

from test_xmp import _mod

NT = b"ST1.3 ModuleINFO" + bytes(8176)


def test_names():
    assert companions.modules_for("d/song_nt.mod") == ["d/song.mod"]
    assert companions.modules_for("d/song.mod.nt") == ["d/song.mod"]
    assert companions.modules_for("song.nt") == ["song.mod", "song.MOD"]
    assert "d/song.mod.nt" in companions.companions_for("d/song.mod")
    assert "d/song_nt.mod" in companions.companions_for("d/song.mod")


def test_detect():
    assert companions.is_companion(NT) and not companions.has_instruments(NT)
    assert companions.has_instruments(NT[:200] + b"AM" + NT[202:])
    assert not companions.is_companion(_mod())


def test_paired_copies_and_refreshes(tmp_path):
    src = tmp_path / "src"; src.mkdir()
    (src / "song.mod").write_bytes(_mod()); (src / "song_nt.mod").write_bytes(NT)
    p = companions.paired(tmp_path / "data", "ab" * 16, str(src / "song.mod"), str(src / "song_nt.mod"))
    assert os.path.basename(p) == "song.mod" and open(p + ".nt", "rb").read() == NT
    os.utime(src / "song_nt.mod", (os.path.getmtime(p) + 10,) * 2)
    (src / "song_nt.mod").write_bytes(NT[:-1] + b"\1")
    os.utime(src / "song_nt.mod", (os.path.getmtime(p) + 10,) * 2)
    companions.paired(tmp_path / "data", "ab" * 16, str(src / "song.mod"), str(src / "song_nt.mod"))
    assert open(p + ".nt", "rb").read().endswith(b"\1")       # a newer companion is copied again


@pytest.mark.skipif(not xmp.available(), reason="libxmp not installed")
def test_scanner(tmp_path, monkeypatch):
    src = tmp_path / "mods"; src.mkdir()
    (src / "song.mod").write_bytes(_mod()); (src / "song_nt.mod").write_bytes(NT)
    monkeypatch.setattr(scanner, "UNWRAP_DIR", tmp_path / "data")
    s = Source(name="t", path=src, kind="modules")
    comp = scanner.probe_file(s, "song_nt.mod", len(NT), 0)
    assert comp["decoder"] == "companion" and json.loads(comp["extra"])["companion_of"] == "song.mod"
    mod = scanner.probe_file(s, "song.mod", len(_mod()), 0)
    assert mod["decoder"] == "xmp" and json.loads(mod["extra"])["companion"]["relpath"] == "song_nt.mod"
    assert mod["title"] == "test song"
