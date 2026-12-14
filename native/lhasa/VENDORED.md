# lhasa 0.6.0 (bundled, library only)

LHA/LZH archive reader by Simon Howard; `../depack.cpp` uses it to read the first file of an LHA
archive.

- Source: https://github.com/fragglet/lhasa, tag v0.6.0, commit 75ed83559f23e9538e0045c62f53f77ab03d03d6,
  fetched 2026-12-14.
- Licence: ISC (`COPYING.md`).
- Copied unmodified: `lib/` (C sources and headers, `lib/public/`), `COPYING.md`, `AUTHORS`,
  `README.md`. Left out: the `lha` command-line tool (`src/`), the build files, tests and docs.
- Built by `../Makefile` (target `depack`).
