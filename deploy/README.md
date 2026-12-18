# Deploying chiptune-server

Two ways, same code: a Docker container, or a bare-metal install (a VM or Proxmox LXC).
Both target Debian 13 packages: ffmpeg with libopenmpt, libopenmpt 0.7, libgme, libsidplayfp
2.x (the small `sidpcm` helper is compiled against it), fluidsynth with the FluidR3 GM soundfont.
`hvlpcm` (AHX/HVL) is built from the bundled HivelyTracker replayer and needs only a C compiler;
`sc68pcm` (SC68) from the bundled libsc68 (GPL-3), which also needs zlib's headers;
`depack` (Amiga-packed and LHA-archived modules) from the bundled ancient and lhasa, with a C++17
compiler. `adlibpcm` (AdLib FM), `asappcm` (Atari 8-bit), `v2mpcm` (Farbrausch V2) and `uadepcm`
with `uadecore` and UADE's data (Amiga replayers) come from bundled code too and need only g++,
make and bash. Unwrapped copies are kept in `data/unwrapped/` (a few MB). A server with new
players reads the files it couldn't read before again by itself, once, when it starts.
After upgrading from a version without them, run `chipserver scan --ext ahx,hvl,sc68` once so the
scanner rereads those files, and `chipserver scan --failed` once to pick up wrapped modules.

The music folders are always mounted or bound **read-only**; the server writes only its catalog
and render cache (`/data` in Docker, `/var/lib/chipserver` bare-metal).

> Status: all five milestones. The Subsonic API, the render cache, native SID / gme / MIDI
> playback and the web player (open the server's address in a browser; "Big screen" or a game
> controller for TV use) work.

## Docker

```sh
cd deploy/docker
cp .env.example .env            # set the three host folders, port, uid/gid
docker compose build
docker compose run --rm chipserver scan     # first scan; later ones only read changed files
docker compose run --rm chipserver sampler  # optional: a "Format sampler" playlist to test every format
docker compose up -d                        # serve on port 4533
docker compose logs chipserver | grep "setup code"   # then open http://<host>:4533 and create the admin
```

- `chipserver.toml` next to `compose.yaml` is the in-container config; source paths there are
  the mount points (`/music/...`), not host paths. Instead of `[[source]]` blocks you can mount
  the music and add the folders in the web player (Library, as an admin); its folder picker
  starts at `/music`.
- The uid/gid in `.env` must be able to read the music folders.
- Rescans: run `docker compose run --rm chipserver scan` from host cron, e.g. nightly.
- Podman works the same (`podman compose`, or `podman run` with the same mounts; rootless needs
  `--userns=keep-id`).

## Bare metal / LXC

On Debian 13+ or Ubuntu 24.04+, from a checkout of this repo:

```sh
sudo ./deploy/install.sh          # installs packages, /opt/chipserver, user "chipserver"
sudoedit /etc/chipserver/chipserver.toml      # set the source paths
sudo systemctl start chipserver-scan          # first scan (journalctl -fu chipserver-scan)
sudo -u chipserver CHIPSERVER_CONFIG=/etc/chipserver/chipserver.toml chipserver sampler   # optional
sudo systemctl enable --now chipserver        # the server, port 4533
journalctl -u chipserver | grep "setup code"  # then open http://<host>:4533 and create the admin
```

The first visit to the web player asks for the admin's user name and password, plus that setup
code when you're not on the server itself.

- Upgrade: `git pull && sudo ./deploy/install.sh`. Config and catalog are kept.
- `chipserver-scan.timer` rescans nightly at about 04:30.
- The services run sandboxed: the whole filesystem is read-only to them except
  `/var/lib/chipserver`.

### Proxmox LXC notes

- Template: Debian 13 (unprivileged is fine).
- Give the container the music read-only with a bind mount, e.g. in
  `/etc/pve/lxc/<id>.conf`: `mp0: /zfs-main/files/Media/Music,mp=/music,ro=1`
  and point the config's source paths at `/music/...`.
- In an unprivileged container, host uids are shifted by 100000, so the files must be
  world-readable (or the uid mapped) for the `chipserver` user to read them.
- Scanning next to the ZFS pool is much faster than the 33 minutes it takes over NFS.

## Disk use

The render cache keeps finished renders (Opus about 1.4 MB a minute) up to `[render]
cache_max_mb` (5 GB by default), dropping the least recently played first.

## Known differences from a newer libopenmpt

Debian's libopenmpt 0.7 can't load Future Composer (fc13/fc14) files, which 0.8 can. On Debian
those 20 keygen tunes play from their Winamp renders instead. Building libopenmpt 0.8 into the
image is an option if more of these turn up.
