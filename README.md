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
cp chipserver.example.toml chipserver.toml   # edit the source paths
uv run chipserver scan        # read new/changed files (sources are read-only), build tracks
uv run chipserver classify    # rebuild artists/albums/titles only, no file reads
uv run chipserver stats
uv run chipserver sampler     # a "Format sampler" playlist: one track per file extension
uv run chipserver serve       # Subsonic API on port 4533
uv run pytest
```

Then add `http://<host>:4533` as a server in Feishin or SOFA King, with a user from the
config's `[[user]]` section.
