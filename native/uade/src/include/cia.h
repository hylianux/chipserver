 /*
  * UAE - The Un*x Amiga Emulator
  *
  * CIA chip support
  *
  * (c) 1995 Bernd Schmidt
  */
#include "uae_ctx.h"

extern void CIA_reset(struct uae_ctx *ctx);
extern void CIA_vsync_handler(struct uae_ctx *ctx);
extern void CIA_hsync_handler(struct uae_ctx *ctx);
extern void CIA_handler(struct uae_ctx *ctx);

extern void diskindex_handler(struct uae_ctx *ctx);

extern void dumpcia(struct uae_ctx *ctx);
