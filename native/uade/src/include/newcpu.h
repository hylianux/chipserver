 /*
  * UAE - The Un*x Amiga Emulator
  *
  * MC68000 emulation
  *
  * Copyright 1995 Bernd Schmidt
  */

#include <machdep/m68k.h>
#include "uae_ctx.h"

void m68k_run_1 (struct uae_ctx *ctx);

extern int areg_byteinc[];
extern int imm8_table[];

struct cputbl {
    cpuop_func *handler;
    int specific;
    uae_u16 opcode;
};

extern unsigned long op_illg (uae_u32, struct uae_ctx *ctx) REGPARAM;

#define m68k_dreg(r,num) ((r).regs[(num)])
#define m68k_areg(r,num) (((r).regs + 8)[(num)])

#define get_ibyte(o, ctx) do_get_mem_byte((uae_u8 *)(ctx->newcpu.regs.pc_p + (o) + 1))
#define get_iword(o, ctx) do_get_mem_word((uae_u16 *)(ctx->newcpu.regs.pc_p + (o)))
#define get_ilong(o, ctx) do_get_mem_long((uae_u32 *)(ctx->newcpu.regs.pc_p + (o)))

#ifdef HAVE_GET_WORD_UNSWAPPED
#define GET_OPCODE(ctx) (do_get_mem_word_unswapped (ctx->newcpu.regs.pc_p))
#else
#define GET_OPCODE(ctx) (get_iword (0, ctx))
#endif

static inline uae_u32 get_ibyte_prefetch (uae_s32 o, struct uae_ctx *ctx)
{
    if (o > 3 || o < 0)
	return do_get_mem_byte((uae_u8 *)(ctx->newcpu.regs.pc_p + o + 1));

    return do_get_mem_byte((uae_u8 *)(((uae_u8 *)&ctx->newcpu.regs.prefetch) + o + 1));
}
static inline uae_u32 get_iword_prefetch (uae_s32 o, struct uae_ctx *ctx)
{
    if (o > 3 || o < 0)
	return do_get_mem_word((uae_u16 *)(ctx->newcpu.regs.pc_p + o));

    return do_get_mem_word((uae_u16 *)(((uae_u8 *)&ctx->newcpu.regs.prefetch) + o));
}
static inline uae_u32 get_ilong_prefetch (uae_s32 o, struct uae_ctx *ctx)
{
    union {
        uae_u32 *u32;
        uae_u16 *u16;
    } prefetch_u;

    if (o > 3 || o < 0)
	return do_get_mem_long((uae_u32 *)(ctx->newcpu.regs.pc_p + o));
    if (o == 0)
	return do_get_mem_long(&ctx->newcpu.regs.prefetch);

    prefetch_u.u32 = &ctx->newcpu.regs.prefetch;

    return (do_get_mem_word (prefetch_u.u16 + 1) << 16) | do_get_mem_word ((uae_u16 *)(ctx->newcpu.regs.pc_p + 4));
}

#define m68k_incpc(o, ctx) (ctx->newcpu.regs.pc_p += (o))

static inline void fill_prefetch_0 (struct uae_ctx *ctx)
{
    uae_u32 r;
#ifdef UNALIGNED_PROFITABLE
    r = *(uae_u32 *)ctx->newcpu.regs.pc_p;
    ctx->newcpu.regs.prefetch = r;
#else
    r = do_get_mem_long ((uae_u32 *)ctx->newcpu.regs.pc_p);
    do_put_mem_long (&ctx->newcpu.regs.prefetch, r);
#endif
}

#if 0
static inline void fill_prefetch_2 (struct uae_ctx *ctx)
{
    uae_u32 r = do_get_mem_long (&ctx->newcpu.regs.prefetch) << 16;
    uae_u32 r2 = do_get_mem_word (((uae_u16 *)ctx->newcpu.regs.pc_p) + 1);
    r |= r2;
    do_put_mem_long (&ctx->newcpu.regs.prefetch, r);
}
#else
#define fill_prefetch_2 fill_prefetch_0
#endif

/* These are only used by the 68020/68881 code, and therefore don't
 * need to handle prefetch.  */
static inline uae_u32 next_ibyte (struct uae_ctx *ctx)
{
    uae_u32 r = get_ibyte (0, ctx);
    m68k_incpc (2, ctx);
    return r;
}

static inline uae_u32 next_iword (struct uae_ctx *ctx)
{
    uae_u32 r = get_iword (0, ctx);
    m68k_incpc (2, ctx);
    return r;
}

