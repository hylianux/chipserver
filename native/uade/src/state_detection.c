/*
 * A work-in-progress state detection module.
 *
 * This module is disabled by default, unless "UADE_STATE_DETECTION equ 1" is
 * set in amigasrc/score/config.i.
 */
#include "sysconfig.h"
#include "sysdeps.h"
#include "memory.h"
#include "state_detection.h"

#include "frontends/common/md5.h"
#include "frontends/common/md5.c"

#include <string.h>

#include "zakalwe/array.h"
#include "zakalwe/map.h"
#include "zakalwe/mem.h"

static int binary_cmp(const void *x, const void *y)
{
        return memcmp(x, y, 16);
}

Z_MAP_PROTOTYPE(binary_key_map, void *, int, binary_cmp)
Z_ARRAY_PROTOTYPE(index_array, unsigned int)

struct digest {
	unsigned char digest[16];
};

struct state_detection {
	struct binary_key_map *state_map;
	struct index_array index_array;

	uae_u32 addr;
	uae_u32 size;
	int frame;
	unsigned char *memory;
	unsigned int *memory_mod_counter;
	struct digest last_digest;
};


static void print_digest(const unsigned char digest[16])
{
	size_t i;
	for (i = 0; i < 16; i++) {
		fprintf(stderr, "%.2x ", digest[i]);
	}
}

void uade_state_detection_init(const uae_u32 addr, const uae_u32 size,
			       struct uae_ctx *ctx)
{
	if (ctx->state_detection == NULL) {
		ctx->state_detection = z_calloc_target(ctx->state_detection);
		z_assert(ctx->state_detection != NULL);
	}

	if (!valid_address(addr, size, ctx)) {
		fprintf(stderr, "uadecore: state_detection invalid address "
			"range 0x%x 0x%x\n", addr, size);
		return;
	}
	ctx->state_detection->addr = addr;
	ctx->state_detection->size = size;

	fprintf(stderr, "TODO: Free all keys of state_map, or add a "
		"helper into libzakalwe.");
	binary_key_map_free(ctx->state_detection->state_map);

	ctx->state_detection->state_map = binary_key_map_create();

	ctx->state_detection->memory = z_malloc_or_die(ctx->state_detection->size);
	memcpy(ctx->state_detection->memory, get_real_address(ctx->state_detection->addr, ctx), ctx->state_detection->size);

	ctx->state_detection->memory_mod_counter = z_calloc_or_die(
		ctx->state_detection->size,
		sizeof(ctx->state_detection->memory_mod_counter[0]));
	ctx->state_detection->frame = -1;
	index_array_init(&ctx->state_detection->index_array);

	ctx->state_detection->last_digest = (struct digest) {};
}

int uade_state_detection_step(struct uae_ctx *ctx)
{
	unsigned char *addr;
	uade_MD5_CTX md5ctx;
	struct digest digest;

	if (ctx->state_detection == NULL) {
		fprintf(stderr, "uade_state_detection_init() not called\n");
		return 0;
	}

	addr = get_real_address(ctx->state_detection->addr, ctx);
	ctx->state_detection->frame++;

	fprintf(stderr, "t %f\n", ctx->state_detection->frame / 50.0);

	for (unsigned int i = 0; i < ctx->state_detection->size; i++) {
		if (addr[i] != ctx->state_detection->memory[i]) {
			ctx->state_detection->memory[i] = addr[i];
			ctx->state_detection->memory_mod_counter[i]++;
		}
	}

	if (ctx->state_detection->frame == 50) {
		memset(ctx->state_detection->memory_mod_counter, 0,
		       sizeof(ctx->state_detection->memory_mod_counter[0]) * ctx->state_detection->size);
	} else if (ctx->state_detection->frame == 1050) {
		for (unsigned int i = 0; i < ctx->state_detection->size; i++) {
			if (ctx->state_detection->memory_mod_counter[i] >= 2 &&
			    ctx->state_detection->memory_mod_counter[i] < 200) {
				fprintf(stderr, "%x changed %u times\n",
					ctx->state_detection->addr + i, ctx->state_detection->memory_mod_counter[i]);
				z_assert(index_array_append(&ctx->state_detection->index_array, i));
			}
		}
		fprintf(stderr, "ind len %zu\n",
			index_array_len(&ctx->state_detection->index_array));
	}

	if (ctx->state_detection->frame >= 1050) {
		struct index_array_iter iter;

		uade_MD5Init(&md5ctx);

		z_array_for_each(index_array, &ctx->state_detection->index_array, &iter) {
			uade_MD5Update(&md5ctx, &addr[iter.value], 1);
		}

		uade_MD5Final(digest.digest, &md5ctx);

		// Only lookup digest if it has changed
		int digest_changed = (memcmp(digest.digest, ctx->state_detection->last_digest.digest,
					     sizeof(digest.digest)) != 0);
		if (digest_changed &&
		    binary_key_map_has(ctx->state_detection->state_map, digest.digest)) {
			fprintf(stderr, "state detection end: ");
			print_digest(digest.digest);
			fprintf(stderr, "\n");
			return 1;
		}
		ctx->state_detection->last_digest = digest;
	}

	void *key = z_malloc_or_die(sizeof(digest.digest));
	memcpy(key, digest.digest, sizeof(digest.digest));
	z_assert(binary_key_map_set(ctx->state_detection->state_map, key, 1));

	return 0;
}
