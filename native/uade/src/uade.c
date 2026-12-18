/* UADE - Unix Amiga Delitracker Emulator
 * Copyright 2000-2006, Heikki Orsila
 *
 * TODO: Indent to 4 spaces.
 */

#include <assert.h>

#include <stdio.h>
#include <stdlib.h>
#include <ctype.h>
#include <dirent.h>
#include <sys/types.h>
#include <time.h>
#include <limits.h>

#include "sysconfig.h"
#include "sysdeps.h"

#include "options.h"
#include "events.h"
#include "uae.h"
#include "memory.h"
#include "custom.h"
#include "readcpu.h"
#include "newcpu.h"
#include "debug.h"
#include "gensound.h"
#include "cia.h"
#include "sd-sound.h"
#include "audio.h"

#include "uadectl.h"
#include "amigamsg.h"
#include "state_detection.h"
#include "uade_logging.h"
#include "binary_deduper.h"

#include <uade/uade.h>
#include <uade/ossupport.h>
#include <uade/sysincludes.h>
#include <uade/uadeconstants.h>
#include <uade/uadeutils.h>

#define UADE_SAFE_BUFSIZE 4096

#define UADE_MAX_PATH_LEN 1024

enum print_help {
  OPTION_HELP = 1,
  OPTION_ILLEGAL_PARAMETERS = 2,
  OPTION_NO_SONGS = 3
};


static const int SCORE_MODULE_ADDR   = 0x100;
static const int SCORE_MODULE_LEN    = 0x104;
static const int SCORE_PLAYER_ADDR   = 0x108;
static const int SCORE_RELOC_ADDR    = 0x10C;
static const int SCORE_USER_STACK    = 0x110;
static const int SCORE_SUPER_STACK   = 0x114;
static const int SCORE_FORCE         = 0x118;
static const int SCORE_SET_SUBSONG   = 0x11c;
static const int SCORE_SUBSONG       = 0x120;
static const int SCORE_NTSC          = 0x124;
static const int SCORE_MODULE_NAME_ADDR = 0x128;
static const int SCORE_HAVE_SONGEND  = 0x12C;
static const int SCORE_POSTPAUSE     = 0x180;
static const int SCORE_PREPAUSE      = 0x184;
/* static const int SCORE_DELIMON       = 0x188; */
static const int SCORE_EXEC_DEBUG    = 0x18C;
/* REMOVED: static const int SCORE_VOLUME_TEST   = 0x190; */
/* REMOVED: static const int SCORE_DMA_WAIT      = 0x194; */
static const int SCORE_MODULECHANGE  = 0x198;

static const int UADECORE_INPUT_MSG     = 0x200;
static const int SCORE_MIN_SUBSONG   = 0x204;
static const int SCORE_MAX_SUBSONG   = 0x208;
static const int SCORE_CUR_SUBSONG   = 0x20C;

static const int SCORE_INPUT_MSG    = 0x300;


static const int MODULE_NAME_ADDR = 0x00400;  /* 1024 bytes reserved */

/* Execbase top is at address $1000. */
static const int SCORE_ADDR   = 0x01000;

static const int USER_STACK_ADDR   = 0x08500;
static const int SUPER_STACK_ADDR  = 0x08f00;
static const int PLAYER_ADDR  = 0x09000;


static void uade_print_help(enum print_help problemcode, char *progname);
static void uade_put_long(int addr, int val, struct uae_ctx *ctx);
static int uade_safe_load(int dst, FILE *file, int maxlen, struct uae_ctx *ctx);
static int uade_valid_string(uae_u32 address, struct uae_ctx *ctx);


static void print_mem(const void *data, const size_t size)
{
	const uae_u8 *mem = data;
	char *memdump = malloc(3 * size + 1 + 4 * 3);
	char *output = memdump;
	size_t divsize = size / 4;
	if (memdump == NULL)
		return;
	for (size_t i = 0; i < size; i++) {
		char item[4];
		snprintf(item, sizeof(item), "%.2x ", mem[i]);
		assert(strlen(item) == 3);
		memcpy(output, item, 3);
		output += 3;
		if ((i + 1) % divsize == 0) {
			memcpy(output, "   ", 3);
			output += 3;
		}
	}
	*output = 0;
	fprintf(stderr, "mem: %s\n", memdump);
}

static void add_ep_option(const char *s, struct uae_ctx *ctx)
{
    size_t bufsize, l, i;

    bufsize = sizeof ctx->uade.epoptions;
    l = strlen(s) + 1;
    i = ctx->uade.epoptionsize;

    if (strlcpy(&ctx->uade.epoptions[i], s, bufsize - i) >= (bufsize - i)) {
	fprintf(stderr, "Warning: uade eagleplayer option overflow: %s\n", s);
	return;
    }

    ctx->uade.epoptionsize += l;
}


/* This is called when an eagleplayer queries for attributes. The query result
   is returned through 'dst', and the result is at most maxlen bytes long.
   'src' contains the full query. */
static int get_info_for_ep(char *dst, char *src, int maxlen,
                           struct uae_ctx *ctx)
{
  int ret = -1;
  if (strcasecmp(src, "eagleoptions") == 0) {
    if (ctx->uade.epoptionsize > 0) {
      if (ctx->uade.epoptionsize <= maxlen) {
	ret = ctx->uade.epoptionsize;
	memcpy(dst, ctx->uade.epoptions, ret);
      } else {
	fprintf(stderr, "uadecore: too long options: %s maxlen = %d\n",
		ctx->uade.epoptions, maxlen);
      }
    } else {
      ret = 0;
    }
  } else {
    uadecore_send_debug(ctx, "Unknown eagleplayer attribute queried: %s", src);
  }
  return ret;
}

static uae_u32 amiga_get_u32(int addr, struct uae_ctx *ctx)
{
	uae_u32 *ptr;
	if (!valid_address(addr, 4, ctx)) {
		fprintf(stderr, "uadecore: Invalid amiga_get_i32 (0x%x).\n",
			addr);
		return 0;
	}
	ptr = (uae_u32 *) get_real_address(addr, ctx);
	return ntohl(*ptr);
}

