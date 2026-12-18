/* 
 * UADE
 * 
 * Support for sound
 * 
 * Copyright 2000 - 2005 Heikki Orsila <heikki.orsila@iki.fi>
 */

#include "sysconfig.h"
#include "sysdeps.h"

#include "options.h"
#include "memory.h"
#include "custom.h"
#include "gensound.h"
#include "sd-sound.h"
#include "audio.h"
#include "uadectl.h"
#include <uade/uadeconstants.h>

void close_sound (void)
{
}

/* Try to determine whether sound is available.  */
int setup_sound (void)
{
   return 1;
}


void set_sound_freq(int x, struct uae_ctx *ctx)
{
  /* Validation is done later in init_sound() */
  ctx->uademain.currprefs->sound_freq = x;
  init_sound(ctx);
}


void init_sound (struct uae_ctx *ctx)
{
  int channels;
  int dspbits;
  unsigned int rate;
  
  dspbits = ctx->uademain.currprefs->sound_bits;
  rate    = ctx->uademain.currprefs->sound_freq;
  channels = ctx->uademain.currprefs->stereo ? 2 : 1;

  if (dspbits != 16) {
    fprintf(stderr, "Only 16 bit sounds supported.\n");
    exit(1);
  }
  if (rate < 1 || rate > SOUNDTICKS_NTSC) {
    fprintf(stderr, "Too small or high a rate: %u\n", rate);
    exit(1);
  }
  if (channels != 2) {
    fprintf(stderr, "Only stereo supported.\n");
    exit(1);
  }

  ctx->sound.sound_bytes_per_second = (dspbits / 8) *  channels * rate;

  audio_set_rate(rate, ctx);

  ctx->sound.sndbufpt = ctx->sound.sndbuffer;
}

/* This should be called between subsongs when remote slave changes subsong */
void flush_sound (struct uae_ctx *ctx)
{
    ctx->sound.sndbufpt = ctx->sound.sndbuffer;
}
