"""Which machine a tune was written for, and what its format is called.

A tune's system is the computer or console its format came from: ProTracker modules are
Amiga music, FastTracker 2 is a DOS tracker, .spc is a Super Nintendo sound chip dump. The
system is the Subsonic genre, so clients can browse "Amiga" or "SNES" too.
"""

from __future__ import annotations

AMIGA = "Amiga"
DOS = "PC (DOS)"
WINDOWS = "PC (Windows)"
ADLIB = "PC (AdLib FM)"
ST = "Atari ST"
ATARI8 = "Atari 8-bit"
C64 = "Commodore 64"
MIDI = "General MIDI"
RECORDING = "Recordings"
OTHER = "Other"

# format key (the detected format, else the file extension) -> (system, format name)
FORMATS: dict[str, tuple[str, str]] = {
    # Amiga trackers and players
    "mod": (AMIGA, "ProTracker module"),
    "stk": (AMIGA, "Ultimate Soundtracker"),
    "st26": (AMIGA, "Soundtracker 2.6"),
    "stp": (AMIGA, "Soundtracker Pro II"),
    "med": (AMIGA, "OctaMED"),
    "okt": (AMIGA, "Oktalyzer"),
    "sfx": (AMIGA, "SoundFX"),
    "dbm": (AMIGA, "DigiBooster Pro"),
    "digi": (AMIGA, "DIGI Booster"),
    "symmod": (AMIGA, "Symphonie"),
    "ahx": (AMIGA, "AHX"),
    "hvl": (AMIGA, "HivelyTracker"),
    "fc": (AMIGA, "Future Composer 1.4"),
    "fc13": (AMIGA, "Future Composer 1.3"),
    "fc14": (AMIGA, "Future Composer 1.4"),
    "smod": (AMIGA, "Future Composer 1.3"),
    "bp": (AMIGA, "SoundMon"),
    "bp3": (AMIGA, "SoundMon 2.2"),
    "dw": (AMIGA, "David Whittaker"),
    "mdat": (AMIGA, "TFMX"),
    "tfx": (AMIGA, "TFMX"),
    "hip": (AMIGA, "Jochen Hippel"),
    "hipc": (AMIGA, "Jochen Hippel COSO"),
    "jam": (AMIGA, "JamCracker"),
    "cust": (AMIGA, "Custom player"),
    "custom": (AMIGA, "Custom player"),
    "rh": (AMIGA, "Rob Hubbard"),
    "dm": (AMIGA, "Delta Music"),
    "dm2": (AMIGA, "Delta Music 2"),
    "aon": (AMIGA, "Art of Noise"),
    "fred": (AMIGA, "Fred Editor"),
    "smn": (AMIGA, "SoundMon"),
    "ice": (AMIGA, "Ice Tracker"),
    "oct": (AMIGA, "OctaMED"),
    # DOS trackers
    "s3m": (DOS, "Scream Tracker 3"),
    "stm": (DOS, "Scream Tracker 2"),
    "xm": (DOS, "FastTracker 2"),
    "it": (DOS, "Impulse Tracker"),
    "mtm": (DOS, "MultiTracker"),
    "669": (DOS, "Composer 669"),
    "far": (DOS, "Farandole Composer"),
    "ult": (DOS, "UltraTracker"),
    "dmf": (DOS, "X-Tracker"),
    "ptm": (DOS, "PolyTracker"),
    "mdl": (DOS, "DigiTrakker"),
    "amf": (DOS, "DSMI / Asylum"),
    "gdm": (DOS, "General DigiMusic"),
    "imf": (DOS, "Imago Orpheus"),
    "psm": (DOS, "Epic MegaGames MASI"),
    "j2b": (DOS, "Jazz Jackrabbit 2"),
    "dsm": (DOS, "DSIK"),
    "ams": (DOS, "Velvet Studio / Extreme's Tracker"),
    "plm": (DOS, "Disorder Tracker 2"),
    # Windows
    "mptm": (WINDOWS, "OpenMPT"),
    "mt2": (WINDOWS, "MadTracker 2"),
    "mo3": (WINDOWS, "MO3 (compressed module)"),
    "umx": (WINDOWS, "Unreal music"),
    "v2m": (WINDOWS, "Farbrausch V2"),
    # AdLib / OPL2 FM on the PC
    "c67": (ADLIB, "CDFM Composer 670"),
    "fmt": (ADLIB, "FM Tracker"),
    "hsc": (ADLIB, "HSC AdLib Composer"),
    "amd": (ADLIB, "AMUSIC AdLib Tracker"),
    "rad": (ADLIB, "Reality AdLib Tracker"),
    "d00": (ADLIB, "EdLib"),
    "a2m": (ADLIB, "AdLib Tracker 2"),
    "cmf": (ADLIB, "Creative Music File"),
    "dro": (ADLIB, "DOSBox OPL capture"),
    "laa": (ADLIB, "LucasArts AdLib"),
    "rol": (ADLIB, "AdLib Visual Composer"),
    "sa2": (ADLIB, "Surprise! AdLib Tracker 2"),
    "sat": (ADLIB, "Surprise! AdLib Tracker"),
    "xms": (ADLIB, "XMS-Tracker"),
    "ksm": (ADLIB, "Ken Silverman's music"),
    "lds": (ADLIB, "LOUDNESS Sound System"),
    "mtk": (ADLIB, "MPU-401 Trakker"),
    "raw": (ADLIB, "RdosPlay OPL capture"),
    "rix": (ADLIB, "Softstar RIX"),
    "got": (ADLIB, "God of Thunder"),
    # Atari
    "dtm": (ST, "Digital Tracker (Falcon)"),
    "tcb": (ST, "TCB Tracker"),
    "sc68": (ST, "SC68 (YM2149)"),
    "sndh": (ST, "SNDH (YM2149)"),
    "ym": (ST, "YM2149 register dump"),
    "sap": (ATARI8, "SAP (POKEY)"),
    "cmc": (ATARI8, "Chaos Music Composer"),
    "cm3": (ATARI8, "Chaos Music Composer 3/4"),
    "cmr": (ATARI8, "Chaos Music Composer (Rzog)"),
    "cms": (ATARI8, "Stereo Double CMC"),
    "dmc": (ATARI8, "DoublePlay CMC"),
    "dlt": (ATARI8, "Delta Music Composer"),
    "mpt": (ATARI8, "Music ProTracker"),
    "mpd": (ATARI8, "MPT DoublePlay"),
    "rmt": (ATARI8, "Raster Music Tracker"),
    "tmc": (ATARI8, "Theta Music Composer 1"),
    "tm8": (ATARI8, "Theta Music Composer 1"),
    "tm2": (ATARI8, "Theta Music Composer 2"),
    # Commodore
    "sid": (C64, "SID"),
    "psid": (C64, "SID"),
    "rsid": (C64, "SID"),
    # consoles and other computers (game-music-emu)
    "nsf": ("NES", "NSF"),
    "nsfe": ("NES", "NSFe"),
    "spc": ("SNES", "SPC700"),
    "gbs": ("Game Boy", "GBS"),
    "gym": ("Sega Mega Drive", "GYM"),
    "vgm": ("Sega Mega Drive", "VGM"),
    "vgz": ("Sega Mega Drive", "VGM (compressed)"),
    "hes": ("PC Engine", "HES"),
    "kss": ("MSX", "KSS"),
    "ay": ("ZX Spectrum", "AY"),
    # MIDI and plain audio
    "mid": (MIDI, "MIDI"),
    "midi": (MIDI, "MIDI"),
    "rmi": (MIDI, "RIFF MIDI"),
    "mp3": (RECORDING, "MP3"),
    "ogg": (RECORDING, "Ogg Vorbis"),
    "opus": (RECORDING, "Opus"),
    "flac": (RECORDING, "FLAC"),
    "wav": (RECORDING, "WAV"),
}


def format_key(ext: str | None, detected: str | None) -> str:
    """The detected format when a player recognised the file (a .mod that is really a
    Soundtracker module), else the extension."""
    ext = (ext or "").lower()
    det = (detected or "").lower()
    if det in FORMATS:
        return det
    return ext or det


# a format not in FORMATS takes its system from the player that read it
BY_DECODER = {"adplug": ADLIB, "asap": ATARI8, "uade": AMIGA, "v2m": WINDOWS, "sid": C64, "hvl": AMIGA,
              "sc68": ST, "midi": MIDI, "audio": RECORDING}


def system_of(key: str, decoder: str | None = None) -> str:
    if key in FORMATS:
        return FORMATS[key][0]
    return BY_DECODER.get(decoder or "", OTHER)


def format_name(key: str) -> str:
    return FORMATS.get(key, ("", key.upper()))[1] or key.upper()
