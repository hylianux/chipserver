import struct

from chipserver.classify import find_composer, keygen_title
from chipserver.decoders import simple


def test_keygen_title_strips_group_prefix():
    assert keygen_title("AGAiN", "AGAiN/AGAiN - AutoShutdown kg.xm") == "AutoShutdown kg"
    assert keygen_title("FFF", "FFF/FFF - 1Click DVD Copy Pro 3.0.1.9 crk.mod") == "1Click DVD Copy Pro 3.0.1.9 crk"
    assert keygen_title("X", "X/no prefix here kg.xm") == "no prefix here kg"


def test_composer_from_artist_field_wins():
    assert find_composer("Purple Motion", "composed by someone else", None) == ("Purple Motion", "artist-field")


def test_composer_strong_phrase_across_sample_names():
    names = "Bassdrum\nHihat\ncomposed by maktone/\ncls.sst.sac.flt !"
    assert find_composer(None, None, names) == ("maktone", "names")


def test_composer_ignores_rippers_and_covers():
    assert find_composer(None, None, "Extracted by Rav3n\nFor KeygenMusic.net") == (None, None)
    assert find_composer(None, None, "As played by Metallica") == (None, None)


def test_composer_trailing_of_is_dropped():
    assert find_composer(None, None, "music by pink of\nabyss")[0] in ("pink", "pink of abyss")


def test_composer_stopwords():
    assert find_composer(None, "greetings by everyone", None) == (None, None)


def _psid(name=b"Loadsafun", author=b"Tomas Danko", songs=5, start=4):
    h = bytearray(0x7C)
    h[0:4] = b"PSID"
    h[4:6] = struct.pack(">H", 2)
    h[0x0E:0x12] = struct.pack(">HH", songs, start)
    h[0x16:0x16 + len(name)] = name
    h[0x36:0x36 + len(author)] = author
    return bytes(h)


def test_sid_header():
    i = simple.sid(_psid())
    assert (i.title, i.artist, i.subsongs, i.start_subsong) == ("Loadsafun", "Tomas Danko", 5, 3)


def _midi(ticks=960, tempo=500000):
    # format 0, 1 track, 480 ticks/quarter; set tempo, a note, end of track after `ticks`
    trk = (b"\x00\xff\x51\x03" + tempo.to_bytes(3, "big") + b"\x00\xff\x03\x04Song"
           + b"\x00\x90\x40\x40" + bytes([0x87, 0x40]) + b"\x80\x40\x00" + b"\x00\xff\x2f\x00")
    return b"MThd" + struct.pack(">IHHH", 6, 0, 1, 480) + b"MTrk" + struct.pack(">I", len(trk)) + trk


def test_midi_duration_and_title():
    i = simple.midi(_midi())
    assert i.title == "Song"
    assert abs(i.duration - 1.0) < 1e-6   # 960 ticks at 480 tpq, 120 bpm = 2 beats = 1 s


def test_prowizard_credit_is_not_the_composer():
    names = "by Unix\nSamples were DELTA!\nRipped'n'Converted\nwith Pro-Wizard 2.20\n  written by Gryzor!"
    assert find_composer(None, None, names) == ("Unix", "names")


def test_tidy_artist():
    from chipserver.classify import tidy_artist
    assert tidy_artist("Purple Motion 1994-95") == "Purple Motion"
    assert tidy_artist("Purple Motion's works") == "Purple Motion"
    assert tidy_artist("purple motion-93") == "purple motion"
    assert tidy_artist("Jogeir (c) 1996") == "Jogeir"
    assert tidy_artist("4-mat") == "4-mat"
    assert tidy_artist("Skaven/FC") == "Skaven/FC"


def test_handle():
    from chipserver.classify import handle
    assert handle("Purple Motion/FC") == "Purple Motion"
    assert handle("4-mat of anarchy") == "4-mat"
    assert handle("maktone^superstars") == "maktone"
    assert handle("Jogeir Liljedahl") == "Jogeir Liljedahl"


def test_shipped_configs_parse():
    from pathlib import Path
    from chipserver import config
    root = Path(__file__).resolve().parents[1]
    for p in (root / "chipserver.example.toml", root / "deploy/docker/chipserver.toml"):
        cfg = config.load(p)
        assert [s.name for s in cfg.sources] == ["keygen", "modcollection", "keygen-renders"], p
        assert cfg.prefer_recordings == ("midi",)


def test_gme_default_track():
    from chipserver.decoders.gme import default_track
    assert default_track(b"NESM\x1a\x01\x10\x05" + bytes(120)) == 4
    assert default_track(b"SAP\r\nAUTHOR \"x\"\r\nDEFSONG 2\r\n\xff\xff") == 2
    assert default_track(b"SNES-SPC700") == 0


def test_hvl_plan_and_route():
    from chipserver import classify
    from chipserver.api import streaming
    assert classify.PLAYBACK["hvl"] == "hvl"
    r = streaming.Renderers(hvlpcm="/opt/hvlpcm", prefer_recordings=("midi",))
    track = {"playback": "hvl", "subsong": 2, "duration": 93.0, "duration_known": 1, "format": "ahx"}
    plan = r.plan(track, "/music/x.ahx", "/music/x.mp3")      # a recording exists but hvl isn't preferred
    assert plan.tag == "hvl" and plan.producer == ["/opt/hvlpcm", "/music/x.ahx", "2", "93.00", "48000"]
    assert not plan.filters
    loose = r.plan({**track, "duration_known": 0}, "/music/x.ahx", None)
    assert loose.filters and loose.filters[0].startswith("afade=t=out")
    assert streaming.Renderers(hvlpcm="/opt/hvlpcm", prefer_recordings=("hvl",)).plan(track, "/music/x.ahx", "/music/x.mp3").tag == "file"


def test_hvlpcm_info_if_built():
    import json, shutil, subprocess
    import pytest
    from chipserver import tools
    tool = tools.find("hvlpcm")
    if not tool:
        pytest.skip("native/hvlpcm not built")
    bad = subprocess.run([tool, "--info", "/dev/null"], capture_output=True, text=True)
    assert bad.returncode != 0
    usage = subprocess.run([tool], capture_output=True, text=True)
    assert usage.returncode == 2 and "usage" in usage.stderr


def test_sc68_plan():
    from chipserver import classify
    from chipserver.api import streaming
    assert classify.PLAYBACK["sc68"] == "sc68"
    r = streaming.Renderers(sc68pcm="/opt/sc68pcm")
    track = {"playback": "sc68", "subsong": 0, "duration": 52.0, "duration_known": 1, "format": "sc68"}
    plan = r.plan(track, "/music/x.sc68", "/music/x.wav")
    assert plan.tag == "sc68" and plan.producer == ["/opt/sc68pcm", "/music/x.sc68", "1", "52.00", "48000"]
