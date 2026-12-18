#!/bin/sh
# Builds the server the desktop app runs for local music: a PyInstaller bundle of chipserver plus
# its native helpers, in src-tauri/resources/chipserver/. Needs uv and the helpers' build deps
# (see deploy/README.md). The runtime libraries (ffmpeg, libopenmpt, libgme, libxmp, libsidplayfp,
# fluidsynth) come from the system, as listed in the .deb's dependencies.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
root=$(dirname "$here")
out="$here/src-tauri/resources/chipserver"
work="$here/build/sidecar"

make -C "$root/native" -j"$(nproc)" all
rm -rf "$out" "$work"
mkdir -p "$work"
cd "$root"
uv run --with pyinstaller pyinstaller --noconfirm --clean --onedir --name chipserver \
  --distpath "$work/dist" --workpath "$work/build" --specpath "$work" \
  --collect-data chipserver --collect-submodules chipserver --collect-submodules uvicorn \
  "$here/sidecar/entry.py"
mkdir -p "$(dirname "$out")"
mv "$work/dist/chipserver" "$out"
for h in sidpcm hvlpcm sc68pcm depack adlibpcm asappcm v2mpcm uadepcm uadecore; do cp "$root/native/$h" "$out/"; done
cp -r "$root/native/uade-data" "$out/uade-data" && rm -f "$out/uade-data/.built"
# BUNDLE_SIDPLAYFP=1 (the AppImage): ship libsidplayfp with sidpcm, since its soname differs
# between distros (the other libraries the server uses keep the same name everywhere)
if [ "${BUNDLE_SIDPLAYFP:-0}" = 1 ]; then
    mkdir -p "$out/lib"
    ldd "$out/sidpcm" | awk '/libsidplayfp|libresidfp|libexsid/ {print $3}' | xargs -r cp -L -t "$out/lib/"
    patchelf --set-rpath '$ORIGIN/lib' "$out/sidpcm"
    echo "bundled with sidpcm: $(ls "$out/lib" | tr '\n' ' ')"
fi
echo "bundled server: $out"
