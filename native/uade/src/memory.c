 /*
  * UAE - The Un*x Amiga Emulator
  *
  * Memory management
  *
  * (c) 1995 Bernd Schmidt
  */

#include "sysconfig.h"
#include "sysdeps.h"

#include "options.h"
#include "uae.h"
#include "memory.h"

#include "uadectl.h"

#ifdef NO_INLINE_MEMORY_ACCESS
inline uae_u32 longget (uaecptr addr)
{
    return call_mem_get_func (get_mem_bank (addr).lget, addr);
}
inline uae_u32 wordget (uaecptr addr)
{
    return call_mem_get_func (get_mem_bank (addr).wget, addr);
}
inline uae_u32 byteget (uaecptr addr)
{
    return call_mem_get_func (get_mem_bank (addr).bget, addr);
}
inline void longput (uaecptr addr, uae_u32 l)
{
    call_mem_put_func (get_mem_bank (addr).lput, addr, l);
}
inline void wordput (uaecptr addr, uae_u32 w)
{
    call_mem_put_func (get_mem_bank (addr).wput, addr, w);
}
inline void byteput (uaecptr addr, uae_u32 b)
{
    call_mem_put_func (get_mem_bank (addr).bput, addr, b);
}
#endif

/* A dummy bank that only contains zeros */

static uae_u32 dummy_lget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static uae_u32 dummy_wget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static uae_u32 dummy_bget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static void dummy_lput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
static void dummy_wput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
static void dummy_bput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
static int dummy_check (uaecptr addr, uae_u32 size, struct uae_ctx *ctx) REGPARAM;

static uae_u32 REGPARAM2 dummy_lget (uaecptr addr, struct uae_ctx *ctx)
{
    if (ctx->uademain.currprefs->illegal_mem)
	write_log ("Illegal lget at %08lx\n", addr);

    return 0;
}

static uae_u32 REGPARAM2 dummy_wget (uaecptr addr, struct uae_ctx *ctx)
{
    if (ctx->uademain.currprefs->illegal_mem)
	write_log ("Illegal wget at %08lx\n", addr);

    return 0;
}

static uae_u32 REGPARAM2 dummy_bget (uaecptr addr, struct uae_ctx *ctx)
{
    if (ctx->uademain.currprefs->illegal_mem)
	write_log ("Illegal bget at %08lx\n", addr);

    return 0;
}

static void REGPARAM2 dummy_lput (uaecptr addr, uae_u32 l, struct uae_ctx *ctx)
{
    if (ctx->uademain.currprefs->illegal_mem)
	write_log ("Illegal lput at %08lx\n", addr);
}
static void REGPARAM2 dummy_wput (uaecptr addr, uae_u32 w, struct uae_ctx *ctx)
{
    if (ctx->uademain.currprefs->illegal_mem)
	write_log ("Illegal wput at %08lx\n", addr);
}
static void REGPARAM2 dummy_bput (uaecptr addr, uae_u32 b, struct uae_ctx *ctx)
{
    if (ctx->uademain.currprefs->illegal_mem)
	write_log ("Illegal bput at %08lx\n", addr);
}

static int REGPARAM2 dummy_check (uaecptr addr, uae_u32 size, struct uae_ctx *ctx)
{
    if (ctx->uademain.currprefs->illegal_mem)
	write_log ("Illegal check at %08lx\n", addr);

    return 0;
}

/* A3000 "motherboard resources" bank.  */
static uae_u32 mbres_lget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static uae_u32 mbres_wget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static uae_u32 mbres_bget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static void mbres_lput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
static void mbres_wput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
static void mbres_bput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
static int mbres_check (uaecptr addr, uae_u32 size, struct uae_ctx *ctx) REGPARAM;

static uae_u32 REGPARAM2 mbres_lget (uaecptr addr, struct uae_ctx *ctx)
{
    if (ctx->uademain.currprefs->illegal_mem)
	write_log ("Illegal lget at %08lx\n", addr);

    return 0;
}

