 /*
  * UAE - The Un*x Amiga Emulator
  *
  * m68k -> i386 compiler
  *
  * (c) 1995 Bernd Schmidt
  */

static inline void m68k_do_rts(struct uae_ctx *ctx)
{
    m68k_setpc(get_long(m68k_areg(ctx->newcpu.regs, 7), ctx), ctx);
    m68k_areg(ctx->newcpu.regs, 7) += 4;
}

static inline void m68k_do_bsr(uaecptr oldpc, uae_s32 offset, struct uae_ctx *ctx)
{
    m68k_areg(ctx->newcpu.regs, 7) -= 4;
    put_long(m68k_areg(ctx->newcpu.regs, 7), oldpc, ctx);
    m68k_incpc(offset, ctx);
}

static inline void m68k_do_jsr(uaecptr oldpc, uaecptr dest, struct uae_ctx *ctx)
{
    m68k_areg(ctx->newcpu.regs, 7) -= 4;
    put_long(m68k_areg(ctx->newcpu.regs, 7), oldpc, ctx);
    m68k_setpc(dest, ctx);
}
