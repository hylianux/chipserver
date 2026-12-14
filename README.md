# chiptune-server

A Subsonic/OpenSubsonic server for tracker modules and chiptunes. It indexes the original files
and renders audio on demand, so Feishin, SOFA King and other Subsonic clients can play them.

Status: milestone 1 (scanner and catalog). See [docs/design.md](docs/design.md); for Docker and bare-metal/LXC installs see [deploy/README.md](deploy/README.md).

## Run

Needs Python 3.12+, `uv`, ffmpeg (with libopenmpt), and the libopenmpt and libgme shared libraries.

```sh
cp chipserver.example.toml chipserver.toml   # edit the source paths
uv run chipserver scan        # read new/changed files (sources are read-only), build tracks
uv run chipserver classify    # rebuild artists/albums/titles only, no file reads
uv run chipserver stats
uv run pytest
```
