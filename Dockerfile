# chiptune-server: one container, sources mounted read-only.
# Debian 13 packages: ffmpeg (with libopenmpt), libopenmpt 0.7, libgme, libsidplayfp 2.x,
# fluidsynth with the FluidR3 GM soundfont.

# --- the native helpers: sidpcm (SID, libsidplayfp), hvlpcm (AHX/HVL, bundled replayer),
#     sc68pcm (SC68, bundled libsc68, GPL-3) and depack (packed/LHA modules, bundled ancient + lhasa) ---
FROM debian:trixie-slim AS native
RUN apt-get update \
 && apt-get install -y --no-install-recommends g++ make pkg-config libsidplayfp-dev zlib1g-dev \
 && rm -rf /var/lib/apt/lists/*
COPY native /src/native
RUN make -C /src/native -j"$(nproc)" sidpcm hvlpcm sc68pcm depack

# --- the server ---
FROM debian:trixie-slim

ARG UID=1000
ARG GID=1000

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      python3 python3-venv ca-certificates \
      ffmpeg libopenmpt0t64 libgme0 libxmp4 libsidplayfp6 fluidsynth fluid-soundfont-gm \
 && rm -rf /var/lib/apt/lists/*
COPY --from=native /src/native/sidpcm /src/native/hvlpcm /src/native/sc68pcm /src/native/depack /usr/local/bin/

WORKDIR /opt/chipserver
COPY pyproject.toml README.md ./
COPY src ./src
RUN python3 -m venv /opt/chipserver/venv \
 && /opt/chipserver/venv/bin/pip install --no-cache-dir --no-compile . \
 && rm -rf src

RUN groupadd -g ${GID} chipserver && useradd -u ${UID} -g ${GID} -M -d /data chipserver \
 && mkdir -p /data /config && chown chipserver:chipserver /data

ENV PATH=/opt/chipserver/venv/bin:$PATH \
    CHIPSERVER_CONFIG=/config/chipserver.toml \
    CHIPSERVER_DATA=/data \
    PYTHONUNBUFFERED=1

USER chipserver
VOLUME ["/data"]
EXPOSE 4533
ENTRYPOINT ["chipserver"]
HEALTHCHECK --interval=60s --timeout=5s --start-period=20s \
  CMD python3 -c "import urllib.request,sys; sys.exit(0 if b'chipserver' in urllib.request.urlopen('http://127.0.0.1:4533/').read() else 1)"
CMD ["serve"]
