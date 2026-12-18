 /* 
  * UAE - The Un*x Amiga Emulator
  * 
  * MC68000 emulation - machine dependent bits
  *
  * Copyright 1996 Bernd Schmidt
  */

#ifndef _UAE_MACHDEP_M68K_H_
#define _UAE_MACHDEP_M68K_H_

struct flag_struct {
    unsigned int cznv;
    unsigned int x;
};

#define SET_ZFLG(y, ctx) (ctx->machdep.regflags.cznv = (ctx->machdep.regflags.cznv & ~0x40) | (((y) & 1) << 6))
#define SET_CFLG(y, ctx) (ctx->machdep.regflags.cznv = (ctx->machdep.regflags.cznv & ~1) | ((y) & 1))
#define SET_VFLG(y, ctx) (ctx->machdep.regflags.cznv = (ctx->machdep.regflags.cznv & ~0x800) | (((y) & 1) << 11))
#define SET_NFLG(y, ctx) (ctx->machdep.regflags.cznv = (ctx->machdep.regflags.cznv & ~0x80) | (((y) & 1) << 7))
#define SET_XFLG(y, ctx) (ctx->machdep.regflags.x = (y))

#define GET_ZFLG(ctx) ((ctx->machdep.regflags.cznv >> 6) & 1)
#define GET_CFLG(ctx) (ctx->machdep.regflags.cznv & 1)
#define GET_VFLG(ctx) ((ctx->machdep.regflags.cznv >> 11) & 1)
#define GET_NFLG(ctx) ((ctx->machdep.regflags.cznv >> 7) & 1)
#define GET_XFLG(ctx) (ctx->machdep.regflags.x & 1)

#define CLEAR_CZNV(ctx) (ctx->machdep.regflags.cznv = 0)
#define COPY_CARRY(ctx) (ctx->machdep.regflags.x = ctx->machdep.regflags.cznv)

#endif
