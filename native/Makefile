# Native helpers. `make` builds sidpcm (needs libsidplayfp's headers: libsidplayfp-dev on Debian).
CXXFLAGS ?= -O2 -Wall
PREFIX ?= /usr/local

sidpcm: sidpcm.cpp
	$(CXX) $(CXXFLAGS) -o $@ $< $$(pkg-config --cflags --libs libsidplayfp)

install: sidpcm
	install -Dm755 sidpcm $(DESTDIR)$(PREFIX)/bin/sidpcm

.PHONY: install
