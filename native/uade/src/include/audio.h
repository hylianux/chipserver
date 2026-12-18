 /*
  * UAE - The Un*x Amiga Emulator
  *
  * Sound emulation stuff
  *
  * Copyright 1995, 1996, 1997 Bernd Schmidt
  */

#ifndef _UADE_AUDIO_H_
#define _UADE_AUDIO_H_

#include "uae_ctx.h"

#define AUDIO_DEBUG 0

extern void AUDxDAT (int nr, uae_u16 value, struct uae_ctx *ctx);
extern void AUDxVOL (int nr, uae_u16 value, struct uae_ctx *ctx);
extern void AUDxPER (int nr, uae_u16 value, struct uae_ctx *ctx);
extern void AUDxLCH (int nr, uae_u16 value, struct uae_ctx *ctx);
extern void AUDxLCL (int nr, uae_u16 value, struct uae_ctx *ctx);
extern void AUDxLEN (int nr, uae_u16 value, struct uae_ctx *ctx);

void audio_reset (struct uae_ctx *ctx);
void audio_set_filter(int filter_type, int filter_force, struct uae_ctx *ctx);
void audio_set_mutemask(int newmutemask, struct uae_ctx *ctx);
void audio_set_rate (int rate, struct uae_ctx *ctx);
void audio_set_resampler(char *name, struct uae_ctx *ctx);
void audio_set_write_audio_fd(const int fd, struct uae_ctx *ctx);
void audio_set_write_audio_fname(const char *fname, struct uae_ctx *ctx);
void audio_use_text_scope(struct uae_ctx *ctx);
void update_audio (struct uae_ctx *ctx);

#endif
