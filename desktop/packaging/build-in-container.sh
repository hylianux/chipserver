#!/bin/sh
# Runs inside the build container: unpack the source, build the server bundle and the app,
# and leave the package in /out. $1 is the Tauri bundle type (deb or rpm).
set -eu
mkdir -p /work && tar -xf /in/src.tar -C /work
cd /work/desktop
export UV_PYTHON_PREFERENCE=only-managed        # a Python with its shared library, for PyInstaller
npm ci --no-audit --no-fund
if [ "$1" = appimage ]; then
    export BUNDLE_SIDPLAYFP=1 APPIMAGE_EXTRACT_AND_RUN=1   # no FUSE in a container
fi
./build-sidecar.sh
npx tauri build --bundles "$1"
find src-tauri/target/release/bundle/"$1" -maxdepth 1 -type f -exec cp {} /out/ \;
