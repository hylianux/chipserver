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
  It runs in open mode (no sign-in), so anyone on this computer can use it. Add folders under
  Admin → Music folders. It stops when the app quits.

## Build (Linux)

Needs Rust (rustup), Node, uv, WebKitGTK 4.1 and the server's build deps (see `../deploy/README.md`).

```sh
npm install
npm run build        # bundles the server, then builds the .deb and AppImage under src-tauri/target/release/bundle/
npm run dev          # the app from source, with the launcher; set CHIPSERVER_BIN to use another server binary
```

`chipserver-desktop --local` opens the music on this computer straight away, and
`chipserver-desktop --server https://music.example.com/` opens that server, skipping the launcher.

To test without a window on your screen, run it on a virtual display:
`Xvfb :77 & DISPLAY=:77 GDK_BACKEND=x11 chipserver-desktop --local`, then use `xdotool` and
`import -window root shot.png` (ImageMagick) with `DISPLAY=:77` to drive it and take screenshots.

The bundled server uses the system's ffmpeg, libopenmpt, libgme, libxmp, libsidplayfp and
fluidsynth (the .deb depends on them). Windows and macOS builds need those libraries bundled too;
not done yet.