static int amiga_get_i32(int addr, struct uae_ctx *ctx)
{
	return (int) amiga_get_u32(addr, ctx);
}

static void change_subsong(int subsong, struct uae_ctx *ctx)
{
	ctx->uade.song.cur_subsong = subsong;
	uade_put_long(SCORE_SUBSONG, subsong, ctx);
	uadecore_send_message_to_amiga(AMIGAMSG_SETSUBSONG, ctx);
	flush_sound(ctx);
}


static int calc_reloc_size(uae_u32 *src, uae_u32 *end, struct uae_ctx *ctx)
{
	uae_u32 offset;
	int i;
	int nhunks;

	if (ntohl(*src) != 0x000003f3)
		return 0;
	src++;

	if (src >= end)
		return 0;
	if (ntohl(*src))
		return 0;
	src++;

	if (src >= end)
		return 0;

	/*
	 * Take number of hunks, and apply the undocumented 16-bit mask
	 * feature.
	 */
	nhunks = ntohl(*src) & 0xffff;
	if (nhunks == 0)
		return 0;

	/* Skip number of hunks, and first & last hunk indices */
	src += 3;

	offset = 0;

	for (i = 0; i < nhunks; i++) {
		if (src >= end)
			return 0;
		offset += 4 * (ntohl(*src) & 0x00FFFFFF);
		src++;
	}

	if (((int) offset) <= 0 || ((int) offset) >= ctx->uade.highmem)
		return 0;

	return (int) offset;
}


/* last part of the audio system pipeline */
void uadecore_check_sound_buffers(int bytes, struct uae_ctx *ctx)
{
	uint8_t space[UADE_MAX_MESSAGE_SIZE];
	struct uade_msg *um = (struct uade_msg *) space;

	/* transmit in big endian format, so swap if little endian */
	if (ctx->uade.big_endian == 0)
		uadecore_swap_buffer_bytes(ctx->sound.sndbuffer, bytes);

	/* LED state changes are reported here because we are in send state and
	   this place is heavily rate limited. */
	if (ctx->uade.old_ledstate != ctx->cia.gui_ledstate) {
		ctx->uade.old_ledstate = ctx->cia.gui_ledstate;
		uadecore_send_debug(ctx, "LED is %s", ctx->cia.gui_ledstate ? "ON" : "OFF");
	}

	um->msgtype = UADE_REPLY_DATA;
	um->size = bytes;
	memcpy(um->data, ctx->sound.sndbuffer, bytes);
	if (uade_send_message(um, &ctx->uade.ipc)) {
		fprintf(stderr, "uadecore: Could not send sample data.\n");
		exit(1);
	}

	ctx->uade.uadecore_read_size -= bytes;
	assert(ctx->uade.uadecore_read_size >= 0);

	if (ctx->uade.uadecore_read_size == 0) {
		/* if all requested data has been sent, move to R state */
		if (uade_send_short_message(UADE_COMMAND_TOKEN, &ctx->uade.ipc)) {
			fprintf(stderr, "uadecore: Could not send token (after samples).\n");
			exit(1);
		}
		uadecore_handle_r_state(ctx);
	}
}


/* Send debug messages back to uade frontend, which either prints
   the message for user or not. "-v" option can be used in uade123 to see all
   these messages. */
void uadecore_send_debug(struct uae_ctx *ctx, const char *fmt, ...)
{
  char dmsg[256];
  va_list ap;
  va_start (ap, fmt);
  vsnprintf(dmsg, sizeof(dmsg), fmt, ap);
  if (uade_send_string(UADE_REPLY_MSG, dmsg, &ctx->uade.ipc)) {
    fprintf(stderr, "uadecore %s:%d: Could not send debug message.\n", __FILE__, __LINE__);
  }
}

static void uadecore_debug_u32_string(struct uae_ctx *ctx)
{
	uadecore_send_debug(ctx, "%s: 0x%x",
			    (char *) get_real_address(0x208, ctx),
			    amiga_get_u32(0x204, ctx));
}

static void uadecore_debug_u32_i32_string(struct uae_ctx *ctx)
{
	uadecore_send_debug(ctx, "%s: 0x%x %d",
			    (char *) get_real_address(0x20C, ctx),
			    amiga_get_u32(0x204, ctx), amiga_get_i32(0x208, ctx));
}

void uadecore_logging_flush(struct uae_ctx *ctx)
{
	uade_logging_flush(ctx);
}

static void uadecore_logging_str(const char *func_name, struct uae_ctx *ctx)
{
	uade_logging_str(func_name, ctx);
}

static int uade_safe_copy(int dst, const void *buf, size_t buflen, struct uae_ctx *ctx)
{
	int maxlen = ctx->uade.highmem - dst;
	if (maxlen <= 0)
		return 0;
	if (buflen > (size_t) maxlen) {
		fprintf(stderr, "uadecore: Too long a copy: %zu\n", buflen);
		return 0;
	}
	memcpy(get_real_address(dst, ctx), buf, buflen);
	return (int) buflen;
}

static void invalidate_amiga_file_cache(struct uae_ctx *ctx)
{
	uade_file_free(ctx->uade.cachedfile);
	ctx->uade.cachedfile = NULL;
	ctx->uade.cachedfilename[0] = 0;
}

static struct uade_file *lookup_amiga_file_cache(const char *filename,
						 struct uae_ctx *ctx)
{
	struct uade_file *f;

	/* Return cached file, if filename matches */
	if (ctx->uade.cachedfile != NULL && strcmp(filename, ctx->uade.cachedfilename) == 0)
		return ctx->uade.cachedfile;

	f = uade_request_amiga_file(filename, &ctx->uade.ipc);
	if (f == NULL)
		return NULL;

	/* Free old cached file, if exists */
	invalidate_amiga_file_cache(ctx);

	/* Set the new file to be cached */
	ctx->uade.cachedfile = f;
	strlcpy(ctx->uade.cachedfilename, filename, sizeof ctx->uade.cachedfilename);

	return f;
}

