#ifndef _UADE_LOGGING_H_
#define _UADE_LOGGING_H_

#include "sysdeps.h"
#include "uae_ctx.h"

void uade_logging_flush(struct uae_ctx *ctx);
void uade_logging_str(const char *s, struct uae_ctx *ctx);

#endif
