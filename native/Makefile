# Native helpers.
#   sidpcm:  SID tunes (needs libsidplayfp's headers: libsidplayfp-dev on Debian)
#   hvlpcm:  AHX / HivelyTracker tunes (the replayer is bundled in hivelytracker/; plain C)
#   sc68pcm: SC68 (Atari ST / Amiga) tunes (libsc68 is bundled in sc68/, GPL-3; needs zlib's
#            headers: zlib1g-dev on Debian)
#   depack:  unpacks Amiga-packed (XPK, PowerPacker, ...) and LHA-archived modules (ancient in
#            ancient/, BSD-2; lhasa in lhasa/, ISC; needs a C++17 compiler)
CXXFLAGS ?= -O2 -Wall
CFLAGS ?= -O2
PREFIX ?= /usr/local

all: sidpcm hvlpcm sc68pcm depack

sidpcm: sidpcm.cpp
	$(CXX) $(CXXFLAGS) -o $@ $< $$(pkg-config --cflags --libs libsidplayfp)

hvlpcm: hvlpcm.c hivelytracker/replay.c hivelytracker/replay.h hivelytracker/types.h
	$(CC) $(CFLAGS) -o $@ hvlpcm.c hivelytracker/replay.c -lm

sc68/libsc68.a:
	$(MAKE) -C sc68 libsc68.a

sc68pcm: sc68pcm.c sc68/libsc68.a
	$(CC) $(CFLAGS) -std=gnu99 -Isc68/libsc68 -Isc68/generated -o $@ sc68pcm.c sc68/libsc68.a -lz -lm

ANCIENT_SRC = $(wildcard ancient/src/*.cpp ancient/src/common/*.cpp)
LHASA_SRC = $(addprefix lhasa/lib/,crc16.c ext_header.c lha_arch_unix.c lha_arch_win32.c lha_decoder.c \
	lha_endian.c lha_file_header.c lha_input_stream.c lha_basic_reader.c lha_reader.c macbinary.c \
	null_decoder.c lh1_decoder.c lh5_decoder.c lh6_decoder.c lh7_decoder.c lhx_decoder.c lk7_decoder.c \
	lz5_decoder.c lzs_decoder.c pm1_decoder.c pm2_decoder.c)
DEPACK_OBJ = $(patsubst %.cpp,obj/%.o,$(ANCIENT_SRC)) $(patsubst %.c,obj/%.o,$(LHASA_SRC))

obj/ancient/%.o: ancient/%.cpp
	@mkdir -p $(dir $@)
	$(CXX) -O2 -std=c++17 -fno-rtti -w -Iancient/src -Iancient/api -Iancient/api/ancient -c -o $@ $<

obj/lhasa/%.o: lhasa/%.c
	@mkdir -p $(dir $@)
	$(CC) -O2 -std=gnu99 -w -Ilhasa/lib -Ilhasa/lib/public -c -o $@ $<

depack: depack.cpp $(DEPACK_OBJ)
	$(CXX) -O2 -std=c++17 -Wall -Iancient/api -Ilhasa/lib/public -o $@ depack.cpp $(DEPACK_OBJ)

install: sidpcm hvlpcm sc68pcm depack
	install -Dm755 sidpcm $(DESTDIR)$(PREFIX)/bin/sidpcm
	install -Dm755 hvlpcm $(DESTDIR)$(PREFIX)/bin/hvlpcm
	install -Dm755 sc68pcm $(DESTDIR)$(PREFIX)/bin/sc68pcm
	install -Dm755 depack $(DESTDIR)$(PREFIX)/bin/depack

.PHONY: all install sc68/libsc68.a