void uadecore_get_amiga_message(struct uae_ctx *ctx)
{
	char *nameptr;
	unsigned int mins, maxs, curs;
	int src, dst, len;
	size_t off;
	char tmpstr[256];
	char *srcstr, *dststr;
	struct uade_file *f;
	uint32_t *u32ptr;
	uint8_t space[256];
	struct uade_msg *um = (struct uade_msg *) space;
	int x;
	uae_u32 size;

	/* message type from amiga */
	const int amigamsg = amiga_get_i32(UADECORE_INPUT_MSG, ctx);

	switch (amigamsg) {

	case AMIGAMSG_SONG_END:
		uadecore_song_end("player", 0, ctx);
		break;

	case AMIGAMSG_SUBSINFO:
		mins = amiga_get_i32(SCORE_MIN_SUBSONG, ctx);
		maxs = amiga_get_i32(SCORE_MAX_SUBSONG, ctx);
		curs = amiga_get_i32(SCORE_CUR_SUBSONG, ctx);
		/* Brain damage in TFMX BC Kid Despair */
		if (maxs < mins) {
			uadecore_send_debug(ctx, "Odd subsongs. Eagleplayer reported (min, cur, max) == (%u, %u, %u)", mins, curs, maxs);
			maxs = mins;
		}
		/* Brain damage in Bubble bobble custom */
		if (curs > maxs) {
			uadecore_send_debug(ctx, "Odd subsongs. Eagleplayer reported (min, cur, max) == (%u, %u, %u)", mins, curs, maxs);
			maxs = curs;
		}
		um->msgtype = UADE_REPLY_SUBSONG_INFO;
		um->size = 12;
		u32ptr = (uint32_t *) um->data;
		u32ptr[0] = htonl(mins);
		u32ptr[1] = htonl(maxs);
		u32ptr[2] = htonl(curs);
		if (uade_send_message(um, &ctx->uade.ipc)) {
			fprintf(stderr, "uadecore: Could not send subsong info message.\n");
			exit(1);
		}
		break;

	case AMIGAMSG_PLAYERNAME:
		strlcpy(tmpstr, (char *) get_real_address(0x204, ctx),
			sizeof tmpstr);
		uade_send_string(UADE_REPLY_PLAYERNAME, tmpstr, &ctx->uade.ipc);
		break;

	case AMIGAMSG_MODULENAME:
		strlcpy(tmpstr, (char *) get_real_address(0x204, ctx),
			sizeof tmpstr);
		uade_send_string(UADE_REPLY_MODULENAME, tmpstr, &ctx->uade.ipc);
		break;

	case AMIGAMSG_FORMATNAME:
		strlcpy(tmpstr, (char *) get_real_address(0x204, ctx),
			sizeof tmpstr);
		uade_send_string(UADE_REPLY_FORMATNAME, tmpstr, &ctx->uade.ipc);
		break;

	case AMIGAMSG_GENERALMSG:
		uadecore_send_debug(ctx, (char *) get_real_address(0x204, ctx));
		break;

	case AMIGAMSG_DEBUG_U32_STRING:
		uadecore_debug_u32_string(ctx);
		break;

	case AMIGAMSG_DEBUG_U32_I32_STRING:
		uadecore_debug_u32_i32_string(ctx);
		break;

	case AMIGAMSG_CHECKERROR:
		uadecore_song_end("module check failed", 1, ctx);
		break;

	case AMIGAMSG_SCORECRASH:
		if (ctx->uade.uadecore_debug) {
			fprintf(stderr, "uadecore: Score crashed.\n");
			activate_debugger(ctx);
			break;
		}
		uadecore_song_end("score crashed", 1, ctx);
		break;

	case AMIGAMSG_SCOREDEAD:
		if (ctx->uade.uadecore_debug) {
			fprintf(stderr, "uadecore: Score is dead.\n"); 
			activate_debugger(ctx);
			break;
		}
		uadecore_song_end("score died", 1, ctx);
		break;

	case AMIGAMSG_LOADFILE:
		/*
		 * Load a file named at 0x204 (name pointer) to address pointed by
		 * 0x208 and insert the length to 0x20C.
		 * For example, R-Type (TFMX format) uses this.
		 */
		src = amiga_get_i32(0x204, ctx);
		if (!uade_valid_string(src, ctx)) {
			fprintf(stderr, "uadecore: Load name in invalid address range.\n");
			break;
		}
		nameptr = (char *) get_real_address(src, ctx);
		f = lookup_amiga_file_cache(nameptr, ctx);
		if (f == NULL) {
			uadecore_send_debug(ctx, "load: request error: %s", nameptr);
			exit(1);
		}
		if (f->data == NULL) {
			/* File not found */
			uadecore_send_debug(ctx, "load: file not found: %s", nameptr);
			break;
		}
		dst = amiga_get_i32(0x208, ctx);
		len = uade_safe_copy(dst, f->data, f->size, ctx);
		if (len == 0 && f->size > 0)
			uadecore_send_debug(ctx, "load: too long a file to copy");
		uade_put_long(0x20C, len, ctx);
		uadecore_send_debug(ctx, "load: %s ptr 0x%x size 0x%x", nameptr, dst, len);
		break;

	case AMIGAMSG_READ:
		/* Used by "mdat.Crystal_Palace-1", for example */
		src = amiga_get_i32(0x204, ctx);
		if (!uade_valid_string(src, ctx)) {
			fprintf(stderr, "uadecore: Read name in invalid address range.\n");
			break;
		}
		nameptr = (char *) get_real_address(src, ctx);
		f = lookup_amiga_file_cache(nameptr, ctx);
		if (f == NULL) {
			uadecore_send_debug(ctx, "read: request error: %s", nameptr);
			exit(1);
		}

		x = 0;
		if (f->data != NULL) {
			dst = amiga_get_i32(0x208, ctx);
			off = amiga_get_i32(0x20C, ctx);
			len = amiga_get_i32(0x210, ctx);
			if (off >= f->size) {
				uadecore_send_debug(ctx, "read: file offset over the file end");
			} else {
				size_t endpos = off + ((size_t) len);
				size_t tocopy = len;
				if (endpos > f->size)
					tocopy = f->size - off;
				x = uade_safe_copy(dst, f->data + off, tocopy, ctx);
			}
			uadecore_send_debug(ctx, "read: %s dst 0x%x off 0x%x len 0x%x "
					    "bytesread 0x%x", nameptr, dst,
					    off, len, x);
		} else {
			uadecore_send_debug(ctx, "read: file not found: %s", nameptr);
		}
		uade_put_long(0x214, x, ctx);
		break;

	case AMIGAMSG_FILESIZE:
		/* Used by "mdat.Crystal_Palace-1", for example */
		src = amiga_get_i32(0x204, ctx);
		if (!uade_valid_string(src, ctx)) {
			fprintf(stderr, "uadecore: Filesize name in invalid address range.\n");
			break;
		}
		nameptr = (char *) get_real_address(src, ctx);
		f = lookup_amiga_file_cache(nameptr, ctx);
		if (f == NULL) {
			uadecore_send_debug(ctx, "filesize: request error: %s",
					    nameptr);
			exit(1);
		}
		len = 0;
		x = 0;
		if (f->data != NULL) {
			len = f->size;
			x = -1;
			uadecore_send_debug(ctx, "filesize: file %s res 0x%x",
					    nameptr, len);
		} else {
			/* Note, f->size == -1 if file does not exist */
			uadecore_send_debug(ctx, "filesize: file not found: %s",
					    nameptr);
		}
		uade_put_long(0x208, len, ctx);
		uade_put_long(0x20C, x, ctx);
		break;

	case AMIGAMSG_TIME_CRITICAL:
		ctx->uade.uadecore_time_critical = amiga_get_i32(0x204, ctx) ? 1 : 0;
		if (ctx->uade.speed_hack < 0) {
			/* a negative value forbids use of speed hack */
			ctx->uade.uadecore_time_critical = 0;
		}
		break;

	case AMIGAMSG_GET_INFO:
		src = amiga_get_i32(0x204, ctx);
		dst = amiga_get_i32(0x208, ctx);
		len = amiga_get_i32(0x20C, ctx);
		if (!uade_valid_string(src, ctx)) {
			fprintf(stderr, "uadecore: get info: Invalid src: 0x%x\n", src);
			break;
		}
		if (len <= 0) {
			fprintf(stderr, "uadecore: get info: len = %d\n", len);
			break;
		}
		if (!valid_address(dst, len, ctx)) {
			fprintf(stderr, "uadecore: get info: Invalid dst: 0x%x\n", dst);
			break;
		}
		srcstr = (char *) get_real_address(src, ctx);
		dststr = (char *) get_real_address(dst, ctx);
		uadecore_send_debug(ctx, "score issued an info request: %s (maxlen %d)", srcstr, len);
		len = get_info_for_ep(dststr, srcstr, len, ctx);
		/* Send printable debug */
		do {
			size_t i;
			size_t maxspace = sizeof space;
			if (len <= 0) {
				maxspace = 1;
			} else {
				if (len < maxspace)
					maxspace = len;
			}
			for (i = 0; i < maxspace; i++) {
				space[i] = dststr[i];
				if (space[i] == 0)
					space[i] = ' ';
			}
			if (i < maxspace) {
				space[i] = 0;
			} else {
				space[maxspace - 1] = 0;
			}
			uadecore_send_debug(ctx, "reply to score: %s (total len %d)", space, len);
		} while (0);
		uade_put_long(0x20C, len, ctx);
		break;

	case AMIGAMSG_START_OUTPUT:
		ctx->uade.uadecore_audio_output = 1;
		break;

	case AMIGAMSG_RESERVED_0:
		/* TODO: Remove if not necessary in the future */
		uadecore_send_debug(ctx, "Test message %d", amigamsg);
		break;

	case AMIGAMSG_STATE_DETECTION_INIT:
		uade_state_detection_init(amiga_get_u32(0x204, ctx),
					  amiga_get_u32(0x208, ctx),
					  ctx);
		break;

	case AMIGAMSG_STATE_DETECTION_STEP:
		x = uade_state_detection_step(ctx);
		uade_put_long(0x204, x, ctx);
		break;

	case AMIGAMSG_SONG_END_HELPER_STEP:
		if (!ctx->uade.song_end_helper)
			break;
		size = amiga_get_u32(0x204, ctx);
		if (size == 0) {
			uade_binary_deduper_reset(ctx->uade.song_end_helper);
		} else if (size > 64) {
			fprintf(stderr, "Invalid song end helper size: %u\n",
				size);
			break;
		}

		char *data = (char *) get_real_address(0x208, ctx);
		/* Uncomment this to debug position data based looping detection */
		/* print_mem(data, size); */
		x = uade_binary_deduper_add(ctx->uade.song_end_helper, data, size);
		/* Signal song end when x == 0 by writing value 1 */
		uade_put_long(0x204, x == 0, ctx);
		break;

	case AMIGAMSG_TEST_LOGGING:
		if (strlen((const char *)get_real_address(0x204, ctx)) == 0) {
			fprintf(stderr, "uadecore: Invalid zero length "
				"log\n");
		} else {
			uadecore_logging_str((char *) get_real_address(0x204, ctx), ctx);
		}
		break;

	default:
		fprintf(stderr,"uadecore: Unknown message from score (%d)\n",
			amigamsg);
		break;
	}
}