static uae_u32 REGPARAM2 mbres_wget (uaecptr addr, struct uae_ctx *ctx)
{
    if (ctx->uademain.currprefs->illegal_mem)
	write_log ("Illegal wget at %08lx\n", addr);

    return 0;
}

static uae_u32 REGPARAM2 mbres_bget (uaecptr addr, struct uae_ctx *ctx)
{
    if (ctx->uademain.currprefs->illegal_mem)
	write_log ("Illegal bget at %08lx\n", addr);

    return (addr & 0xFFFF) == 3 ? ctx->memory.mbres_val : 0;
}

static void REGPARAM2 mbres_lput (uaecptr addr, uae_u32 l, struct uae_ctx *ctx)
{
    if (ctx->uademain.currprefs->illegal_mem)
	write_log ("Illegal lput at %08lx\n", addr);
}
static void REGPARAM2 mbres_wput (uaecptr addr, uae_u32 w, struct uae_ctx *ctx)
{
    if (ctx->uademain.currprefs->illegal_mem)
	write_log ("Illegal wput at %08lx\n", addr);
}
static void REGPARAM2 mbres_bput (uaecptr addr, uae_u32 b, struct uae_ctx *ctx)
{
    if (ctx->uademain.currprefs->illegal_mem)
	write_log ("Illegal bput at %08lx\n", addr);

    if ((addr & 0xFFFF) == 3)
	ctx->memory.mbres_val = b;
}

static int REGPARAM2 mbres_check (uaecptr addr, uae_u32 size, struct uae_ctx *ctx)
{
    if (ctx->uademain.currprefs->illegal_mem)
	write_log ("Illegal check at %08lx\n", addr);

    return 0;
}

static uae_u32 chipmem_lget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static uae_u32 chipmem_wget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static uae_u32 chipmem_bget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static void chipmem_lput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
static void chipmem_wput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
static void chipmem_bput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
static int chipmem_check (uaecptr addr, uae_u32 size, struct uae_ctx *ctx) REGPARAM;
static uae_u8 *chipmem_xlate (uaecptr addr, struct uae_ctx *ctx) REGPARAM;

static uae_u32 REGPARAM2 chipmem_lget (uaecptr addr, struct uae_ctx *ctx)
{
    uae_u32 *m;
    addr -= chipmem_start & ctx->memory.chipmem_mask;
    addr &= ctx->memory.chipmem_mask;
    m = (uae_u32 *)(ctx->memory.chipmemory + addr);
    return do_get_mem_long (m);
}

static uae_u32 REGPARAM2 chipmem_wget (uaecptr addr, struct uae_ctx *ctx)
{
    uae_u16 *m;
    addr -= chipmem_start & ctx->memory.chipmem_mask;
    addr &= ctx->memory.chipmem_mask;
    m = (uae_u16 *)(ctx->memory.chipmemory + addr);
    return do_get_mem_word (m);
}

static uae_u32 REGPARAM2 chipmem_bget (uaecptr addr, struct uae_ctx *ctx)
{
    addr -= chipmem_start & ctx->memory.chipmem_mask;
    addr &= ctx->memory.chipmem_mask;
    return ctx->memory.chipmemory[addr];
}

static void REGPARAM2 chipmem_lput (uaecptr addr, uae_u32 l, struct uae_ctx *ctx)
{
    uae_u32 *m;
    addr -= chipmem_start & ctx->memory.chipmem_mask;
    addr &= ctx->memory.chipmem_mask;
    m = (uae_u32 *)(ctx->memory.chipmemory + addr);
    do_put_mem_long (m, l);
}

static void REGPARAM2 chipmem_wput (uaecptr addr, uae_u32 w, struct uae_ctx *ctx)
{
    uae_u16 *m;
    addr -= chipmem_start & ctx->memory.chipmem_mask;
    addr &= ctx->memory.chipmem_mask;
    m = (uae_u16 *)(ctx->memory.chipmemory + addr);
    do_put_mem_word (m, w);
}

