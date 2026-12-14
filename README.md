# chiptune-server

A Subsonic/OpenSubsonic server for tracker modules and chiptunes. It indexes the original files
and renders audio on demand, so Feishin, SOFA King and other Subsonic clients can play them.

Status: milestone 2 (scanner, catalog and the Subsonic API with streaming). See [docs/design.md](docs/design.md); for Docker and bare-metal/LXC installs see [deploy/README.md](deploy/README.md).

## Run

Needs Python 3.12+, `uv`, ffmpeg (with libopenmpt), and the libopenmpt and libgme shared libraries.

```sh
cp chipserver.example.toml chipserver.toml   # edit the source paths
uv run chipserver scan        # read new/changed files (sources are read-only), build tracks
uv run chipserver classify    # rebuild artists/albums/titles only, no file reads
uv run chipserver stats
uv run chipserver serve       # Subsonic API on port 4533
uv run pytest
```

Then add `http://<host>:4533` as a server in Feishin or SOFA King, with a user from the
config's `[[user]]` section.
