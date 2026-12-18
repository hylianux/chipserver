"""The native player helpers that share one interface (native/*pcm):

    <helper> --info <file>                    one line of JSON: format, title, author, subsongs,
                                              lengths (seconds per subsong; null = loops)
    <helper> <file> <subsong> <seconds> [rate] s16le stereo on stdout, subsong counted from 0

Each one plays a family of formats the libraries don't: AdLib FM music (AdPlug), Atari 8-bit
POKEY music (ASAP), Farbrausch V2 (V2 Redux) and Amiga formats with their original replay
code (UADE).
"""

from __future__ import annotations

from dataclasses import dataclass

# bump when a helper is added or learns formats: the server then reads the files it couldn't
# read before again, once, on start
VERSION = "1"


@dataclass(frozen=True)
class Helper:
    decoder: str            # files.decoder and tracks.playback
    tool: str               # program name (native/, next to the bundled server, or on PATH)
    label: str              # for people: "AdLib FM (AdPlug)"
    rate: int | None        # fixed output rate; None = takes the rate as its 4th argument
    first: frozenset[str]   # extensions tried with this helper before the libraries
    fallback: bool          # tried on any file nothing else could read


HELPERS = [
    Helper("adplug", "adlibpcm", "AdLib FM (AdPlug)", None,
           frozenset("a2m a2t adl amd bam bmf cff cmf d00 dfm dmo dro dtl got hsc hsp hsq jbm ksm laa lds "
                     "mad mdi mkj msc mtk mtr rac rad raw rix rol sa2 sat sci sdb sng sop sqx sx xad xms "
                     "xsm agd ha2 vgm2".split()) - {"dtm", "imf", "s3m", "mid"},
           True),
    Helper("asap", "asappcm", "Atari 8-bit POKEY (ASAP)", 44100,
           frozenset("cmc cm3 cmr cms dmc dlt mpt mpd rmt tmc tm8 tm2".split()), False),
    Helper("v2m", "v2mpcm", "Farbrausch V2 (V2 Redux)", 44100, frozenset({"v2m"}), False),
    Helper("uade", "uadepcm", "Amiga replayers (UADE)", None,
           frozenset("bp bp3 sndmon fc3 fc4 dw tfx mdat tfmx hip hipc hip7 jam jc jpo jpold mc mcr "
                     "mco cust custom smus dm dm2 dlm1 dlm2 dmu dmu2 rh rho sas ss sb sc sct sjs "
                     "aam abk ash aon aon4 aon8 bd bds bfc bsi bss cin cm core dh dl dln dmu dns "
                     "dsc dsr dss dz ea emod ems fp fred gmc gray hd hot ims is is20 jmf jt kh kim "
                     "kris lme ma mfp mii mk2 mkii ml mm4 mm8 mmd0 mmd1 mmd2 mmd3 mok mon mso mtp2 "
                     "mug mug2 ntp np np1 np2 np3 nru one osp pap pat pha pn pp21 pp30 ps psa psf "
                     "pt pvp puma qc qpa qts rk rkb s7g sa sas scn scr sfx20 sg smn snk sng soc "
                     "sog spl sun syn tcb tf tfe thm thx tiny tits tme tpu trc tro tronic tw ufo "
                     "vss wb ym2 zen".split()) - {"sfx", "pt", "ims", "ntp", "tcb", "mmd0", "mmd1", "mmd2", "mmd3"},
           True),
]
BY_DECODER = {h.decoder: h for h in HELPERS}
# also sorted by: "sap" goes to libgme first and ASAP when libgme can't (digitized tunes)
SECOND = {"sap": "asap"}