static void REGPARAM2 chipmem_bput (uaecptr addr, uae_u32 b, struct uae_ctx *ctx)
{
    addr -= chipmem_start & ctx->memory.chipmem_mask;
    addr &= ctx->memory.chipmem_mask;
    ctx->memory.chipmemory[addr] = b;
}

static int REGPARAM2 chipmem_check (uaecptr addr, uae_u32 size, struct uae_ctx *ctx)
{
    addr -= chipmem_start & ctx->memory.chipmem_mask;
    addr &= ctx->memory.chipmem_mask;
    return (addr + size) <= ctx->memory.allocated_chipmem;
}

static uae_u8 REGPARAM2 *chipmem_xlate (uaecptr addr, struct uae_ctx *ctx)
{
    addr -= chipmem_start & ctx->memory.chipmem_mask;
    addr &= ctx->memory.chipmem_mask;
    return ctx->memory.chipmemory + addr;
}

static uae_u32 bogomem_lget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static uae_u32 bogomem_wget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static uae_u32 bogomem_bget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static void bogomem_lput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
static void bogomem_wput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
static void bogomem_bput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
static int bogomem_check (uaecptr addr, uae_u32 size, struct uae_ctx *ctx) REGPARAM;
static uae_u8 *bogomem_xlate (uaecptr addr, struct uae_ctx *ctx) REGPARAM;

static uae_u32 REGPARAM2 bogomem_lget (uaecptr addr, struct uae_ctx *ctx)
{
    uae_u32 *m;
    addr -= bogomem_start & ctx->memory.bogomem_mask;
    addr &= ctx->memory.bogomem_mask;
    m = (uae_u32 *)(ctx->memory.bogomemory + addr);
    return do_get_mem_long (m);
}

static uae_u32 REGPARAM2 bogomem_wget (uaecptr addr, struct uae_ctx *ctx)
{
    uae_u16 *m;
    addr -= bogomem_start & ctx->memory.bogomem_mask;
    addr &= ctx->memory.bogomem_mask;
    m = (uae_u16 *)(ctx->memory.bogomemory + addr);
    return do_get_mem_word (m);
}

static uae_u32 REGPARAM2 bogomem_bget (uaecptr addr, struct uae_ctx *ctx)
{
    addr -= bogomem_start & ctx->memory.bogomem_mask;
    addr &= ctx->memory.bogomem_mask;
    return ctx->memory.bogomemory[addr];
}

static void REGPARAM2 bogomem_lput (uaecptr addr, uae_u32 l, struct uae_ctx *ctx)
{
    uae_u32 *m;
    addr -= bogomem_start & ctx->memory.bogomem_mask;
    addr &= ctx->memory.bogomem_mask;
    m = (uae_u32 *)(ctx->memory.bogomemory + addr);
    do_put_mem_long (m, l);
}

static void REGPARAM2 bogomem_wput (uaecptr addr, uae_u32 w, struct uae_ctx *ctx)
{
    uae_u16 *m;
    addr -= bogomem_start & ctx->memory.bogomem_mask;
    addr &= ctx->memory.bogomem_mask;
    m = (uae_u16 *)(ctx->memory.bogomemory + addr);
    do_put_mem_word (m, w);
}

static void REGPARAM2 bogomem_bput (uaecptr addr, uae_u32 b, struct uae_ctx *ctx)
{
    addr -= bogomem_start & ctx->memory.bogomem_mask;
    addr &= ctx->memory.bogomem_mask;
    ctx->memory.bogomemory[addr] = b;
}

static int REGPARAM2 bogomem_check (uaecptr addr, uae_u32 size, struct uae_ctx *ctx)
{
    addr -= bogomem_start & ctx->memory.bogomem_mask;
    addr &= ctx->memory.bogomem_mask;
    return (addr + size) <= ctx->memory.allocated_bogomem;
}

static uae_u8 REGPARAM2 *bogomem_xlate (uaecptr addr, struct uae_ctx *ctx)
{
    addr -= bogomem_start & ctx->memory.bogomem_mask;
    addr &= ctx->memory.bogomem_mask;
    return ctx->memory.bogomemory + addr;
}

