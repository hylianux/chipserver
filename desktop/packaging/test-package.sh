#!/bin/sh
# Installs a built package in a fresh container of its distro and checks it end to end: the app
# starts on a virtual display with --local, its bundled server scans a folder (mounted read-only)
# and streams SID, SC68, GME and module tunes.
# Usage: packaging/test-package.sh dist/<package> /path/to/a/music/folder
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
pkg=$(realpath "$1"); music=$(realpath "$2")
case $pkg in
    *.deb) image=debian:trixie
           install="apt-get update -qq && apt-get install -y -qq /pkg/$(basename "$pkg") xvfb curl ffmpeg >/dev/null" ;;
    *.rpm) image=fedora:latest
           install="dnf install -y -q /pkg/$(basename "$pkg") xorg-x11-server-Xvfb curl" ;;
    *.pkg.tar.zst) image=archlinux:latest
           install="pacman -Syu --noconfirm --needed xorg-server-xvfb curl >/dev/null && pacman -U --noconfirm /pkg/$(basename "$pkg") >/dev/null" ;;
    *.AppImage) image=archlinux:latest       # a different distro from the one it was built on, without libsidplayfp
           install="pacman -Syu --noconfirm --needed xorg-server-xvfb curl ffmpeg libopenmpt libgme libxmp fluidsynth soundfont-fluid >/dev/null && ln -s /pkg/$(basename "$pkg") /usr/local/bin/chipserver-desktop && export APPIMAGE_EXTRACT_AND_RUN=1" ;;
    *) echo "unknown package type: $pkg" >&2; exit 2 ;;
esac
podman run --rm -v "$(dirname "$pkg"):/pkg:ro,z" -v "$music:/music:ro" \
    -v "$here/packaging/test-in-container.sh:/test.sh:ro,z" "$image" sh -c "$install && sh /test.sh"
