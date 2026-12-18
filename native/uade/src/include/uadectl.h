#ifndef _UADE_MAIN_H_
#define _UADE_MAIN_H_

#include <limits.h>
#include <stdlib.h>

#include "uae_ctx.h"
#include <uade/uadeipc.h>

void uadecore_check_sound_buffers(int bytes, struct uae_ctx *ctx);
void uadecore_send_debug(struct uae_ctx *ctx, const char *fmt, ...);
void uadecore_get_amiga_message(struct uae_ctx *ctx);
void uadecore_handle_r_state(struct uae_ctx *ctx);
void uadecore_logging_flush(struct uae_ctx *ctx);
/* handles command line parameters */
void uadecore_option(int, char **, struct uae_ctx *ctx);
void uadecore_reset(struct uae_ctx *ctx);
void uadecore_send_message_to_amiga(int msgtype, struct uae_ctx *ctx);
void uadecore_set_automatic_song_end(int song_end_possible, struct uae_ctx *ctx);
void uadecore_set_ntsc(int usentsc, struct uae_ctx *ctx);
void uadecore_song_end(char *reason, int kill_it, struct uae_ctx *ctx);
void uadecore_swap_buffer_bytes(void *data, int bytes);

#endif
