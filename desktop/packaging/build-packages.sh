#!/bin/sh
# Builds the desktop app's Linux packages, each on its own distro so the bundled server and
# helpers link against that distro's libraries:
#   debian  .deb, in a Debian 13 container (podman)
#   fedora  .rpm, in a Fedora container (podman)
#   arch    .pkg.tar.zst, with makepkg on this machine (must be Arch or an Arch derivative)
#   appimage  any distro; built in the Debian 13 container (older glibc), with libsidplayfp inside
# Usage: packaging/build-packages.sh [debian] [fedora] [arch] [appimage]   (default: all)
# MAKEPKG_ARGS adds makepkg options (e.g. --nodeps when Rust comes from a user-local rustup).
# Packages land in desktop/dist/. Builds the committed tree (HEAD) plus uncommitted changes to
# tracked files.
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
root=$(dirname "$here")
dist="$here/dist"
mkdir -p "$dist" "$here/build"
targets=${*:-debian fedora arch appimage}

srctar() {
    # tracked and new files, not ignored ones (no host-built helpers or node_modules)
    (cd "$root" && git ls-files -z -co --exclude-standard | tar --null -T - -cf "$here/build/src.tar")
}

container() {   # distro bundle-type
    srctar
    podman build -t "chipserver-desktop-build:$1" -f "$here/packaging/Containerfile.$1" "$here/packaging"
    podman volume create --ignore "chipserver-cargo-$1" >/dev/null
    podman run --rm \
        -v "$here/build/src.tar:/in/src.tar:ro,z" \
        -v "$here/packaging/build-in-container.sh:/build.sh:ro,z" \
        -v "$dist:/out:z" \
        -v "chipserver-cargo-$1:/opt/cargo/registry" \
        "chipserver-desktop-build:$1" sh /build.sh "$2"
}

for t in $targets; do
    echo "=== $t"
    case $t in
        debian) container debian deb ;;
        fedora) container fedora rpm ;;
        arch)
            (cd "$here/packaging/arch" && CHIPSERVER_REPO="git+file://$root" makepkg -f --cleanbuild ${MAKEPKG_ARGS:-})
            mv "$here"/packaging/arch/*.pkg.tar.zst "$dist/" ;;
        appimage) container debian appimage ;;
        *) echo "unknown target: $t" >&2; exit 2 ;;
    esac
done
ls -la "$dist"
