 /*
  * UAE - The Un*x Amiga Emulator
  *
  * Events
  * These are best for low-frequency events. Having too many of them,
  * or using them for events that occur too frequently, can cause massive
  * slowdown.
  *
  * Copyright 1995-1998 Bernd Schmidt
  */

#include "uae_ctx.h"

extern void reset_frame_rate_hack (struct uae_ctx *ctx);

static void events_schedule (struct uae_ctx *ctx)
{
  unsigned long int mintime = ~0L;
  unsigned long int eventtime;
  /* HSYNC */
  if(ctx->custom.eventtab[ev_hsync].active) {
    eventtime = ctx->custom.eventtab[ev_hsync].evtime - ctx->custom.cycles;
    if (eventtime < mintime) mintime = eventtime;
  }
  /* AUDIO */
#if 0
  if(ctx->custom.eventtab[ev_audio].active) {
    eventtime = ctx->custom.eventtab[ev_audio].evtime - ctx->custom.cycles;
    if (eventtime < mintime) mintime = eventtime;
  }
#endif
  /* CIA */
  if(ctx->custom.eventtab[ev_cia].active) {
    eventtime = ctx->custom.eventtab[ev_cia].evtime - ctx->custom.cycles;
    if (eventtime < mintime) mintime = eventtime;
  }
  ctx->custom.nextevent = ctx->custom.cycles + mintime;
}

static void do_cycles_slow (unsigned long cycles_to_add, struct uae_ctx *ctx) {
  if ((ctx->custom.nextevent - ctx->custom.cycles) <= cycles_to_add) {
    for (; cycles_to_add != 0; cycles_to_add--) {
      if (++ctx->custom.cycles == ctx->custom.nextevent) {
	/* HSYNC */
	if(ctx->custom.eventtab[ev_hsync].active && ctx->custom.eventtab[ev_hsync].evtime == ctx->custom.cycles) {
	  (*ctx->custom.eventtab[ev_hsync].handler)(ctx);
	}
	/* AUDIO */
#if 0
	if(ctx->custom.eventtab[ev_audio].active && ctx->custom.eventtab[ev_audio].evtime == ctx->custom.cycles) {
	  (*ctx->custom.eventtab[ev_audio].handler)(ctx);
	}
#endif
	/* CIA */
	if(ctx->custom.eventtab[ev_cia].active && ctx->custom.eventtab[ev_cia].evtime == ctx->custom.cycles) {
	  (*ctx->custom.eventtab[ev_cia].handler)(ctx);
	}
	events_schedule(ctx);
      }
    }
  }
  ctx->custom.cycles += cycles_to_add;
}

#define do_cycles do_cycles_slow