void uadecore_handle_r_state(struct uae_ctx *ctx)
{
	uint8_t space[UADE_MAX_MESSAGE_SIZE];
	struct uade_msg *um = (struct uade_msg *) space;
	int ret;
	uint32_t x, y;

	while (1) {

		ret = uade_receive_message(um, sizeof(space), &ctx->uade.ipc);
		if (ret == 0) {
			/*
			 * Terminate uadecore when libuade closes the control socket.
			 * This is the usual (intended) place where uadecore terminates itself.
			 */
			exit(0);
		} else if (ret < 0) {
			fprintf(stderr, "uadecore: Error on input. Exiting with error.\n");
			exit(1);
		}

		if (um->msgtype == UADE_COMMAND_TOKEN)
			break;

		switch (um->msgtype) {

		case UADE_COMMAND_ACTIVATE_DEBUGGER:
			fprintf(stderr, "uadecore: Received activate debugger message.\n");
			activate_debugger(ctx);
			ctx->uade.uadecore_debug = 1;
			break;

		case UADE_COMMAND_CHANGE_SUBSONG:
			if (uade_parse_u32_message(&x, um)) {
				fprintf(stderr, "uadecore: Invalid size with change subsong.\n");
				exit(1);
			}
			change_subsong(x, ctx);
			break;

		case UADE_COMMAND_FILTER:
			if (uade_parse_two_u32s_message(&x, &y, um)) {
				fprintf(stderr, "uadecore: Invalid size with filter command\n");
				exit(1);
			}
			audio_set_filter(x, y, ctx);
			break;

		case UADE_COMMAND_IGNORE_CHECK:
			/* override bit for sound format checking */
			uade_put_long(SCORE_FORCE, 1, ctx);
			break;

		case UADE_COMMAND_SET_FREQUENCY:
			if (uade_parse_u32_message(&x, um)) {
				fprintf(stderr, "Invalid frequency message size: %u\n", um->size);
				exit(1);
			}
			set_sound_freq(x, ctx);
			break;

		case UADE_COMMAND_SET_MUTE_MASK:
			if (uade_parse_u32_message(&x, um)) {
				fprintf(stderr,	"uadecore: Invalid write "
					"mute mask message\n");
				exit(1);
			}
			audio_set_mutemask(x, ctx);
			break;

		case UADE_COMMAND_SET_PLAYER_OPTION:
			uade_check_fix_string(um, 256);
			add_ep_option((char *) um->data, ctx);
			break;

		case UADE_COMMAND_SET_RESAMPLING_MODE:
			uade_check_fix_string(um, 16);
			audio_set_resampler((char *) um->data, ctx);
			break;

		case UADE_COMMAND_SET_WRITE_AUDIO_FD:
			if (uade_parse_u32_message(&x, um)) {
				fprintf(stderr,	"uadecore: Invalid write "
					"audio fd message\n");
				exit(1);
			}
			audio_set_write_audio_fd(x, ctx);
			break;

		case UADE_COMMAND_SET_WRITE_AUDIO_FNAME:
			// TODO: Fix path name string sizes for all messages
			uade_check_fix_string(um, UADE_MAX_PATH_LEN);
			audio_set_write_audio_fname((char *) um->data, ctx);
			break;

		case UADE_COMMAND_SPEED_HACK:
			ctx->uade.uadecore_time_critical = 1;
			break;

		case UADE_COMMAND_READ:
			if (ctx->uade.uadecore_read_size != 0) {
				fprintf(stderr, "uadecore: Read not allowed when uadecore_read_size > 0.\n");
				exit(1);
			}
			if (uade_parse_u32_message(&x, um)) {
				fprintf(stderr, "uadecore: Invalid size on read command.\n");
				exit(1);
			}
			if (x == 0 || x > MAX_SOUND_BUF_SIZE || (x & 3) != 0) {
				fprintf(stderr,	"uadecore: Invalid read size: "
					"%u\n", x);
				exit(1);
			}
			ctx->uade.uadecore_read_size = x;
			break;

		case UADE_COMMAND_REBOOT:
			ctx->uade.uadecore_reboot = 1;
			break;

		case UADE_COMMAND_SET_NTSC:
			fprintf(stderr, "\nuadecore: Changing to NTSC mode.\n");
			uadecore_set_ntsc(1, ctx);
			break;

		case UADE_COMMAND_SONG_END_NOT_POSSIBLE:
			uadecore_set_automatic_song_end(0, ctx);
			break;

		case UADE_COMMAND_SET_SUBSONG:
			if (uade_parse_u32_message(&x, um)) {
				fprintf(stderr, "uadecore: Invalid size on set subsong command.\n");
				exit(1);
			}
			uade_put_long(SCORE_SET_SUBSONG, 1, ctx);
			uade_put_long(SCORE_SUBSONG, x, ctx);
			break;

		case UADE_COMMAND_USE_TEXT_SCOPE:
			audio_use_text_scope(ctx);
			break;

		default:
			fprintf(stderr, "uadecore: Received invalid command %d\n", um->msgtype);
			exit(1);
		}
	}
}


