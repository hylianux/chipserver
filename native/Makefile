# Native helpers.
#   sidpcm:  SID tunes (needs libsidplayfp's headers: libsidplayfp-dev on Debian)
#   hvlpcm:  AHX / HivelyTracker tunes (the replayer is bundled in hivelytracker/; plain C)
#   sc68pcm: SC68 (Atari ST / Amiga) tunes (libsc68 is bundled in sc68/, GPL-3; needs zlib's
#            headers: zlib1g-dev on Debian)
#   depack:  unpacks Amiga-packed (XPK, PowerPacker, ...) and LHA-archived modules (ancient in
#            ancient/, BSD-2; lhasa in lhasa/, ISC; needs a C++17 compiler)
#   adlibpcm: AdLib / OPL FM music: HSC, AMD, RAD, D00, ... (AdPlug in adplug/ and libbinio in
#            libbinio/, LGPL-2.1)
#   asappcm: Atari 8-bit POKEY music: SAP, including digitized tunes (ASAP in asap/, GPL-2+)
#   v2mpcm:  Farbrausch V2 synth music, .v2m (V2 Redux in v2redux/, CC0)
#   uadepcm: Amiga formats only the original replayers play: SoundMon, ... (UADE in uade/,
#            GPL-2+, with bencodetools/ and libzakalwe/). Needs uadecore and uade/ (UADE's
#            data) next to it: `make` puts both here.
CXXFLAGS ?= -O2 -Wall
CFLAGS ?= -O2
PREFIX ?= /usr/local

HELPERS = sidpcm hvlpcm sc68pcm depack adlibpcm asappcm v2mpcm uadepcm uadecore

all: $(HELPERS) uade-data/.built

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

# ---- AdPlug ----
ADPLUG_OBJ = $(patsubst %,obj/adplug/%.o,$(shell cat adplug/SOURCES)) \
	$(patsubst libbinio/src/%.cpp,obj/libbinio/%.o,$(wildcard libbinio/src/*.cpp))

obj/adplug/%.c.o: adplug/src/%.c
	@mkdir -p $(dir $@)
	$(CC) -O2 -w -Dstricmp=strcasecmp -Iadplug/src -c -o $@ $<

obj/adplug/%.cpp.o: adplug/src/%.cpp
	@mkdir -p $(dir $@)
	$(CXX) -O2 -w -std=gnu++14 -Dstricmp=strcasecmp -Iadplug/src -Ilibbinio/src -c -o $@ $<

obj/libbinio/%.o: libbinio/src/%.cpp
	@mkdir -p $(dir $@)
	$(CXX) -O2 -w -Ilibbinio/src -c -o $@ $<

adlibpcm: adlibpcm.cpp $(ADPLUG_OBJ)
	$(CXX) $(CXXFLAGS) -Iadplug/src -Ilibbinio/src -o $@ adlibpcm.cpp $(ADPLUG_OBJ)

# ---- ASAP ----
asappcm: asappcm.c asap/asap.c asap/asap.h
	$(CC) $(CFLAGS) -I. -o $@ asappcm.c asap/asap.c -lm

# ---- V2 Redux: its float rules are part of what makes it exact (see v2redux/src/v2redux.h) ----
V2_SRC = $(wildcard v2redux/src/*.cpp)
v2mpcm: v2mpcm.cpp $(V2_SRC)
	$(CXX) -O2 -std=c++17 -ffp-contract=off -frounding-math -fno-fast-math -DV2_RONAN=1 -w -Iv2redux/src -o $@ v2mpcm.cpp $(V2_SRC) -lm

# ---- UADE: built in obj/uade with its own configure, linked statically ----
UADE_STAGE = $(CURDIR)/obj/uade-stage
ZAK_SRC = $(wildcard libzakalwe/*.c)

obj/uade-stage/lib/libzakalwe.a: $(ZAK_SRC)
	@mkdir -p obj/zak obj/uade-stage/lib obj/uade-stage/include
	cd obj/zak && $(CC) -O2 -w -pthread -D_DEFAULT_SOURCE -I$(CURDIR)/libzakalwe/include -c $(addprefix $(CURDIR)/,$(ZAK_SRC))
	$(AR) rcs $@ obj/zak/*.o
	cp -r libzakalwe/include/zakalwe obj/uade-stage/include/

obj/uade-stage/lib/libbencodetools.a: bencodetools/bencode.c
	@mkdir -p obj/bencode obj/uade-stage/lib obj/uade-stage/include
	$(CC) -O2 -w -Ibencodetools/include -c -o obj/bencode/bencode.o $<
	$(AR) rcs $@ obj/bencode/bencode.o
	cp -r bencodetools/include/bencodetools obj/uade-stage/include/

obj/uade/src/uadecore: obj/uade-stage/lib/libzakalwe.a obj/uade-stage/lib/libbencodetools.a
	rm -rf obj/uade && mkdir -p obj && cp -r uade obj/uade
	@# its configure calls `which`, which minimal systems (Fedora containers) don't have
	mkdir -p obj/bin && printf '#!/bin/sh\ncommand -v "$$@"\n' > obj/bin/which && chmod +x obj/bin/which
	cd obj/uade && PATH="$(CURDIR)/obj/bin:$$PATH" ./configure --prefix=/usr --bencode-tools-prefix=$(UADE_STAGE) \
		--libzakalwe-prefix=$(UADE_STAGE) --without-uade123 --without-uadefs --without-write-audio \
		--without-uadesimple --without-vasm --without-avx2 >/dev/null
	$(MAKE) -C obj/uade/src uadecore
	$(MAKE) -C obj/uade/src/frontends/common libuade.a

uadecore: obj/uade/src/uadecore
	cp $< $@

uadepcm: uadepcm.c obj/uade/src/uadecore
	$(CC) $(CFLAGS) -Iobj/uade/src/frontends/include -o $@ uadepcm.c obj/uade/src/frontends/common/libuade.a \
		obj/uade-stage/lib/libbencodetools.a obj/uade-stage/lib/libzakalwe.a -lm -pthread

# UADE's data, next to uadepcm: the score, uaerc, eagleplayer.conf and the Amiga players
uade-data/.built: uade/eagleplayer.conf uade/uaerc uade/amigasrc/score/score uade/uade.conf.in
	rm -rf uade-data && mkdir -p uade-data
	cp -r uade/players uade/eagleplayer.conf uade/uaerc uade/amigasrc/score/score uade-data/
	cp uade/uade.conf.in uade-data/uade.conf
	touch $@

install: $(HELPERS) uade-data/.built
	for h in $(HELPERS); do install -Dm755 $$h $(DESTDIR)$(PREFIX)/bin/$$h; done
	mkdir -p $(DESTDIR)$(PREFIX)/share/chipserver && rm -rf $(DESTDIR)$(PREFIX)/share/chipserver/uade
	cp -r uade-data $(DESTDIR)$(PREFIX)/share/chipserver/uade
	rm -f $(DESTDIR)$(PREFIX)/share/chipserver/uade/.built

.PHONY: all install sc68/libsc68.a
