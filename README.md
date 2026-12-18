# chiptune-server

A Subsonic/OpenSubsonic server for tracker modules and chiptunes. It indexes the original files
and renders audio on demand, so Feishin, SOFA King and other Subsonic clients can play them.

Status: milestones 1–5 done: scanner, catalog, Subsonic API, on-demand rendering with a disk
cache, native SID/NSF/SPC/MIDI playback, a web player at `/` (modules play in the browser with
libopenmpt's WebAssembly build) and a big-screen mode for TVs driven by a game controller. See [docs/design.md](docs/design.md); for Docker and bare-metal/LXC installs see [deploy/README.md](deploy/README.md).

## Run

Needs Python 3.11+, `uv`, ffmpeg (with libopenmpt), the libopenmpt and libgme shared libraries,
fluidsynth and a GM soundfont (MIDI), and a C/C++ compiler with libsidplayfp to build the SID and
AHX/HVL helpers (`make -C native`).

```sh
uv run chipserver serve       # that's all you need: then open http://<host>:4533 in a browser
```

The first time, the web player asks you to create the admin account. From the server's own
computer that's all; from another one it also asks for the setup code the server prints when it
starts, so nobody else on the network can claim a fresh server first. Then add music folders under
**Admin → Music folders** and change anything else under **Admin → Settings**: open mode,
streaming format and bitrate, recordings versus emulation, render limits, scan threads and single
sign-on. Settings take effect at once and are kept in `data/settings.json` (`$CHIPSERVER_DATA` moves
the data folder).

A config file is optional. If there is one (`chipserver.toml`, or `-c`/`$CHIPSERVER_CONFIG`),
whatever it sets wins and shows as "set in the config file" in Settings; see
`chipserver.example.toml`. The command line has the rest:

```sh
uv run chipserver scan        # read new/changed files (sources are read-only), build tracks
uv run chipserver classify    # rebuild artists/albums/titles only, no file reads
uv run chipserver stats
uv run chipserver sampler     # a "Format sampler" playlist: one track per file extension
uv run chipserver serve       # Subsonic API on port 4533
uv run pytest
```

Then add `http://<host>:4533` as a server in Feishin or SOFA King, with your user name and an
app password from your Account page.

In **Admin → Music folders** you pick folders on the server, choose their kind and scan them (with
progress). Those folders are kept in `data/sources.json`; the
config's `[[source]]` blocks still work and show up there too, marked "config file". The web
player browses by **Tunes** (every title, with sorting and filters) and **Folders** (the folders
as they are on disk), besides artists and albums, and each tune can be downloaded as its original
file or rendered to Opus, MP3, FLAC or WAV.

## Third-party code in this repository

Bundled unmodified (or trimmed, as each `VENDORED.md` says), each with its licence and the exact
source and version:

| where | what | licence |
|---|---|---|
| `native/sc68/` | sc68 3.0.0 (libsc68, file68, unice68) by Benjamin Gerard and contributors, r713; used by `native/sc68pcm` | GPL-3.0-or-later (so `sc68pcm` is GPL-3 too; the server runs it as a separate program) |
| `native/ancient/` | ancient 2.3.0 by Teemu Suutari, decompressors for Amiga and other packers (XPK, PowerPacker, …); used by `native/depack` | BSD-2-Clause (its bzip2 part: `LICENSE.bzip2`) |
| `native/lhasa/` | lhasa 0.6.0 by Simon Howard, LHA/LZH archive reader (library only); used by `native/depack` | ISC |
| `native/hivelytracker/` | HivelyTracker replayer by Pete Gordon; used by `native/hvlpcm` | BSD-3-Clause |
| `native/adplug/`, `native/libbinio/` | AdPlug and libbinio by Simon Peter and contributors, AdLib / OPL FM players with the Nuked OPL3 emulator; used by `native/adlibpcm` | LGPL-2.1-or-later |
| `native/asap/` | ASAP 8.0.1 by Piotr Fusik, Atari 8-bit POKEY music player; used by `native/asappcm` | GPL-2.0-or-later |
| `native/v2redux/` | V2 Redux, a portable port of Farbrausch's V2 synthesizer (by Tammo "kb" Hinrichs); used by `native/v2mpcm` | CC0-1.0 |
| `native/uade/`, `native/bencodetools/`, `native/libzakalwe/` | UADE 3 by Heikki Orsila and contributors, which runs Amiga replayers in an emulated Amiga, with its two small libraries; used by `native/uadepcm` and `native/uadecore` | UADE GPL-2.0-or-later (sound core LGPL-2.1+; the Amiga players under their authors' terms); the libraries BSD-2-Clause |
| `src/chipserver/web/vendor/libopenmpt/` | libopenmpt 0.8.10 WebAssembly build by the OpenMPT developers; used by the web player | BSD-3-Clause (bundled parts: see its `licenses/`) |

At run time the server also uses system libraries it doesn't bundle: libopenmpt, libgme, libxmp,
libsidplayfp, FluidSynth with the FluidR3 GM soundfont, and ffmpeg.

## Users, rights and sign-in

- The first admin is made in the web player the first time it's opened (see above). Admins add
  everyone else on **Admin → Users**, with rights: download original files, download rendered
  audio, make public playlists, and admin (folders, scans, users, settings). Config-file
  `[[user]]` blocks and `CHIPSERVER_USER`/`CHIPSERVER_PASSWORD` still work, e.g. for Docker.
- **Admin → Settings → Single sign-on** (or `[sso]` in the config) lets people sign in through
  authentik or any OpenID Connect provider; an account is made on first sign-in, and an admin
  group can decide who's an admin. The page shows the redirect URI to give the provider.
- Each user can make **app passwords** on their Account page for Subsonic apps (Feishin, SOFA King,
  Tempus…), which can't do SSO. Apps signed in with one are read-only: browse, play, download as far
  as the user may, count plays; no playlist, star or admin changes.

## Licence

Copyright (C) 2026 hylianux

This program is free software: you can redistribute it and/or modify it under the terms of the GNU
General Public License as published by the Free Software Foundation, either version 3 of the
License, or (at your option) any later version.

This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without
even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU
General Public License for more details. The full text is in [LICENSE](LICENSE).

The bundled third-party code listed above keeps its own licence; all of it is compatible with
GPL-3.0-or-later.

