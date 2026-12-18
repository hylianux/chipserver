"""The native/*pcm helpers (AdPlug, ASAP, V2, UADE): scanning and playback plans, with a stand-in
helper so the tests don't need the real ones built."""

import json
import os
import stat

from chipserver import config, helpers, scanner, systems, tools
from chipserver.api import streaming

INFO = {"format": "HSC Adlib Composer", "title": "Tune", "author": "Someone", "subsongs": 2,
        "default": 1, "lengths": [12.5, None]}


def fake_helper(tmp_path, monkeypatch, name):
    script = tmp_path / name
    script.write_text("#!/bin/sh\n"
                      f"if [ \"$1\" = --info ]; then echo '{json.dumps(INFO)}'; exit 0; fi\n"
                      "head -c 4000 /dev/zero\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    real = tools.find
    monkeypatch.setattr(tools, "find", lambda n, configured=None: str(script) if n == name else real(n, configured))
    return script


def test_scan_with_a_helper(tmp_path, monkeypatch):
    fake_helper(tmp_path, monkeypatch, "adlibpcm")
    music = tmp_path / "music"
    music.mkdir()
    (music / "song.hsc").write_bytes(os.urandom(500))
    src = config.Source(name="m", label="M", path=music, kind="collection")
    row = scanner.probe_file(src, "song.hsc", 500, 0)
    assert row["decoder"] == "adplug" and row["error"] is None
    assert row["title"] == "Tune" and row["artist"] == "Someone" and row["format_long"] == "HSC Adlib Composer"
    assert row["subsongs"] == 2 and row["start_subsong"] == 1 and row["duration"] is None
    assert json.loads(row["extra"])["tracks"][0]["duration"] == 12.5
    assert systems.system_of("hsc", "adplug") == "PC (AdLib FM)"
    assert systems.system_of("weird", "uade") == "Amiga"


def test_playback_plan(tmp_path, monkeypatch):
    script = fake_helper(tmp_path, monkeypatch, "v2mpcm")
    r = streaming.Renderers()
    plan = r.plan({"playback": "v2m", "subsong": 0, "duration": 30.0, "duration_known": 1, "format": "v2m"},
                  "/x/song.v2m", None)
    assert plan.producer == [str(script), "/x/song.v2m", "0", "30.00"]     # fixed 44.1 kHz: no rate argument
    assert plan.input_args[plan.input_args.index("-ar") + 1] == "44100"
    assert helpers.BY_DECODER["adplug"].rate is None                      # AdPlug takes the rate


def test_helper_missing_is_skipped_quietly(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "find", lambda n, configured=None: None)
    music = tmp_path / "music"
    music.mkdir()
    (music / "x.qqq").write_bytes(os.urandom(300))
    row = scanner.probe_file(config.Source(name="m", label="M", path=music, kind="collection"), "x.qqq", 300, 0)
    assert row["decoder"] == "none" and "not built" not in row["error"]
