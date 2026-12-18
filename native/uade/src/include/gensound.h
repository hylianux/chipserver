 /*
  * UAE - The Un*x Amiga Emulator
  *
  * Prototypes for general sound related functions
  * This use to be called sound.h, but that causes confusion
  *
  * Copyright 1997 Bernd Schmidt
  */

/* Determine if we can produce any sound at all.  This can be only a guess;
 * if unsure, say yes.  Any call to init_sound may change the value.  */

#include "uae_ctx.h"

extern int setup_sound (void);

extern void set_sound_freq (int x, struct uae_ctx *ctx);
extern void init_sound (struct uae_ctx *ctx);
extern void flush_sound (struct uae_ctx *ctx);
extern void close_sound (void);
