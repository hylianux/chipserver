#!/bin/sh
# Bare-metal / LXC install for Debian 13+ or Ubuntu 24.04+. Run as root from a checkout:
#   sudo ./deploy/install.sh            install or upgrade (keeps config and catalog)
#   sudo ./deploy/install.sh --no-apt   skip package installation
#
# Layout: code in /opt/chipserver, config /etc/chipserver/chipserver.toml,
# catalog and cache /var/lib/chipserver, service user "chipserver".
set -eu

PREFIX=/opt/chipserver
CONF_DIR=/etc/chipserver
DATA_DIR=/var/lib/chipserver
SRC=$(cd "$(dirname "$0")/.." && pwd)

[ "$(id -u)" = 0 ] || { echo "run as root (sudo $0)" >&2; exit 1; }

if [ "${1:-}" != "--no-apt" ]; then
  apt-get update
  # libopenmpt's package name differs by release (libopenmpt0t64 on Debian 13 / Ubuntu 24.04+).
  OPENMPT=$(apt-cache show libopenmpt0t64 >/dev/null 2>&1 && echo libopenmpt0t64 || echo libopenmpt0)
  apt-get install -y --no-install-recommends python3 python3-venv ffmpeg "$OPENMPT" libgme0 libxmp4 \
    fluidsynth fluid-soundfont-gm g++ make pkg-config libsidplayfp-dev zlib1g-dev
fi

# native helpers: sidpcm (SID; needs g++ and libsidplayfp-dev, installed above), hvlpcm
# (AHX/HVL; plain C, replayer bundled), sc68pcm (SC68; libsc68 bundled, needs zlib1g-dev) and
# depack (Amiga-packed and LHA-archived modules; ancient and lhasa bundled, needs a C++17 g++)
if make -C "$SRC/native" sidpcm >/dev/null; then
  install -m 0755 "$SRC/native/sidpcm" /usr/local/bin/sidpcm
else
  echo "warning: could not build native/sidpcm; SID tunes will play only from recordings" >&2
fi
if make -C "$SRC/native" hvlpcm >/dev/null; then
  install -m 0755 "$SRC/native/hvlpcm" /usr/local/bin/hvlpcm
else
  echo "warning: could not build native/hvlpcm; AHX/HVL tunes will stay hidden" >&2
fi
if make -C "$SRC/native" sc68pcm >/dev/null; then
  install -m 0755 "$SRC/native/sc68pcm" /usr/local/bin/sc68pcm
else
  echo "warning: could not build native/sc68pcm; SC68 tunes will play only from recordings" >&2
fi
if make -C "$SRC/native" -j"$(nproc)" depack >/dev/null; then
  install -m 0755 "$SRC/native/depack" /usr/local/bin/depack
else
  echo "warning: could not build native/depack; XPK- and LHA-packed modules will stay hidden" >&2
fi
# adlibpcm (AdLib FM; AdPlug bundled), asappcm (Atari 8-bit; ASAP bundled), v2mpcm (Farbrausch V2;
# V2 Redux bundled) and uadepcm + uadecore + UADE's data (Amiga replayers; UADE bundled)
for h in adlibpcm asappcm v2mpcm; do
  if make -C "$SRC/native" -j"$(nproc)" "$h" >/dev/null; then
    install -m 0755 "$SRC/native/$h" "/usr/local/bin/$h"
  else
    echo "warning: could not build native/$h; its formats will stay unreadable" >&2
  fi
done
if make -C "$SRC/native" -j"$(nproc)" uadepcm uadecore uade-data/.built >/dev/null; then
  install -m 0755 "$SRC/native/uadepcm" "$SRC/native/uadecore" /usr/local/bin/
  rm -rf /usr/local/share/chipserver/uade && mkdir -p /usr/local/share/chipserver
  cp -r "$SRC/native/uade-data" /usr/local/share/chipserver/uade
else
  echo "warning: could not build native/uadepcm; Amiga formats like SoundMon will stay unreadable" >&2
fi

python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' \
  || { echo "needs Python 3.11 or newer" >&2; exit 1; }

id chipserver >/dev/null 2>&1 || useradd --system --home-dir "$DATA_DIR" --shell /usr/sbin/nologin chipserver
install -d -o chipserver -g chipserver -m 0750 "$DATA_DIR"
install -d -m 0755 "$CONF_DIR"

# Fresh venv each time, so upgrades never mix old and new files.
rm -rf "$PREFIX/venv"
install -d -m 0755 "$PREFIX"
python3 -m venv "$PREFIX/venv"
"$PREFIX/venv/bin/pip" install --quiet --no-cache-dir "$SRC"
ln -sf "$PREFIX/venv/bin/chipserver" /usr/local/bin/chipserver

if [ ! -f "$CONF_DIR/chipserver.toml" ]; then
  sed "s|^data_dir = .*|data_dir = \"$DATA_DIR\"|" "$SRC/chipserver.example.toml" > "$CONF_DIR/chipserver.toml"
  echo "wrote $CONF_DIR/chipserver.toml: edit the source paths, then run: systemctl start chipserver-scan"
fi

if [ ! -d /run/systemd/system ]; then
  echo "installed (no systemd here: run 'chipserver scan' yourself)."
  exit 0
fi
install -m 0644 "$SRC"/deploy/systemd/chipserver.service \
                "$SRC"/deploy/systemd/chipserver-scan.service \
                "$SRC"/deploy/systemd/chipserver-scan.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable chipserver-scan.timer >/dev/null
systemctl start chipserver-scan.timer
echo "installed. After the first scan: systemctl enable --now chipserver  (port 4533)."
echo "Nightly rescans: chipserver-scan.timer. After an upgrade: systemctl restart chipserver"