void uadecore_option(int argc, char **argv, struct uae_ctx *ctx)
{
  int i, j;
  char **s_argv;
  int s_argc;
  int cfg_loaded = 0;
  char optionsfile[PATH_MAX];
  int ret;
  int in_fd = -1;
  int out_fd = -1;
  char *endptr;

  /* network byte order is the big endian order */
  ctx->uade.big_endian = (htonl(0x1234) == 0x1234);

  memset(&ctx->uade.song, 0, sizeof(ctx->uade.song));

  s_argv = malloc(sizeof(argv[0]) * (argc + 1));
  if (!s_argv) {
    fprintf (stderr, "uadecore: Out of memory for command line parsing.\n");
    exit(1);
  }
  s_argc = 0;
  s_argv[s_argc++] = argv[0];

  for (i = 1; i < argc;) {

    j = i;

    /* if argv[i] begins with '-', see if it is a switch that we should
       handle here. */
    
    if (argv[i][0] == '-') {

      if (!strcmp(argv[i], "--help") || !strcmp(argv[i], "-h") || !strcmp(argv[i], "-help")) {
	uade_print_help(OPTION_HELP, argv[0]);
	exit(0);

      } else if (!strcmp(argv[i], "-i")) {
	if ((i + 1) >= argc) {
	  fprintf(stderr, "uadecore: %s parameter missing\n", argv[i]);
	  uade_print_help(OPTION_ILLEGAL_PARAMETERS, argv[0]);
	  exit(1);
	}
	in_fd = strtol(argv[i + 1], &endptr, 10);
	if (in_fd < 0 || *endptr != 0) {
		fprintf(stderr, "uadecore: Invalid -i parameter: %s\n",
			argv[i + 1]);
		exit(1);
	}
	i += 2;

      } else if (!strcmp(argv[i], "-o")) {
	if ((i + 1) >= argc) {
	  fprintf(stderr, "uadecore: %s parameter missing\n", argv[i]);
	  uade_print_help(OPTION_ILLEGAL_PARAMETERS, argv[0]);
	  exit(1);
	}
	out_fd = strtol(argv[i + 1], &endptr, 10);
	if (out_fd < 0 || *endptr != 0) {
		fprintf(stderr, "uadecore: Invalid -o parameter: %s\n",
			argv[i + 1]);
		exit(1);
	}
	i += 2;

      } else if (!strcmp(argv[i], "--")) {
	for (i = i + 1; i < argc ; i++)
	  s_argv[s_argc++] = argv[i];
	break;
      }
    }

    if (i == j) {
      s_argv[s_argc++] = argv[i];
      i++;
    }
  }
  s_argv[s_argc] = NULL;

  if (in_fd < 0 || out_fd < 0) {
	  fprintf(stderr, "uadecore: Must have -i and -o parameters\n");
	  exit(1);
  }

  uade_set_peer(&ctx->uade.ipc, 0, in_fd, out_fd);

  ret = uade_receive_string(optionsfile, UADE_COMMAND_CONFIG, sizeof(optionsfile), &ctx->uade.ipc);
  if (ret == 0) {
    fprintf(stderr, "uadecore: No config file passed as a message.\n");
    exit(1);
  } else if (ret < 0) {
    fprintf(stderr, "uadecore: Invalid input. Expected a config file.\n");
    exit(1);
  }

  /* use the config file provided with a message, if '-config' option
     was not given */
  if (!cfg_loaded) {
    if (cfgfile_load (ctx->uademain.currprefs, optionsfile) == 0) {
      fprintf(stderr, "uadecore: Could not load uaerc (%s).\n", optionsfile);
      exit(1);
    }
  }

  free(s_argv);

  ctx->uade.song_end_helper = uade_binary_deduper_create();

  ctx->uade.uadecore_reboot = 1;
}


