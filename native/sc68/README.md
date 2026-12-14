# sc68 3.0.0 (libsc68, file68, unice68)

The SC68 player library by Benjamin Gerard and contributors, used by `../sc68pcm.c` to play
Atari ST (YM-2149) and Amiga (Paula) music in SC68 files.

- Source: the official sc68 Subversion repository, https://svn.code.sf.net/p/sc68/code/,
  revision 713, fetched 2026-12-14 (folders `libsc68/`, `file68/`, `unice68/`, plus `COPYING` and
  `AUTHORS` from the top level).
- Licence: **GPL-3.0-or-later** (COPYING). `sc68pcm`, which links this code, is therefore also
  GPL-3. The chipserver server only runs `sc68pcm` as a separate program and reads its output.
- Files are unmodified, with these omissions: the autotools files (`Makefile.am`,
  `configure.ac`, …), `libsc68/dial68/winui/` (Windows dialogs), `file68/data68/` (the replay
  binaries in it are already embedded in `file68/src/replay.inc.h`).

## What `generated/` holds

sc68's configure step normally produces these; they were made by hand for this build:

- `generated/config.h`: feature macros for Linux/glibc (written for chipserver).
- `generated/sc68/file68_features.h`: `file68/sc68/file68_features.h.in` with
  `FILE68_UNICE68` and `FILE68_Z` enabled (ICE! depacking, gzip), curl and libao off.
- `generated/asm/version.s`: `libsc68/asm/version.s.in` filled in for version 3.0.0, tweak 713.
- `generated/sc68/trap68.h`: the Atari ST trap emulation routine. Built from
  `libsc68/asm/trapfunc.s` (with `generated/asm/version.s`) by sc68's own assembler `as68`
  (same revision, built with `cc -std=gnu99`), output 630 bytes, written as decimal bytes,
  one per line, as sc68's Makefile does with `hexdump`.

## Building

`make` here builds `libsc68.a` with a plain Makefile (the source lists mirror sc68's
Makefile.am files). Needs a C compiler and zlib's headers. `make -C .. sc68pcm` builds the helper.
