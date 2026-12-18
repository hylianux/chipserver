 /*
  * UAE - The Un*x Amiga Emulator
  *
  * memory management
  *
  * Copyright 1995 Bernd Schmidt
  */

/* Enabling this adds one additional native memory reference per 68k memory
 * access, but saves one shift (on the x86). Enabling this is probably
 * better for the cache. My favourite benchmark (PP2) doesn't show a
 * difference, so I leave this enabled. */

#include "uae_ctx.h"

#undef DIRECT_MEMFUNCS_SUCCESSFUL
#include "machdep/maccess.h"

#ifndef CAN_MAP_MEMORY
#undef USE_COMPILER
#endif

#define kickmem_size 0x080000

#define chipmem_start 0x00000000
#define bogomem_start 0x00C00000
#define a3000mem_start 0x07000000
#define kickmem_start 0x00F80000

extern addrbank chipmem_bank;
extern addrbank kickmem_bank;
extern addrbank custom_bank;
extern addrbank clock_bank;
extern addrbank cia_bank;

/* Default memory access functions */

extern int default_check(uaecptr addr, uae_u32 size, struct uae_ctx *ctx) REGPARAM;
extern uae_u8 *default_xlate(uaecptr addr, struct uae_ctx *ctx) REGPARAM;

#define bankindex(addr) (((uaecptr)(addr)) >> 16)

#define get_mem_bank(addr, ctx) (*ctx->memory.mem_banks[bankindex(addr)])
#define put_mem_bank(addr, b, ctx) (ctx->memory.mem_banks[bankindex(addr)] = (b))

extern void memory_init(struct uae_ctx *ctx);
extern void map_banks(addrbank *bank, int first, int count, struct uae_ctx *ctx);

#ifndef NO_INLINE_MEMORY_ACCESS

#define longget(addr, ctx) (call_mem_get_func(get_mem_bank(addr, ctx).lget, addr, ctx))
#define wordget(addr, ctx) (call_mem_get_func(get_mem_bank(addr, ctx).wget, addr, ctx))
#define byteget(addr, ctx) (call_mem_get_func(get_mem_bank(addr, ctx).bget, addr, ctx))
#define longput(addr, l, ctx) (call_mem_put_func(get_mem_bank(addr, ctx).lput, addr, l, ctx))
#define wordput(addr, w, ctx) (call_mem_put_func(get_mem_bank(addr, ctx).wput, addr, w, ctx))
#define byteput(addr, b, ctx) (call_mem_put_func(get_mem_bank(addr, ctx).bput, addr, b, ctx))

#else

extern uae_u32 alongget(uaecptr addr, struct uae_ctx *ctx);
extern uae_u32 awordget(uaecptr addr, struct uae_ctx *ctx);
extern uae_u32 longget(uaecptr addr, struct uae_ctx *ctx);
extern uae_u32 wordget(uaecptr addr, struct uae_ctx *ctx);
extern uae_u32 byteget(uaecptr addr, struct uae_ctx *ctx);
extern void longput(uaecptr addr, uae_u32 l, struct uae_ctx *ctx);
extern void wordput(uaecptr addr, uae_u32 w, struct uae_ctx *ctx);
extern void byteput(uaecptr addr, uae_u32 b, struct uae_ctx *ctx);

#endif

#ifndef MD_HAVE_MEM_1_FUNCS

#define longget_1 longget
#define wordget_1 wordget
#define byteget_1 byteget
#define longput_1 longput
#define wordput_1 wordput
#define byteput_1 byteput

#endif

static inline uae_u32 get_long(uaecptr addr, struct uae_ctx *ctx)
{
    return longget_1(addr, ctx);
}
static inline uae_u32 get_word(uaecptr addr, struct uae_ctx *ctx)
{
    return wordget_1(addr, ctx);
}
static inline uae_u32 get_byte(uaecptr addr, struct uae_ctx *ctx)
{
    return byteget_1(addr, ctx);
}
static inline void put_long(uaecptr addr, uae_u32 l, struct uae_ctx *ctx)
{
    longput_1(addr, l, ctx);
}
static inline void put_word(uaecptr addr, uae_u32 w, struct uae_ctx *ctx)
{
    wordput_1(addr, w, ctx);
}
static inline void put_byte(uaecptr addr, uae_u32 b, struct uae_ctx *ctx)
{
    byteput_1(addr, b, ctx);
}

static inline uae_u8 *get_real_address(uaecptr addr, struct uae_ctx *ctx)
{
    return get_mem_bank(addr, ctx).xlateaddr(addr, ctx);
}

static inline int valid_address(uaecptr addr, uae_u32 size, struct uae_ctx *ctx)
{
    return get_mem_bank(addr, ctx).check(addr, size, ctx);
}