static uae_u32 a3000mem_lget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static uae_u32 a3000mem_wget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static uae_u32 a3000mem_bget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static void a3000mem_lput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
static void a3000mem_wput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
static void a3000mem_bput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
static int a3000mem_check (uaecptr addr, uae_u32 size, struct uae_ctx *ctx) REGPARAM;
static uae_u8 *a3000mem_xlate (uaecptr addr, struct uae_ctx *ctx) REGPARAM;

static uae_u32 REGPARAM2 a3000mem_lget (uaecptr addr, struct uae_ctx *ctx)
{
    uae_u32 *m;
    addr -= a3000mem_start & ctx->memory.a3000mem_mask;
    addr &= ctx->memory.a3000mem_mask;
    m = (uae_u32 *)(ctx->memory.a3000memory + addr);
    return do_get_mem_long (m);
}

static uae_u32 REGPARAM2 a3000mem_wget (uaecptr addr, struct uae_ctx *ctx)
{
    uae_u16 *m;
    addr -= a3000mem_start & ctx->memory.a3000mem_mask;
    addr &= ctx->memory.a3000mem_mask;
    m = (uae_u16 *)(ctx->memory.a3000memory + addr);
    return do_get_mem_word (m);
}

static uae_u32 REGPARAM2 a3000mem_bget (uaecptr addr, struct uae_ctx *ctx)
{
    addr -= a3000mem_start & ctx->memory.a3000mem_mask;
    addr &= ctx->memory.a3000mem_mask;
    return ctx->memory.a3000memory[addr];
}

static void REGPARAM2 a3000mem_lput (uaecptr addr, uae_u32 l, struct uae_ctx *ctx)
{
    uae_u32 *m;
    addr -= a3000mem_start & ctx->memory.a3000mem_mask;
    addr &= ctx->memory.a3000mem_mask;
    m = (uae_u32 *)(ctx->memory.a3000memory + addr);
    do_put_mem_long (m, l);
}

static void REGPARAM2 a3000mem_wput (uaecptr addr, uae_u32 w, struct uae_ctx *ctx)
{
    uae_u16 *m;
    addr -= a3000mem_start & ctx->memory.a3000mem_mask;
    addr &= ctx->memory.a3000mem_mask;
    m = (uae_u16 *)(ctx->memory.a3000memory + addr);
    do_put_mem_word (m, w);
}

static void REGPARAM2 a3000mem_bput (uaecptr addr, uae_u32 b, struct uae_ctx *ctx)
{
    addr -= a3000mem_start & ctx->memory.a3000mem_mask;
    addr &= ctx->memory.a3000mem_mask;
    ctx->memory.a3000memory[addr] = b;
}

static int REGPARAM2 a3000mem_check (uaecptr addr, uae_u32 size, struct uae_ctx *ctx)
{
    addr -= a3000mem_start & ctx->memory.a3000mem_mask;
    addr &= ctx->memory.a3000mem_mask;
    return (addr + size) <= ctx->memory.allocated_a3000mem;
}

static uae_u8 REGPARAM2 *a3000mem_xlate(uaecptr addr, struct uae_ctx *ctx)
{
    addr -= a3000mem_start & ctx->memory.a3000mem_mask;
    addr &= ctx->memory.a3000mem_mask;
    return ctx->memory.a3000memory + addr;
}

static uae_u32 kickmem_lget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static uae_u32 kickmem_wget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static uae_u32 kickmem_bget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static void  kickmem_lput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
static void  kickmem_wput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
static void  kickmem_bput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
static int  kickmem_check (uaecptr addr, uae_u32 size, struct uae_ctx *ctx) REGPARAM;
static uae_u8 *kickmem_xlate (uaecptr addr, struct uae_ctx *ctx) REGPARAM;

static uae_u32 REGPARAM2 kickmem_lget (uaecptr addr, struct uae_ctx *ctx)
{
    uae_u32 *m;
    addr -= kickmem_start & ctx->memory.kickmem_mask;
    addr &= ctx->memory.kickmem_mask;
    m = (uae_u32 *)(ctx->memory.kickmemory + addr);
    return do_get_mem_long (m);
}

