# Builds libsc68.a (libsc68 + file68 + unice68 from sc68 3.0.0 r713) without sc68's autotools.
# The few files configure would generate are in generated/ (see README.md). Needs a C compiler
# and zlib's headers (zlib1g-dev on Debian).

CC ?= cc
AR ?= ar
CFLAGS ?= -O2
SC68_CFLAGS = -std=gnu99 -w -fPIC -DHAVE_CONFIG_H \
  -Igenerated -Igenerated/sc68 -Ilibsc68 -Ilibsc68/sc68 -Ilibsc68/emu68 -Ilibsc68/io68 \
  -Ifile68 -Ifile68/sc68 -Iunice68

# the same lists as sc68's Makefile.am files (emu68 split per instruction line; ym tables are #included)
SRCS = $(addprefix libsc68/src/, api68.c conf68.c libsc68.c mixer68.c) \
       $(addprefix libsc68/emu68/, emu68.c error68.c getea68.c inst68.c ioplug68.c mem68.c table68.c \
         line0_68.c line1_68.c line2_68.c line3_68.c line4_68.c line5_68.c line6_68.c line7_68.c \
         line8_68.c line9_68.c lineA_68.c lineB_68.c lineC_68.c lineD_68.c lineE_68.c lineF_68.c) \
       $(addprefix libsc68/io68/, io68.c mfp_io.c mfpemul.c mw_io.c mwemul.c paula_io.c paulaemul.c \
         shifter_io.c ym_envel.c ym_blep.c ym_dump.c ym_io.c ym_puls.c ymemul.c) \
       $(addprefix libsc68/dial68/, dial68.c dial_conf.c dial_tsel.c dial_finf.c) \
       $(addprefix file68/src/, error68.c file68.c gzip68.c ice68.c init68.c vfs68.c vfs68_fd.c \
         vfs68_file.c vfs68_mem.c vfs68_null.c vfs68_z.c vfs68_ao.c vfs68_curl.c msg68.c option68.c registry68.c rsc68.c \
         string68.c timedb68.c uri68.c replay68.c) \
       $(addprefix unice68/, unice68_unpack.c unice68_pack.c unice68_version.c)
OBJS = $(patsubst %.c,obj/%.o,$(SRCS))

libsc68.a: $(OBJS)
	$(AR) rcs $@ $^

obj/%.o: %.c
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) $(SC68_CFLAGS) -c $< -o $@

.PHONY: libsc68.a