static void uade_print_help(enum print_help problemcode, char *progname)
{
  switch (problemcode) {
  case OPTION_HELP:
    /* just for printing help */
    break;
  case OPTION_ILLEGAL_PARAMETERS:
    fprintf(stderr, "uadecore: Invalid parameters.\n\n");
    break;
  case OPTION_NO_SONGS:
    fprintf(stderr, "uadecore: No songs given as parameters.\n\n");
    break;
  default:
    fprintf(stderr, "uadecore: Unknown error.\n");
    break;
  }
  fprintf(stderr, "UADE usage:\n");
  fprintf(stderr, " %s [OPTIONS]\n\n", progname);

  fprintf(stderr, " options:\n");
  fprintf(stderr, " -h\t\tPrint help\n");
  fprintf(stderr, " -i file\tSet input source ('filename' or 'fd://number')\n");
  fprintf(stderr, " -o file\tSet output destination ('filename' or 'fd://number'\n");
  fprintf(stderr, "\n");
  fprintf(stderr, "This tool should not be run from the command line. This is for internal use\n");
  fprintf(stderr, "of other programs.\n");
}

/* this is called for each played song from newcpu.c/m68k_reset() */
void uadecore_reset(struct uae_ctx *ctx)
{
  int relocaddr;
  int modaddr;
  int len;
  FILE *file;
  int bytesread;
  struct uade_file *player;
  struct uade_file *module;

  int ret;

  if (ctx->uade.uadecore_has_been_booted) {
	  uae_u8 *guard = get_real_address(SUPER_STACK_ADDR, ctx);
	  if (memcmp(guard, "WALL", 4)) {
		  fprintf(stderr, "Warning: Supervisor stack may have been "
			  "breached.\n");
	  }
	  guard = get_real_address(USER_STACK_ADDR, ctx);
	  if (memcmp(guard, "WALL", 4)) {
		  fprintf(stderr, "Warning: User stack may have been "
			  "breached possibly by the supervisor stack.\n");
	  }
  }

  invalidate_amiga_file_cache(ctx);

 nextsong:

  /*
   * IMPORTANT:
   * It seems that certain players don't work totally reliably if memory
   * contains trash from previous songs. To be certain that each song is
   * played from the same initial state of emulator we clear the memory
   * from 0x0 to 'highmem' each time a new song is played
   */
  ctx->uade.highmem = 0;

  while (ctx->uade.highmem < 0x800000) {
	  if (!valid_address(0, ctx->uade.highmem + 0x10000, ctx))
		  break;
	  ctx->uade.highmem += 0x10000;
  }
  if (ctx->uade.highmem < 0x80000) {
	  fprintf(stderr, "uadecore: There must be at least 512 KiB of amiga "
		  "memory (%d bytes found).\n", ctx->uade.highmem);
	  exit(1);
  }
  if (ctx->uade.highmem < 0x200000) {
	  fprintf(stderr, "uadecore: Warning: highmem == 0x%x (< 0x200000)!\n",
		  ctx->uade.highmem);
  }

  memset(get_real_address(0, ctx), 0, ctx->uade.highmem);

  ctx->uade.song.cur_subsong = ctx->uade.song.min_subsong = ctx->uade.song.max_subsong = 0;

  ret = uade_receive_string(ctx->uade.song.scorename, UADE_COMMAND_SCORE,
			    sizeof(ctx->uade.song.scorename), &ctx->uade.ipc);
  if (ret == 0) {
    exit(0);
  } else if (ret < 0) {
    fprintf(stderr, "uadecore: Invalid input. Expected score name.\n");
    exit(1);
  }

  player = NULL;
  module = NULL;

  /* Get eagleplayer from libuade */
  player = uade_receive_file(&ctx->uade.ipc);
  if (player == NULL || player->data == NULL) {
	  fprintf(stderr, "uadecore: Invalid input. Expected player.\n");
	  exit(1);
  }
  if (player->name == NULL) {
	  strlcpy(ctx->uade.song.playername, "no-player-name", sizeof ctx->uade.song.playername);
  } else {
	  strlcpy(ctx->uade.song.playername, player->name, sizeof ctx->uade.song.playername);
  }

  /* Get module from libuade */
  module = uade_receive_file(&ctx->uade.ipc);
  if (module == NULL) {
	  fprintf(stderr, "uadecore: Invalid input. Expected module.\n");
	  exit(1);
  }
  if (module->name != NULL)
	  strlcpy(ctx->uade.song.modulename, module->name, sizeof ctx->uade.song.modulename);
  else
	  strlcpy(ctx->uade.song.modulename, "no-module-name", sizeof ctx->uade.song.modulename);

  uadecore_set_automatic_song_end(1, ctx);

  uade_put_long(SCORE_EXEC_DEBUG, ctx->uade.execdebug ? 0x12345678 : 0, ctx);
  uade_put_long(SCORE_MODULECHANGE, ctx->uade.disable_modulechange, ctx);

  bytesread = uade_safe_copy(PLAYER_ADDR, player->data, player->size, ctx);
  if (bytesread == 0) {
	  fprintf(stderr, "uadecore: Can not do safe copy for player\n");
	  goto skiptonextsong;
  }

  uade_file_free(player);
  player = NULL;

  /* set player executable address for relocator */
  uade_put_long(SCORE_PLAYER_ADDR, PLAYER_ADDR, ctx);
  len = calc_reloc_size(
	  (uae_u32 *) get_real_address(PLAYER_ADDR, ctx),
	  (uae_u32 *) get_real_address(PLAYER_ADDR + bytesread, ctx),
	  ctx);
  if (!len) {
    fprintf(stderr, "uadecore: Problem with reloc calculation.\n");
    goto skiptonextsong;
  }
  relocaddr  = ((PLAYER_ADDR + bytesread) & 0x7FFFF000) + 0x4000;
  /* + 0x4000 for hippel coso (wasseremu) */
  modaddr = ((relocaddr + len) & 0x7FFFF000) + 0x2000;

  if (modaddr <= relocaddr) {
    /* this is very bad because sound core memory allocation will fail */
    fprintf(stderr, "uadecore: Warning: modaddr <= relocaddr: 0x%x <= 0x%x\n", modaddr, relocaddr);
  }

  uade_put_long(SCORE_RELOC_ADDR, relocaddr, ctx);  /*address for relocated player*/
  uade_put_long(SCORE_MODULE_ADDR, modaddr, ctx);   /* set module address */
  uade_put_long(SCORE_MODULE_LEN, 0, ctx);          /* set module size to zero */
  uade_put_long(SCORE_MODULE_NAME_ADDR, 0, ctx);    /* mod name address pointer */

  /* Load the module, if available */
  if (module->data != NULL) {
	  bytesread = uade_safe_copy(modaddr, module->data, module->size, ctx);
	  if (bytesread == 0) {
		  fprintf(stderr, "uadecore: Module safe copy failed\n");
		  goto skiptonextsong;
	  }

	  uade_put_long(SCORE_MODULE_LEN, bytesread, ctx);

	  if (!valid_address(MODULE_NAME_ADDR, strlen(ctx->uade.song.modulename) + 1, ctx)) {
		  fprintf(stderr, "uadecore: Invalid address for modulename.\n");
		  goto skiptonextsong;
	  }

	  strlcpy((char *) get_real_address(MODULE_NAME_ADDR, ctx), ctx->uade.song.modulename, 1024);
	  uade_put_long(SCORE_MODULE_NAME_ADDR, MODULE_NAME_ADDR, ctx);
  } else {
	  if (!valid_address(MODULE_NAME_ADDR, strlen(ctx->uade.song.playername) + 1, ctx)) {
		  fprintf(stderr, "uadecore: Invalid address for playername.\n");
		  goto skiptonextsong;
	  }

	  strlcpy((char *) get_real_address(MODULE_NAME_ADDR, ctx), ctx->uade.song.playername, 1024);
	  uade_put_long(SCORE_MODULE_NAME_ADDR, MODULE_NAME_ADDR, ctx);
  }

  uade_file_free(module);
  module = NULL;

  /* load sound core (score) */
  if ((file = fopen(ctx->uade.song.scorename, "rb"))) {
    bytesread = uade_safe_load(SCORE_ADDR, file, ctx->uade.highmem - SCORE_ADDR, ctx);
    fclose(file);
  } else {
    fprintf (stderr, "uadecore: Can not load score (%s).\n", ctx->uade.song.scorename);
    goto skiptonextsong;
  }

  m68k_areg(ctx->newcpu.regs, 7) = SCORE_ADDR;
  m68k_setpc(SCORE_ADDR, ctx);

  /* obey player format checking */
  uade_put_long(SCORE_FORCE, 0, ctx);
  /* set default subsong */
  uade_put_long(SCORE_SET_SUBSONG, 0, ctx);
  uade_put_long(SCORE_SUBSONG, 0, ctx);
  /* set PAL mode */
  uadecore_set_ntsc(0, ctx);

  /* pause bits (don't care!), for debugging purposes only */
  uade_put_long(SCORE_PREPAUSE, 0, ctx);
  uade_put_long(SCORE_POSTPAUSE, 0, ctx);

  /* set user and supervisor stack pointers */
  uade_put_long(SCORE_USER_STACK, USER_STACK_ADDR, ctx);
  uade_put_long(SCORE_SUPER_STACK, SUPER_STACK_ADDR, ctx);

  /* no message for score */
  uade_put_long(SCORE_INPUT_MSG, 0, ctx);

  if ((USER_STACK_ADDR - (SCORE_ADDR + bytesread)) < 0x1000)
	  fprintf(stderr, "uadecore: Amiga stack overrun warning.\n");

  flush_sound(ctx);

  /* note that speed_hack can be negative (meaning that uade never uses
     speed hack, even if it's requested by the amiga player)! */
  ctx->uade.uadecore_time_critical = 0;
  if (ctx->uade.speed_hack > 0) {
    ctx->uade.uadecore_time_critical = 1;
  }

  ctx->uade.uadecore_reboot = 0;

  ctx->uade.uadecore_audio_output = 0;
  ctx->uade.uadecore_audio_start_slow = 0;
  ctx->uade.uadecore_audio_skip = 0;

  ctx->uade.old_ledstate = ctx->cia.gui_ledstate;

  if (uade_receive_short_message(UADE_COMMAND_TOKEN, &ctx->uade.ipc)) {
    fprintf(stderr, "uadecore: Can not receive token in uade_reset().\n");
    exit(1);
  }

  if (uade_send_short_message(UADE_REPLY_CAN_PLAY, &ctx->uade.ipc)) {
    fprintf(stderr, "uadecore: Can not send 'CAN_PLAY' reply.\n");
    exit(1);
  }
  if (uade_send_short_message(UADE_COMMAND_TOKEN, &ctx->uade.ipc)) {
    fprintf(stderr, "uadecore: Can not send token from uade_reset().\n");
    exit(1);
  }

  set_sound_freq(UADE_DEFAULT_FREQUENCY, ctx);
  ctx->uade.epoptionsize = 0;

  if (ctx->uade.song_end_helper != NULL)
	  uade_binary_deduper_reset(ctx->uade.song_end_helper);

  ctx->uade.uadecore_has_been_booted = 1;
  return;

 skiptonextsong:
  uade_file_free(player);
  player = NULL;
  uade_file_free(module);
  module = NULL;

  fprintf(stderr, "uadecore: Can not play. Reboot.\n");

  if (uade_receive_short_message(UADE_COMMAND_TOKEN, &ctx->uade.ipc)) {
    fprintf(stderr, "uadecore: Can not receive token in uade_reset().\n");
    exit(1);
  }

  if (uade_send_short_message(UADE_REPLY_CANT_PLAY, &ctx->uade.ipc)) {
    fprintf(stderr, "uadecore: Can not send 'CANT_PLAY' reply.\n");
    exit(1);
  }
  if (uade_send_short_message(UADE_COMMAND_TOKEN, &ctx->uade.ipc)) {
    fprintf(stderr, "uadecore: Can not send token from uade_reset().\n");
    exit(1);
  }
  goto nextsong;
}


