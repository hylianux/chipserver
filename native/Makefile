# Native helpers.
#   sidpcm: SID tunes (needs libsidplayfp's headers: libsidplayfp-dev on Debian)
#   hvlpcm: AHX / HivelyTracker tunes (the replayer is bundled in hivelytracker/; plain C)
CXXFLAGS ?= -O2 -Wall
CFLAGS ?= -O2
PREFIX ?= /usr/local

all: sidpcm hvlpcm

sidpcm: sidpcm.cpp
	$(CXX) $(CXXFLAGS) -o $@ $< $$(pkg-config --cflags --libs libsidplayfp)

hvlpcm: hvlpcm.c hivelytracker/replay.c hivelytracker/replay.h hivelytracker/types.h
	$(CC) $(CFLAGS) -o $@ hvlpcm.c hivelytracker/replay.c -lm

install: sidpcm hvlpcm
	install -Dm755 sidpcm $(DESTDIR)$(PREFIX)/bin/sidpcm
	install -Dm755 hvlpcm $(DESTDIR)$(PREFIX)/bin/hvlpcm

.PHONY: all install