static uae_u32 REGPARAM2 kickmem_wget (uaecptr addr, struct uae_ctx *ctx)
{
    uae_u16 *m;
    addr -= kickmem_start & ctx->memory.kickmem_mask;
    addr &= ctx->memory.kickmem_mask;
    m = (uae_u16 *)(ctx->memory.kickmemory + addr);
    return do_get_mem_word (m);
}

static uae_u32 REGPARAM2 kickmem_bget (uaecptr addr, struct uae_ctx *ctx)
{
    addr -= kickmem_start & ctx->memory.kickmem_mask;
    addr &= ctx->memory.kickmem_mask;
    return ctx->memory.kickmemory[addr];
}

static void REGPARAM2 kickmem_lput (uaecptr addr, uae_u32 b, struct uae_ctx *ctx)
{
    if (ctx->uademain.currprefs->illegal_mem)
	write_log ("Illegal kickmem lput at %08lx\n", addr);
}

static void REGPARAM2 kickmem_wput (uaecptr addr, uae_u32 b, struct uae_ctx *ctx)
{
    if (ctx->uademain.currprefs->illegal_mem)
	write_log ("Illegal kickmem wput at %08lx\n", addr);
}

static void REGPARAM2 kickmem_bput (uaecptr addr, uae_u32 b, struct uae_ctx *ctx)
{
    if (ctx->uademain.currprefs->illegal_mem)
	write_log ("Illegal kickmem lput at %08lx\n", addr);
}

static int REGPARAM2 kickmem_check (uaecptr addr, uae_u32 size, struct uae_ctx *ctx)
{
    addr -= kickmem_start & ctx->memory.kickmem_mask;
    addr &= ctx->memory.kickmem_mask;
    return (addr + size) <= kickmem_size;
}

static uae_u8 REGPARAM2 *kickmem_xlate (uaecptr addr, struct uae_ctx *ctx)
{
    addr -= kickmem_start & ctx->memory.kickmem_mask;
    addr &= ctx->memory.kickmem_mask;
    return ctx->memory.kickmemory + addr;
}

/* Default memory access functions */

int REGPARAM2 default_check (uaecptr a, uae_u32 b, struct uae_ctx *ctx)
{
    return 0;
}

uae_u8 REGPARAM2 *default_xlate (uaecptr a, struct uae_ctx *ctx)
{
    uadecore_song_end("the amiga player did something terribly stupid", 1, ctx);
    return kickmem_xlate (get_long (0xF80000, ctx), ctx); /* So we don't crash. */
}

/* Address banks */

static addrbank dummy_bank = {
    dummy_lget, dummy_wget, dummy_bget,
    dummy_lput, dummy_wput, dummy_bput,
    default_xlate, dummy_check
};

addrbank chipmem_bank = {
    chipmem_lget, chipmem_wget, chipmem_bget,
    chipmem_lput, chipmem_wput, chipmem_bput,
    chipmem_xlate, chipmem_check
};

static addrbank bogomem_bank = {
    bogomem_lget, bogomem_wget, bogomem_bget,
    bogomem_lput, bogomem_wput, bogomem_bput,
    bogomem_xlate, bogomem_check
};

static addrbank a3000mem_bank = {
    a3000mem_lget, a3000mem_wget, a3000mem_bget,
    a3000mem_lput, a3000mem_wput, a3000mem_bput,
    a3000mem_xlate, a3000mem_check
};

addrbank kickmem_bank = {
    kickmem_lget, kickmem_wget, kickmem_bget,
    kickmem_lput, kickmem_wput, kickmem_bput,
    kickmem_xlate, kickmem_check
};

static void init_mem_banks (struct uae_ctx *ctx)
{
    int i;
    for (i = 0; i < 65536; i++)
	put_mem_bank (i<<16, &dummy_bank, ctx);
}

#define MAKE_USER_PROGRAMS_BEHAVE 1

