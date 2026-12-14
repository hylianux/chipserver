# Native helpers.
#   sidpcm:  SID tunes (needs libsidplayfp's headers: libsidplayfp-dev on Debian)
#   hvlpcm:  AHX / HivelyTracker tunes (the replayer is bundled in hivelytracker/; plain C)
#   sc68pcm: SC68 (Atari ST / Amiga) tunes (libsc68 is bundled in sc68/, GPL-3; needs zlib's
#            headers: zlib1g-dev on Debian)
CXXFLAGS ?= -O2 -Wall
CFLAGS ?= -O2
PREFIX ?= /usr/local

all: sidpcm hvlpcm sc68pcm

sidpcm: sidpcm.cpp
	$(CXX) $(CXXFLAGS) -o $@ $< $$(pkg-config --cflags --libs libsidplayfp)

hvlpcm: hvlpcm.c hivelytracker/replay.c hivelytracker/replay.h hivelytracker/types.h
	$(CC) $(CFLAGS) -o $@ hvlpcm.c hivelytracker/replay.c -lm

sc68/libsc68.a:
	$(MAKE) -C sc68 libsc68.a

sc68pcm: sc68pcm.c sc68/libsc68.a
	$(CC) $(CFLAGS) -std=gnu99 -Isc68/libsc68 -Isc68/generated -o $@ sc68pcm.c sc68/libsc68.a -lz -lm

install: sidpcm hvlpcm sc68pcm
	install -Dm755 sidpcm $(DESTDIR)$(PREFIX)/bin/sidpcm
	install -Dm755 hvlpcm $(DESTDIR)$(PREFIX)/bin/hvlpcm
	install -Dm755 sc68pcm $(DESTDIR)$(PREFIX)/bin/sc68pcm

.PHONY: all install sc68/libsc68.a
