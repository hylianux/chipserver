# chipserver desktop

A desktop app (Tauri 2) that is mostly a window onto a chipserver, and can also run one itself for
music on this computer.

- **Launcher** (`ui/`): saved servers, "Open music on this computer", and "open the last server
  when the app starts". Server → Switch server… (Ctrl+Shift+S) comes back to it.
- **A server**: the window shows that server's own web player. Its pages get no access to the
  app; only the launcher may call the app's commands (`src-tauri/capabilities/default.json`).
- **This computer**: the app runs the bundled server (`src-tauri/resources/chipserver/`, made by
  `build-sidecar.sh` with PyInstaller) on 127.0.0.1, with its config and catalog in the app's data
  folder (`~/.local/share/io.github.hylianux.chipserver/` on Linux) and the same port each time.
  The first time, it asks you to create its admin account, like any new chipserver. Add folders under
  Admin → Music folders. It stops when the app quits.

## Packages (Linux)

| Distro | Package | Built |
|---|---|---|
| Debian 13 / Ubuntu 24.04+ | `chipserver_<ver>_amd64.deb` | in a Debian 13 container |
| Fedora | `chipserver-<ver>-1.x86_64.rpm` | in a Fedora container |
| Arch and derivatives | `chipserver-desktop-<ver>-1-x86_64.pkg.tar.zst` | `packaging/arch/PKGBUILD` with makepkg |
| anything else | `chipserver_<ver>_amd64.AppImage` | in the Debian 13 container, with libsidplayfp inside |

Each package is built on its own distro, because the bundled server and its helpers link against
that distro's libraries (Arch has libsidplayfp.so.7, Debian .so.6). The packages depend on the
distro's ffmpeg, libopenmpt, libgme, libxmp, libsidplayfp, fluidsynth and FluidR3 soundfont. On
Fedora, ffmpeg comes from `ffmpeg-free` or RPM Fusion; either will do. The AppImage brings its
own web view and libsidplayfp, but still needs ffmpeg, libopenmpt, libgme, libxmp and fluidsynth
from the system.

```sh
packaging/build-packages.sh                  # all of them, into dist/ (needs podman, and Arch for the Arch one)
packaging/build-packages.sh debian fedora    # just some
packaging/test-package.sh dist/<package> /some/music/folder   # install in a fresh container and check it plays
```

`test-package.sh` installs the package in a clean container of its distro, starts the app with
`--local` on a virtual display, scans the folder (mounted read-only) and streams SID, SC68, SAP,
XM and AHX tunes from it.

For the Arch package on its own: `cd packaging/arch && makepkg -si`. Use
`CHIPSERVER_REPO=git+file:///path/to/checkout` to build a local clone. Add `--nodeps` if Rust
comes from a user-local rustup that pacman doesn't know about.

## Building from source

Needs Rust (rustup), Node, uv, WebKitGTK 4.1 and the server's build deps (see `../deploy/README.md`).

```sh
npm install
npm run build        # bundles the server, then builds the packages for this machine under src-tauri/target/release/bundle/
npm run dev          # the app from source, with the launcher; set CHIPSERVER_BIN to use another server binary
```

`chipserver-desktop --local` opens the music on this computer straight away, and
`chipserver-desktop --server https://music.example.com/` opens that server, skipping the launcher.

To test without a window on your screen, run it on a virtual display:
`Xvfb :77 & DISPLAY=:77 GDK_BACKEND=x11 chipserver-desktop --local`, then use `xdotool` and
`import -window root shot.png` (ImageMagick) with `DISPLAY=:77` to drive it and take screenshots.

Windows and macOS builds would need those libraries bundled too; not done yet.
