"""Why a file couldn't be read: the scanner keeps each player's error (files.error); this turns
that, the extension and a look at the file's first bytes into a reason a person can act on."""

from __future__ import annotations

import os

from . import tools
from .decoders.gme import EXTENSIONS as GME_EXTS
from .unwrap import MUSIC_EXTS

ADLIB = {"hsc", "amd", "rad", "d00", "a2m", "a2t", "cmf", "ksm", "sat", "sa2", "imf", "wlf", "dro", "laa",
         "mtk", "bam", "cff", "dtm", "rol", "lds", "mad", "msc", "rix", "xad", "xms", "adl", "jbm", "got",
         "hsq", "sqx", "sdb", "agd", "ha2", "s3m-adlib", "m", "edl", "bmf", "fmc", "mkj", "dfm"}
# Amiga formats neither libopenmpt nor libxmp plays (UADE does): extension -> name
AMIGA = {"bp": "SoundMon", "bp3": "SoundMon 3", "bss": "BeathovenSynthesizer", "dw": "David Whittaker",
         "fc": "Future Composer", "fc13": "Future Composer 1.3", "fc14": "Future Composer 1.4", "hip": "Hippel",
         "jam": "JamCracker", "mdat": "TFMX", "tfx": "TFMX", "rh": "Rob Hubbard", "sm": "SoundMon",
         "dm": "Delta Music", "dm2": "Delta Music 2", "sa": "Sonic Arranger", "ss": "SpeedySystem"}
# reason key -> (headline, explanation)
# format families with their own player: key -> (helper program, headline, what it is)
PLAYERS = {
    "v2": ("v2mpcm", "Farbrausch V2 synth music",
           "V2 is the software synthesizer from farbrausch demos and many keygens."),
    "adlib": ("adlibpcm", "AdLib FM music", "Written for the AdLib / Sound Blaster FM chip (OPL2/OPL3)."),
    "amiga": ("uadepcm", "Amiga music for the original replayers",
              "An Amiga format only its own replay code plays; chipserver runs it in UADE's emulated Amiga."),
    "sap-digi": ("asappcm", "Atari SAP tune with digitized samples",
                 "This SAP tune plays sampled sound (“Digimusic”), which needs the ASAP player."),
}
REASONS = {
    "empty": ("Empty file", "The file has no data in it."),
    "zeros": ("Only zero bytes", "The file is all zeros: probably an incomplete download or copy."),
    "not-music": ("Not music", "The file is a different kind of file with a music file's name."),
    "unreadable": ("Couldn't open the file", "The file couldn't be read from the disk (see the message)."),
    "damaged": ("Damaged or unusual file",
                "chipserver knows this format, but every player that handles it refused this file: it may "
                "be cut short, damaged, or an unusual variant."),
    "unknown": ("Format chipserver doesn't know",
                "None of chipserver's players recognised this file."),
}
SIGNATURES = [
    (b"MZ", "a Windows or DOS program"), (b"PK\x03\x04", "a ZIP archive"), (b"Rar!", "a RAR archive"),
    (b"7z\xbc\xaf\x27\x1c", "a 7-Zip archive"), (b"\x1f\x8b", "a gzip file"), (b"%PDF", "a PDF document"),
    (b"<!DOCTYPE", "a web page"), (b"<html", "a web page"), (b"<HTML", "a web page"), (b"\x89PNG", "a PNG picture"),
    (b"\xff\xd8\xff", "a JPEG picture"), (b"GIF8", "a GIF picture"), (b"\x7fELF", "a Linux program"),
    (b"ID3", "an MP3 recording"), (b"OggS", "an Ogg recording"), (b"fLaC", "a FLAC recording"),
]


def sniff(path: str, size: int | None = None) -> str | None:
    """What the file's first bytes say it really is, if they say anything."""
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
    except OSError:
        return None
    if not head:
        return "empty"
    if not head.strip(b"\0"):
        return "zeros"
    for magic, what in SIGNATURES:
        if head.startswith(magic):
            return what
    if head.startswith(b"RIFF") and head[8:12] == b"WAVE":
        return "a WAV recording"
    return None


def explain(ext: str, error: str | None, size: int, path: str | None = None, look: bool = False) -> dict:
    """{key, headline, explanation, message, inside}. look: read the file's first bytes too."""
    error = error or ""
    inside = sniff(path, size) if look and path else None
    if size == 0 or inside == "empty":
        key = "empty"
    elif inside == "zeros":
        key = "zeros"
    elif error.startswith(("OSError", "PermissionError", "FileNotFoundError", "IsADirectoryError")):
        key = "unreadable"
    elif inside:
        key = "not-music"
    elif ext == "v2m":
        key = "v2"
    elif ext in ADLIB:
        key = "adlib"
    elif ext in AMIGA:
        key = "amiga"
    elif ext == "sap" and "Digimusic" in error:
        key = "sap-digi"
    elif ext in MUSIC_EXTS or ext in GME_EXTS:
        key = "damaged"
    else:
        key = "unknown"
    if key in PLAYERS:
        tool, headline, what = PLAYERS[key]
        if key == "amiga":
            what = f"{AMIGA[ext]} is an Amiga format only its own replay code plays (in UADE's emulated Amiga)."
        if tools.find(tool):
            why = (f"{what} chipserver's player for these ({tool}) couldn't read this one: it may be cut "
                   "short, damaged, or an unusual variant.")
        else:
            why = f"{what} This install is missing the player for these ({tool}); build it in native/."
    else:
        headline, why = REASONS[key]
    if key == "not-music":
        why = f"It's really {inside}, not a .{ext} file."
    return {"key": key, "headline": headline, "explanation": why, "message": error, "inside": inside}


def safe_path(root: str, relpath: str) -> str | None:
    """root/relpath, if it stays inside root."""
    root = os.path.realpath(root)
    p = os.path.realpath(os.path.join(root, relpath))
    return p if p == root or p.startswith(root + os.sep) else None
