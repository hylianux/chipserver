# UADE (vendored)
From https://gitlab.com/uade-music-player/uade at the commit in VERSION; UAE code GPL-2.0-or-later,
the sound core (amigasrc/score) LGPL-2.1-or-later, the Amiga players in players/ under their
authors' own terms (see COPYING and the player binaries), as UADE itself distributes them.
Removed: amigasrc/ except the prebuilt score (score.s is kept as score.asm, its source), songs/,
deb/, python/, contrib/ and release scripts. Built by ../Makefile into obj/uade with UADE's own
configure (no uade123, uadefs or uadesimple; no AVX2, so it runs on any x86-64).