void memory_init (struct uae_ctx *ctx)
{
    int custom_start;

    ctx->memory.allocated_chipmem = ctx->uademain.currprefs->chipmem_size;
    ctx->memory.allocated_bogomem = ctx->uademain.currprefs->bogomem_size;
    ctx->memory.allocated_a3000mem = ctx->uademain.currprefs->a3000mem_size;

    ctx->memory.kickmemory = (uae_u8 *)xmalloc (kickmem_size);
    ctx->memory.chipmemory = (uae_u8 *) calloc (1, ctx->memory.allocated_chipmem);

    while (! ctx->memory.chipmemory && ctx->memory.allocated_chipmem > 512*1024) {
	ctx->memory.allocated_chipmem >>= 1;
	ctx->memory.chipmemory = (uae_u8 *) calloc (1, ctx->memory.allocated_chipmem);
	if (ctx->memory.chipmemory)
	    fprintf (stderr, "Reducing chipmem size to %dkb\n", ctx->memory.allocated_chipmem >> 10);
    }
    if (! ctx->memory.chipmemory) {
	write_log ("virtual memory exhausted (chipmemory)!\n");
	abort ();
    }

    do_put_mem_long ((uae_u32 *)(ctx->memory.chipmemory + 4), 0);
    init_mem_banks (ctx);

    /* Map the chipmem into all of the lower 16MB */
    map_banks (&chipmem_bank, 0x00, 256, ctx);
    custom_start = 0xC0;

    map_banks (&custom_bank, custom_start, 0xE0-custom_start, ctx);
    map_banks (&cia_bank, 0xA0, 32, ctx);
    map_banks (&clock_bank, 0xDC, 1, ctx);

    /* @@@ Does anyone have a clue what should be in the 0x200000 - 0xA00000
     * range on an Amiga without expansion memory?  */
    custom_start = ctx->memory.allocated_chipmem >> 16;
    if (custom_start < 0x20)
	custom_start = 0x20;
    map_banks (&dummy_bank, custom_start, 0xA0 - custom_start, ctx);

    if (ctx->memory.allocated_bogomem > 0)
	ctx->memory.bogomemory = (uae_u8 *)xmalloc (ctx->memory.allocated_bogomem);
    if (ctx->memory.bogomemory != NULL)
	map_banks (&bogomem_bank, 0xC0, ctx->memory.allocated_bogomem >> 16, ctx);
    else
	ctx->memory.allocated_bogomem = 0;

    if (ctx->memory.allocated_a3000mem > 0)
	ctx->memory.a3000memory = (uae_u8 *)xmalloc (ctx->memory.allocated_a3000mem);
    if (ctx->memory.a3000memory != NULL)
	map_banks (&a3000mem_bank, a3000mem_start >> 16, ctx->memory.allocated_a3000mem >> 16, ctx);
    else
	ctx->memory.allocated_a3000mem = 0;

    map_banks (&kickmem_bank, 0xF8, 8, ctx);
    //    map_banks (&expamem_bank, 0xE8, 1, ctx);

    ctx->memory.chipmem_mask = ctx->memory.allocated_chipmem - 1;
    ctx->memory.kickmem_mask = kickmem_size - 1;
    ctx->memory.bogomem_mask = ctx->memory.allocated_bogomem - 1;
    ctx->memory.a3000mem_mask = ctx->memory.allocated_a3000mem - 1;

}

void map_banks (addrbank *bank, int start, int size, struct uae_ctx *ctx)
{
    int bnr;
    unsigned long int hioffs = 0, endhioffs = 0x100;

    if (start >= 0x100) {
	for (bnr = start; bnr < start + size; bnr++)
	    put_mem_bank (bnr << 16, bank, ctx);
	return;
    }
    /* Some '020 Kickstarts apparently require a 24 bit address space... */
    if (ctx->uademain.currprefs->address_space_24)
	endhioffs = 0x10000;
    for (hioffs = 0; hioffs < endhioffs; hioffs += 0x100)
	for (bnr = start; bnr < start+size; bnr++)
	    put_mem_bank ((bnr + hioffs) << 16, bank, ctx);
}