static void uade_put_long(int addr, int val, struct uae_ctx *ctx)
{
	uae_u32 *p;
	if (!valid_address(addr, 4, ctx)) {
		fprintf(stderr, "uadecore: Invalid uade_put_long (0x%x).\n", addr);
		return;
	}
	p = (uae_u32 *) get_real_address(addr, ctx);
	*p = htonl(val);
}

static int uade_safe_load(int dst, FILE *file, int maxlen, struct uae_ctx *ctx)
{
  char buf[UADE_SAFE_BUFSIZE];
  int nbytes, len, off;

  len = UADE_SAFE_BUFSIZE;
  off = 0;

  while (maxlen > 0) {

    if (maxlen < UADE_SAFE_BUFSIZE)
      len = maxlen;

    nbytes = fread(buf, 1, len, file);
    if (!nbytes)
      break;

    if (!valid_address(dst + off, nbytes, ctx)) {
      fprintf(stderr, "uadecore: Invalid load range [%x,%x).\n", dst + off, dst + off + nbytes);
      break;
    }

    memcpy(get_real_address(dst + off, ctx), buf, nbytes);
    off += nbytes;
    maxlen -= nbytes;
  }

  /* find out how much would have been read even if maxlen was violated */
  while ((nbytes = fread(buf, 1, UADE_SAFE_BUFSIZE, file)))
    off += nbytes;

  return off;
}