static inline uae_u32 next_ilong (struct uae_ctx *ctx)
{
    uae_u32 r = get_ilong (0, ctx);
    m68k_incpc (4, ctx);
    return r;
}

#if !defined USE_COMPILER
static inline void m68k_setpc (uaecptr newpc, struct uae_ctx *ctx)
{
    ctx->newcpu.regs.pc_p = ctx->newcpu.regs.pc_oldp = get_real_address(newpc, ctx);
    ctx->newcpu.regs.pc = newpc;
}
#else
extern void m68k_setpc (uaecptr newpc, struct uae_ctx *ctx);
#endif

static inline uaecptr m68k_getpc (struct uae_ctx *ctx)
{
    return ctx->newcpu.regs.pc + ((char *)ctx->newcpu.regs.pc_p - (char *)ctx->newcpu.regs.pc_oldp);
}

static inline uaecptr m68k_getpc_p (uae_u8 *p, struct uae_ctx *ctx)
{
    return ctx->newcpu.regs.pc + ((char *)p - (char *)ctx->newcpu.regs.pc_oldp);
}

#ifdef USE_COMPILER
extern void m68k_setpc_fast (uaecptr newpc, struct uae_ctx *ctx);
extern void m68k_setpc_bcc (uaecptr newpc, struct uae_ctx *ctx);
extern void m68k_setpc_rte (uaecptr newpc, struct uae_ctx *ctx);
#else
#define m68k_setpc_fast m68k_setpc
#define m68k_setpc_bcc  m68k_setpc
#define m68k_setpc_rte  m68k_setpc
#endif

static inline void m68k_setstopped (int stop, struct uae_ctx *ctx)
{
    ctx->newcpu.regs.stopped = stop;
    if (stop)
	ctx->newcpu.regs.spcflags |= SPCFLAG_STOP;
}

extern uae_u32 get_disp_ea_020 (uae_u32 base, uae_u32 dp, struct uae_ctx *ctx);
extern uae_u32 get_disp_ea_000 (uae_u32 base, uae_u32 dp, struct uae_ctx *ctx);

extern uae_s32 ShowEA (int reg, amodes mode, wordsizes size, char *buf, struct uae_ctx *ctx);

extern void MakeSR (struct uae_ctx *ctx);
extern void MakeFromSR (struct uae_ctx *ctx);
extern void Exception (int, uaecptr, struct uae_ctx *ctx);
extern void dump_counts (struct uae_ctx *ctx);
extern void m68k_move2c (int, uae_u32 *, struct uae_ctx *ctx);
extern void m68k_movec2 (int, uae_u32 *, struct uae_ctx *ctx);
extern void m68k_divl (uae_u32, uae_u32, uae_u16, uaecptr, struct uae_ctx *ctx);
extern void m68k_mull (uae_u32, uae_u32, uae_u16, struct uae_ctx *ctx);
extern void init_m68k (struct uae_ctx *ctx);
extern void m68k_go (struct uae_ctx *ctx);
extern void m68k_dumpstate (uaecptr *, struct uae_ctx *ctx);
extern void m68k_disasm (uaecptr, uaecptr *, int, struct uae_ctx *ctx);
extern void m68k_reset (struct uae_ctx *ctx);

extern void mmu_op (uae_u32, uae_u16, struct uae_ctx *ctx);

extern void fpp_opp (uae_u32, uae_u16, struct uae_ctx *ctx);
extern void fdbcc_opp (uae_u32, uae_u16, struct uae_ctx *ctx);
extern void fscc_opp (uae_u32, uae_u16, struct uae_ctx *ctx);
extern void ftrapcc_opp (uae_u32,uaecptr, struct uae_ctx *ctx);
extern void fbcc_opp (uae_u32, uaecptr, uae_u32, struct uae_ctx *ctx);
extern void fsave_opp (uae_u32, struct uae_ctx *ctx);
extern void frestore_opp (uae_u32, struct uae_ctx *ctx);

#define CPU_OP_NAME(a) op ## a

/* 68020 + 68881 */
extern struct cputbl op_smalltbl_0[];
/* 68020 */
extern struct cputbl op_smalltbl_1[];
/* 68010 */
extern struct cputbl op_smalltbl_2[];
/* 68000 */
extern struct cputbl op_smalltbl_3[];
/* 68000 slow but compatible.  */
extern struct cputbl op_smalltbl_4[];
