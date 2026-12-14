# ancient 2.3.0 (bundled)

Decompression library for Amiga and other packers by Teemu Suutari; `../depack.cpp` uses it for
XPK (NUKE, DUKE, SQSH, …), PowerPacker, MMCMP and friends.

- Source: https://github.com/temisu/ancient, tag v2.3.0, commit 91107f2470c5ad437e5ca11a09460382d3d85178,
  fetched 2026-12-14.
- Licence: BSD-2-Clause (`LICENSE`); the bzip2 decoder's notice is in `LICENSE.bzip2`.
- Copied unmodified: `api/`, `src/*.cpp|hpp`, `src/common/`, `LICENSE`, `LICENSE.bzip2`, `README.md`.
  Left out: the build files, the CLI (`main.cpp`), `src/attic/`, tests, fuzzing, `extra/`.
- Built by `../Makefile` (target `depack`).