void uadecore_send_message_to_amiga(int msgtype, struct uae_ctx *ctx)
{
	uade_put_long(SCORE_INPUT_MSG, msgtype, ctx);
}


void uadecore_set_ntsc(int usentsc, struct uae_ctx *ctx)
{
	uade_put_long(SCORE_NTSC, usentsc, ctx);
}


void uadecore_set_automatic_song_end(int song_end_possible, struct uae_ctx *ctx)
{
	uade_put_long(SCORE_HAVE_SONGEND, song_end_possible, ctx);
}


/* if kill_it is zero, uade may switch to next subsong. if kill_it is non-zero
   uade will always switch to next song (if any) */
void uadecore_song_end(char *reason, int kill_it, struct uae_ctx *ctx)
{
	uint8_t space[sizeof(struct uade_msg) + 8 + 256];
	struct uade_msg *um = (struct uade_msg *) space;
	int tailbytes = ((intptr_t) ctx->sound.sndbufpt) - ((intptr_t) ctx->sound.sndbuffer);
	um->msgtype = UADE_REPLY_SONG_END;
	write_be_u32(um->data, tailbytes);
	write_be_u32(um->data + 4, kill_it);
	strlcpy((char *) um->data + 8, reason, 256);
	um->size = 8 + strlen(reason) + 1;
	if (uade_send_message(um, &ctx->uade.ipc)) {
		fprintf(stderr, "uadecore: Could not send song end message.\n");
		exit(1);
	}
	/*
	 * If audio_output is zero (and thus the client is waiting for the
	 * first data block from this song), then start audio output so that
	 * the clients first sound finishes ASAP and we can go to the next
	 * subsong. uade must finish the pending sound data request (for the
	 * client) even if the sound core crashed.
	 */
	ctx->uade.uadecore_audio_output = 1;
}

void uadecore_swap_buffer_bytes(void *data, int bytes)
{
  uae_u8 *buf = (uae_u8 *) data;
  uae_u8 sample;
  int i;
  assert((bytes % 2) == 0);
  for (i = 0; i < bytes; i += 2) {
    sample = buf[i + 0];
    buf[i + 0] = buf[i + 1];
    buf[i + 1] = sample;
  }
}

/* check if string is on a safe zone */
static int uade_valid_string(uae_u32 address, struct uae_ctx *ctx)
{
	while (valid_address(address, 1, ctx)) {
		if (* ((uae_u8 *) get_real_address(address, ctx)) == 0)
			return 1;
		address++;
	}
	fprintf(stderr, "uadecore: Invalid string at 0x%x.\n", address);
	return 0;
}
