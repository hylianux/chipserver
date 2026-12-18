 /*
  * UAE - The Un*x Amiga Emulator
  *
  * Custom chip emulation
  *
  * Copyright 1995-1998 Bernd Schmidt
  * Copyright 1995 Alessandro Bissacco
  */

#include "sysconfig.h"
#include "sysdeps.h"

#include <ctype.h>
#include <assert.h>

#include "options.h"
#include "uae.h"
#include "gensound.h"
#include "events.h"
#include "memory.h"
#include "custom.h"
#include "readcpu.h"
#include "newcpu.h"
#include "cia.h"
#include "audio.h"
#include "osemu.h"

#include "uadectl.h"

#include "uae_ctx.h"

/*
 * Hardware registers of all sorts.
 */

static void custom_wput_1 (int, uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;

/* The display and data fetch windows */

static void prepare_copper_1 (struct uae_ctx *ctx);

/* Determine which cycles are available for the copper in a display
 * with a agiven number of planes.  */
static const int cycles_for_plane[9][8] = {
    { 0, -1, 0, -1, 0, -1, 0, -1 },
    { 0, -1, 0, -1, 0, -1, 0, -1 },
    { 0, -1, 0, -1, 0, -1, 0, -1 },
    { 0, -1, 0, -1, 0, -1, 0, -1 },
    { 0, -1, 0, -1, 0, -1, 0, -1 },
    { 0, -1, 1, -1, 0, -1, 0, -1 },
    { 0, -1, 1, -1, 0, -1, 1, -1 },
    { 1, -1, 1, -1, 1, -1, 1, -1 },
    { 1, -1, 1, -1, 1, -1, 1, -1 }
};

/*
 * helper functions
 */

void reset_frame_rate_hack (struct uae_ctx *ctx)
{
    if (ctx->uademain.currprefs->m68k_speed != -1)
	return;

    ctx->uademain.currprefs->m68k_speed = 0;
}

static inline void prepare_copper (struct uae_ctx *ctx)
{
    if (ctx->custom.cop_state.vpos > ctx->custom.vpos
	|| ctx->custom.cop_state.state == COP_stop)
    {
	ctx->custom.eventtab[ev_copper].active = 0;
	return;
    }
    prepare_copper_1 (ctx);
}

void check_prefs_changed_custom (struct uae_ctx *ctx)
{
    ctx->uademain.currprefs->gfx_framerate = ctx->uademain.changed_prefs->gfx_framerate;
    /* Not really the right place... */
    if (ctx->uademain.currprefs->jport0 != ctx->uademain.changed_prefs->jport0
	|| ctx->uademain.currprefs->jport1 != ctx->uademain.changed_prefs->jport1) {
	ctx->uademain.currprefs->jport0 = ctx->uademain.changed_prefs->jport0;
	ctx->uademain.currprefs->jport1 = ctx->uademain.changed_prefs->jport1;
    }
    ctx->uademain.currprefs->immediate_blits = ctx->uademain.changed_prefs->immediate_blits;
    ctx->uademain.currprefs->blits_32bit_enabled = ctx->uademain.changed_prefs->blits_32bit_enabled;
	
}

static inline void setclr (uae_u16 *p, uae_u16 val)
{
    if (val & 0x8000)
	*p |= val & 0x7FFF;
    else
	*p &= ~val;
}

inline int current_hpos (struct uae_ctx *ctx)
{
    return ctx->custom.cycles - ctx->custom.eventtab[ev_hsync].oldcycles;
}

/* set PAL or NTSC timing variables */

static void init_hz (struct uae_ctx *ctx)
{
    int isntsc;

    ctx->custom.beamcon0 = ctx->custom.new_beamcon0;

    isntsc = ctx->custom.beamcon0 & 0x20 ? 0 : 1;

    if (!isntsc) {
	ctx->custom.maxvpos = MAXVPOS_PAL;
	ctx->custom.maxhpos = MAXHPOS_PAL;
    } else {
	ctx->custom.maxvpos = MAXVPOS_NTSC;
	ctx->custom.maxhpos = MAXHPOS_NTSC;
    }
    // write_log ("Using %s timing\n", isntsc ? "NTSC" : "PAL");
}

 /*
  * register functions
  */
static inline uae_u16 DENISEID (struct uae_ctx *ctx)
{
    if (ctx->uademain.currprefs->chipset_mask & CSMASK_AGA)
	return 0xF8;
    if (ctx->uademain.currprefs->chipset_mask & CSMASK_ECS_DENISE)
	return 0xFC;
    return 0xFFFF;
}
static inline uae_u16 DMACONR (struct uae_ctx *ctx)
{
    return (ctx->custom.dmacon | 0 | 0x2000);
}
static inline uae_u16 INTENAR (struct uae_ctx *ctx)
{
    return ctx->custom.intena;
}
uae_u16 INTREQR (struct uae_ctx *ctx)
{
    return ctx->custom.intreq | (ctx->uademain.currprefs->use_serial ? 0x0001 : 0);
}
static inline uae_u16 ADKCONR (struct uae_ctx *ctx)
{
    return ctx->custom.adkcon;
}
static inline uae_u16 VPOSR (struct uae_ctx *ctx)
{
    unsigned int csbit = ctx->custom.ntscmode ? 0x1000 : 0;
    csbit |= (ctx->uademain.currprefs->chipset_mask & CSMASK_AGA) ? 0x2300 : 0;
    csbit |= (ctx->uademain.currprefs->chipset_mask & CSMASK_ECS_AGNUS) ? 0x2000 : 0;
    return (ctx->custom.vpos >> 8) | ctx->custom.lof | csbit;
}
static void VPOSW (uae_u16 v, struct uae_ctx *ctx)
{
    if (ctx->custom.lof != (v & 0x8000))
	ctx->custom.lof_changed = 1;
    ctx->custom.lof = v & 0x8000;
    /*
     * This register is much more fun on a real Amiga. You can program
     * refresh rates with it ;) But I won't emulate this...
     */
}

static inline uae_u16 VHPOSR (struct uae_ctx *ctx)
{
    return (ctx->custom.vpos << 8) | current_hpos(ctx);
}

static inline void COP1LCH (uae_u16 v, struct uae_ctx *ctx) { ctx->custom.cop1lc = (ctx->custom.cop1lc & 0xffff) | ((uae_u32)v << 16); }
static inline void COP1LCL (uae_u16 v, struct uae_ctx *ctx) { ctx->custom.cop1lc = (ctx->custom.cop1lc & ~0xffff) | (v & 0xfffe); }
static inline void COP2LCH (uae_u16 v, struct uae_ctx *ctx) { ctx->custom.cop2lc = (ctx->custom.cop2lc & 0xffff) | ((uae_u32)v << 16); }
static inline void COP2LCL (uae_u16 v, struct uae_ctx *ctx) { ctx->custom.cop2lc = (ctx->custom.cop2lc & ~0xffff) | (v & 0xfffe); }

static void COPJMP1 (uae_u16 a, struct uae_ctx *ctx)
{
    ctx->custom.cop_state.ip = ctx->custom.cop1lc;
    ctx->custom.cop_state.do_move = 0;
    ctx->custom.cop_state.ignore_next = 0;
    ctx->custom.cop_state.state = COP_read1;
    ctx->custom.cop_state.vpos = ctx->custom.vpos;
    ctx->custom.cop_state.hpos = current_hpos (ctx) & ~1;
    ctx->custom.cop_state.count = current_hpos (ctx) & ~1;
    prepare_copper (ctx);
    if (ctx->custom.eventtab[ev_copper].evtime == ctx->custom.cycles && ctx->custom.eventtab[ev_copper].active)
	abort ();
    events_schedule (ctx);
}

static void COPJMP2 (uae_u16 a, struct uae_ctx *ctx)
{
    ctx->custom.cop_state.ip = ctx->custom.cop2lc;
    ctx->custom.cop_state.do_move = 0;
    ctx->custom.cop_state.ignore_next = 0;
    ctx->custom.cop_state.state = COP_read1;
    ctx->custom.cop_state.vpos = ctx->custom.vpos;
    ctx->custom.cop_state.hpos = current_hpos (ctx) & ~1;
    ctx->custom.cop_state.count = current_hpos (ctx) & ~1;
    prepare_copper (ctx);
    if (ctx->custom.eventtab[ev_copper].evtime == ctx->custom.cycles && ctx->custom.eventtab[ev_copper].active)
	abort ();
    events_schedule (ctx);
}

static inline void COPCON (uae_u16 a, struct uae_ctx *ctx)
{
    ctx->custom.copcon = a;
}

static void DMACON (uae_u16 v, struct uae_ctx *ctx)
{
    int i;
    uae_u16 oldcon = ctx->custom.dmacon;

    setclr(&ctx->custom.dmacon,v); ctx->custom.dmacon &= 0x1FFF;
    /* ??? post_decide_line (); */

    /* FIXME? Maybe we need to think a bit more about the master DMA enable
     * bit in these cases. */
    if ((ctx->custom.dmacon & DMA_COPPER) > (oldcon & DMA_COPPER)) {
	ctx->custom.cop_state.ip = ctx->custom.cop1lc;
	ctx->custom.cop_state.do_move = 0;
	ctx->custom.cop_state.ignore_next = 0;
	ctx->custom.cop_state.state = COP_read1;
	ctx->custom.cop_state.vpos = ctx->custom.vpos;
	ctx->custom.cop_state.hpos = current_hpos (ctx) & ~1;
	ctx->custom.cop_state.count = current_hpos (ctx) & ~1;
	prepare_copper (ctx);
	if (ctx->custom.eventtab[ev_copper].evtime == ctx->custom.cycles && ctx->custom.eventtab[ev_copper].active)
	    abort ();
    }

    update_audio(ctx);

    for (i = 0; i < 4; i++) {
	struct audio_channel_data *cdp = ctx->audio.audio_channel + i;

	cdp->dmaen = (ctx->custom.dmacon & 0x200) && (ctx->custom.dmacon & (1<<i));
	if (cdp->dmaen) {
	    if (cdp->state == 0) {
		cdp->state = 1;
		cdp->pt = cdp->lc;
		cdp->ptend = cdp->lc + 2 * (cdp->len ? cdp->len : 65536);
		cdp->wper = cdp->per;
		cdp->wlen = cdp->len;
		cdp->data_written = 2;
		cdp->evtime = ctx->custom.eventtab[ev_hsync].evtime - ctx->custom.cycles;
		if (ctx->audio.write_audio_state != NULL) {
			uade_write_audio_set_state(ctx->audio.write_audio_state, i,
						   PET_START_BUFFER, 0);
		}
	    }
	} else {
	    if (cdp->state == 1 || cdp->state == 5) {
		cdp->state = 0;
		cdp->current_sample = 0;
	    }
	}
    }

    events_schedule (ctx);
}

/*static int trace_intena = 0;*/

static inline void INTENA (uae_u16 v, struct uae_ctx *ctx)
{
/*    if (trace_intena)
	fprintf (stderr, "INTENA: %04x\n", v);*/
    setclr(&ctx->custom.intena,v); ctx->newcpu.regs.spcflags |= SPCFLAG_INT;
}
void INTREQ (uae_u16 v, struct uae_ctx *ctx)
{
    setclr(&ctx->custom.intreq,v);
    ctx->newcpu.regs.spcflags |= SPCFLAG_INT;
}

static void ADKCON (uae_u16 v, struct uae_ctx *ctx)
{
    unsigned long t;

    update_audio(ctx);

    setclr (&ctx->custom.adkcon,v);
    t = ctx->custom.adkcon | (ctx->custom.adkcon >> 4);
    ctx->audio.audio_channel[0].adk_mask = (((t >> 0) & 1) - 1);
    ctx->audio.audio_channel[1].adk_mask = (((t >> 1) & 1) - 1);
    ctx->audio.audio_channel[2].adk_mask = (((t >> 2) & 1) - 1);
    ctx->audio.audio_channel[3].adk_mask = (((t >> 3) & 1) - 1);
}

static void BEAMCON0 (uae_u16 v, struct uae_ctx *ctx)
{
  ctx->custom.new_beamcon0 = v & 0x20;
}

static void BPLPTH (int hpos, uae_u16 v, int num)
{
}
static void BPLPTL (int hpos, uae_u16 v, int num)
{
}

static void BPLCON0 (int hpos, uae_u16 v)
{
}
static inline void BPLCON1 (int hpos, uae_u16 v)
{
}
static inline void BPLCON2 (int hpos, uae_u16 v)
{
}
static inline void BPLCON3 (int hpos, uae_u16 v)
{
}
static inline void BPLCON4 (int hpos, uae_u16 v)
{
}

static void BPL1MOD (int hpos, uae_u16 v)
{
}

static void BPL2MOD (int hpos, uae_u16 v)
{
}

/* We could do as well without those... */
static inline void BPL1DAT (uae_u16 v) {}
static inline void BPL2DAT (uae_u16 v) {}
static inline void BPL3DAT (uae_u16 v) {}
static inline void BPL4DAT (uae_u16 v) {}
static inline void BPL5DAT (uae_u16 v) {}
static inline void BPL6DAT (uae_u16 v) {}
static inline void BPL7DAT (uae_u16 v) {}
static inline void BPL8DAT (uae_u16 v) {}

static void DIWSTRT (int hpos, uae_u16 v)
{
}

static void DIWSTOP (int hpos, uae_u16 v)
{
}

static void DIWHIGH (int hpos, uae_u16 v)
{
}

static void DDFSTRT (int hpos, uae_u16 v)
{
}
static void DDFSTOP (int hpos, uae_u16 v)
{
}

static void FMODE (uae_u16 v)
{
}

static void BLTADAT (uae_u16 v)
{
}
/*
 * "Loading data shifts it immediately" says the HRM. Well, that may
 * be true for BLTBDAT, but not for BLTADAT - it appears the A data must be
 * loaded for every word so that AFWM and ALWM can be applied.
 */
static void BLTBDAT (uae_u16 v) {}
static void BLTCDAT (uae_u16 v) {}

static void BLTAMOD (uae_u16 v) {}
static void BLTBMOD (uae_u16 v) {}
static void BLTCMOD (uae_u16 v) {}
static void BLTDMOD (uae_u16 v) {}

static void BLTCON0 (uae_u16 v) {}
/* The next category is "Most useless hardware register".
 * And the winner is... */
static void BLTCON0L (uae_u16 v) {}
static void BLTCON1 (uae_u16 v) {}

static void BLTAFWM (uae_u16 v) {}
static void BLTALWM (uae_u16 v) {}

static void BLTAPTH (uae_u16 v) {}
static void BLTAPTL (uae_u16 v) {}
static void BLTBPTH (uae_u16 v) {}
static void BLTBPTL (uae_u16 v) {}
static void BLTCPTH (uae_u16 v) {}
static void BLTCPTL (uae_u16 v) {}
static void BLTDPTH (uae_u16 v) {}
static void BLTDPTL (uae_u16 v) {}

static void BLTSIZE (uae_u16 v)
{
  fprintf(stderr,"blitter stroken in BLTSIZE (custom.c)...\n");
}

static void BLTSIZV (uae_u16 v)
{
  fprintf(stderr,"blitter stroken in BLTSIZE (custom.c)...\n");
}

static void BLTSIZH (uae_u16 v)
{
  fprintf(stderr,"blitter stroken in BLTSIZE (custom.c)...\n");
}

static inline void SPRxCTL_1 (uae_u16 v, int num)
{
}
static inline void SPRxPOS_1 (uae_u16 v, int num)
{
}
static inline void SPRxDATA_1 (uae_u16 v, int num)
{
}
static inline void SPRxDATB_1 (uae_u16 v, int num)
{
}
static void SPRxDATA (int hpos, uae_u16 v, int num) {}
static void SPRxDATB (int hpos, uae_u16 v, int num) {}
static void SPRxCTL (int hpos, uae_u16 v, int num) {}
static void SPRxPOS (int hpos, uae_u16 v, int num) {}
static void SPRxPTH (int hpos, uae_u16 v, int num)
{
}
static void SPRxPTL (int hpos, uae_u16 v, int num)
{
}
static void CLXCON (uae_u16 v)
{
}
static uae_u16 CLXDAT (void)
{
  return 0;
}
static void COLOR (int hpos, uae_u16 v, int num)
{
}

static void DSKSYNC (uae_u16 v) {}
static void DSKDAT (uae_u16 v) {}
static void DSKPTH (uae_u16 v) {}
static void DSKPTL (uae_u16 v) {}

static void DSKLEN (uae_u16 v)
{
  fprintf(stderr,"dsklen striken...\n");
}

static uae_u16 DSKBYTR (void)
{
  fprintf(stderr,"dksbytr striken...\n");
  return 0;
}

static uae_u16 DSKDATR (void)
{
  fprintf(stderr,"dskdatr striken...\n");
  return 0;
}

static void POTGO (uae_u16 v, struct uae_ctx *ctx)
{
    ctx->custom.potgo_value = v;
}

static uae_u16 POTGOR (struct uae_ctx *ctx)
{
    uae_u16 v = (ctx->custom.potgo_value | (ctx->custom.potgo_value << 1)) & 0xAA00;
    v |= v >> 1;

    if (JSEM_ISMOUSE (0, ctx->uademain.currprefs)) {
	if (ctx->custom.buttonstate[2])
	    v &= 0xFBFF;

	if (ctx->custom.buttonstate[1])
	    v &= 0xFEFF;
    } else if (JSEM_ISJOY0 (0, ctx->uademain.currprefs) || JSEM_ISJOY1 (0, ctx->uademain.currprefs)) {
	if (ctx->custom.joy0button & 2) v &= 0xfbff;
	if (ctx->custom.joy0button & 4) v &= 0xfeff;
    }

    if (JSEM_ISJOY0 (1, ctx->uademain.currprefs) || JSEM_ISJOY1 (1, ctx->uademain.currprefs)) {
	if (ctx->custom.joy1button & 2) v &= 0xbfff;
	if (ctx->custom.joy1button & 4) v &= 0xefff;
    }

    return v;
}

static uae_u16 POT0DAT (struct uae_ctx *ctx)
{
    if (JSEM_ISMOUSE (0, ctx->uademain.currprefs)) {
	if (ctx->custom.buttonstate[2])
	    ctx->custom.pot0dat_cnt = ((ctx->custom.pot0dat_cnt + 1) & 0xFF) | (ctx->custom.pot0dat_cnt & 0xFF00);
	if (ctx->custom.buttonstate[1])
	    ctx->custom.pot0dat_cnt += 0x100;
    }

    return ctx->custom.pot0dat_cnt;
}
static uae_u16 JOY0DAT (void)
{
  return 0;
}
static uae_u16 JOY1DAT (void)
{
  return 0;
}
static void JOYTEST (uae_u16 v)
{
}

/*
 * Here starts the copper code. Can you believe it used to be worse?
 */

static inline void copper_adjust_diw (struct copper *cst, struct uae_ctx *ctx)
{
    if (cst->vdiw == DIW_waiting_start && ctx->custom.vpos == ctx->custom.plffirstline)
	cst->vdiw = DIW_waiting_stop;
    if (cst->vdiw == DIW_waiting_stop && ctx->custom.vpos == ctx->custom.plflastline)
	cst->vdiw = DIW_waiting_start;
}

#define COP_OFFSET 4

static inline int copper_in_playfield (enum diw_states diw, int hpos, struct uae_ctx *ctx)
{
    hpos -= COP_OFFSET;
    return diw == DIW_waiting_stop && hpos >= ctx->custom.plfstrt && hpos < ctx->custom.plfstrt + ctx->custom.plflinelen;
}

static inline int copper_cant_read (enum diw_states diw, int hpos, int planes,
                                    struct uae_ctx *ctx)
{
    int t;

    if (hpos >= ((ctx->custom.maxhpos - 2) & ~1))
	return 1;

    if (ctx->uademain.currprefs->chipset_mask & CSMASK_AGA)
	/* FIXME */
	return 0;

    if (! copper_in_playfield (diw, hpos, ctx))
	return 0;

    t = cycles_for_plane[planes][hpos & 7];
#if 0
    if (t == -1)
	abort ();
#endif
    return t;
}

static void update_copper_1 (int until_hpos, struct uae_ctx *ctx)
{
    unsigned int vp, hp, vcmp, hcmp;
    int c_hpos = ctx->custom.cop_state.hpos;
    int c_vpos = ctx->custom.cop_state.vpos;

    vp = ctx->custom.vpos & (((ctx->custom.cop_state.i2 >> 8) & 0x7F) | 0x80);
    hp = ctx->custom.cop_state.count & (ctx->custom.cop_state.i2 & 0xFE);
    vcmp = ((ctx->custom.cop_state.i1 & (ctx->custom.cop_state.i2 | 0x8000)) >> 8);
    hcmp = (ctx->custom.cop_state.i1 & ctx->custom.cop_state.i2 & 0xFE);

    if (ctx->custom.cop_state.state == COP_wait2)
	ctx->custom.cop_state.state = COP_wait1b;

    for (;;) {
	if (c_hpos == (ctx->custom.maxhpos & ~1)) {
	    c_hpos = 0;
	    ctx->custom.cop_state.count = 0;
	    c_vpos++;
	}

	if (! dmaen (DMA_COPPER, ctx))
	    ctx->custom.cop_state.state = COP_stop;

	if (c_vpos > ctx->custom.vpos
	    || c_hpos > until_hpos
	    || ctx->custom.cop_state.state == COP_stop)
	    break;

	if (c_hpos - COP_OFFSET == ctx->custom.plfstrt)
	    copper_adjust_diw (&ctx->custom.cop_state, ctx);

	switch (ctx->custom.cop_state.state) {
	 case COP_rdelay1:
	    ctx->custom.cop_state.state = COP_read1;
	    break;

	 case COP_read1:
             if (copper_cant_read (ctx->custom.cop_state.vdiw, c_hpos, 0, ctx))
		break;

	    if (ctx->custom.cop_state.do_move) {
		ctx->custom.cop_state.do_move = 0;
		if (ctx->custom.cop_state.i1 < (ctx->custom.copcon & 2 ? ((ctx->uademain.currprefs->chipset_mask & CSMASK_AGA) ? 0 : 0x40u) : 0x80u)) {
		    ctx->custom.cop_state.state = COP_stop;
		    break;
		}
		switch (ctx->custom.cop_state.i1) {
		 case 0x088:
		    ctx->custom.cop_state.ip = ctx->custom.cop1lc;
		    ctx->custom.cop_state.state = COP_rdelay1;
		    break;
		 case 0x08A:
		    ctx->custom.cop_state.ip = ctx->custom.cop2lc;
		    ctx->custom.cop_state.state = COP_rdelay1;
		    break;
		 default:
                    custom_wput_1 (c_hpos, ctx->custom.cop_state.i1, ctx->custom.cop_state.i2, ctx);
		    break;
		}
		if (ctx->custom.cop_state.state != COP_read1)
		    break;
	    }
	    ctx->custom.cop_state.i1 = chipmem_bank.wget (ctx->custom.cop_state.ip, ctx);
	    ctx->custom.cop_state.ip += 2;
	    ctx->custom.cop_state.state = COP_read2;
	    break;

	 case COP_read2:
            if (copper_cant_read (ctx->custom.cop_state.vdiw, c_hpos, 0, ctx))
		break;
	    ctx->custom.cop_state.i2 = chipmem_bank.wget (ctx->custom.cop_state.ip, ctx);
	    ctx->custom.cop_state.ip += 2;
	    if (ctx->custom.cop_state.ignore_next) {
		ctx->custom.cop_state.ignore_next = 0;
		ctx->custom.cop_state.state = COP_read1;
		break;
	    }
	    if ((ctx->custom.cop_state.i1 & 1) == 0) {
		ctx->custom.cop_state.state = COP_read1;
		ctx->custom.cop_state.do_move = 1;
	    } else {
		vp = ctx->custom.vpos & (((ctx->custom.cop_state.i2 >> 8) & 0x7F) | 0x80);
		hp = ctx->custom.cop_state.count & (ctx->custom.cop_state.i2 & 0xFE);
		vcmp = ((ctx->custom.cop_state.i1 & (ctx->custom.cop_state.i2 | 0x8000)) >> 8);
		hcmp = (ctx->custom.cop_state.i1 & ctx->custom.cop_state.i2 & 0xFE);

		if ((ctx->custom.cop_state.i2 & 1) == 0) {
		    ctx->custom.cop_state.state = COP_wait1;
		    if (ctx->custom.cop_state.i1 == 0xFFFF && ctx->custom.cop_state.i2 == 0xFFFE)
			ctx->custom.cop_state.state = COP_stop;
		} else {
		    /* Skip instruction.  */
		    if ((vp > vcmp || (vp == vcmp && hp >= hcmp))
			&& ((ctx->custom.cop_state.i2 & 0x8000) != 0 || ! (DMACONR(ctx) & 0x4000)))
			ctx->custom.cop_state.ignore_next = 1;
		    ctx->custom.cop_state.state = COP_read1;
		}
	    }
	    break;

	 case COP_wait1:
            if (copper_cant_read (ctx->custom.cop_state.vdiw, c_hpos, 0, ctx))
		break;

	    /* fall through */

	 case COP_wait1b:
	    {
		int do_wait2 = ctx->custom.cop_state.state == COP_wait1b;
		ctx->custom.cop_state.state = COP_wait2;
		if (vp == vcmp) {
		    int t = ctx->custom.cop_state.count + 2;
		    int next_count = (t & ctx->custom.waitmasktab[ctx->custom.cop_state.i2 & 0xfe]) | hcmp;
		    int nexthpos;
		    if (next_count < t)
			next_count = t;
		    nexthpos = c_hpos + next_count - ctx->custom.cop_state.count;
		    if (nexthpos < (ctx->custom.maxhpos & ~1)) {
			if (c_hpos - COP_OFFSET < ctx->custom.plfstrt && nexthpos - COP_OFFSET >= ctx->custom.plfstrt)
			    copper_adjust_diw (&ctx->custom.cop_state, ctx);
			c_hpos = nexthpos;
			ctx->custom.cop_state.count = next_count;
			do_wait2 = 1;
		    }
		}
		if (! do_wait2)
		    break;
	    }

	    /* fall through */

	 case COP_wait2:
	    if (vp < vcmp) {
		if (c_hpos - COP_OFFSET < ctx->custom.plfstrt)
		    copper_adjust_diw (&ctx->custom.cop_state, ctx);

		c_vpos++;
		c_hpos = 0;
		ctx->custom.cop_state.count = 0;
		continue;
	    }
	    hp = ctx->custom.cop_state.count & (ctx->custom.cop_state.i2 & 0xFE);
	    if (vp == vcmp && hp < hcmp)
		break;
	    /* Now we know that the comparisons were successful.  */
	    if ((ctx->custom.cop_state.i2 & 0x8000) == 0x8000 || ! (DMACONR(ctx) & 0x4000))
		ctx->custom.cop_state.state = COP_read1;
	    else {
		/* We need to wait for the blitter.  It won't stop while
		 * we're in update_copper, so we _could_ as well proceed to
		 * until_hpos in one big step.  There are some tricky
		 * issues to be considered, though, so use the slow method
		 * for now.  */
		ctx->custom.cop_state.state = COP_bltwait;
	    }
	    break;

	 default:
	    /* Delay cycles.  */
	    break;	    
	}

	c_hpos += 2;
	if (! copper_in_playfield (ctx->custom.cop_state.vdiw, c_hpos, ctx))
	    ctx->custom.cop_state.count += 2;
    }
    ctx->custom.cop_state.hpos = c_hpos;
    ctx->custom.cop_state.vpos = c_vpos;
}

static inline void update_copper (int until_hpos, struct uae_ctx *ctx)
{
    if (ctx->custom.cop_state.vpos > ctx->custom.vpos
	|| ctx->custom.cop_state.hpos > until_hpos
	|| ctx->custom.cop_state.state == COP_stop)
	return;
    update_copper_1 (until_hpos, ctx);
}

static int dangerous_reg (int reg)
{
    /* Safe:
     * Bitplane pointers, control registers, modulos and data.
     * Sprite pointers, control registers, and data.
     * Color registers.  */
    if (reg >= 0xE0 && reg < 0x1C0)
	return 0;
    return 1;
}

static void prepare_copper_1 (struct uae_ctx *ctx)
{
    struct copper cst = ctx->custom.cop_state;
    unsigned int vp, hp, vcmp, hcmp;

    vp = ctx->custom.vpos & (((ctx->custom.cop_state.i2 >> 8) & 0x7F) | 0x80);
    hp = ctx->custom.cop_state.count & (ctx->custom.cop_state.i2 & 0xFE);
    vcmp = ((ctx->custom.cop_state.i1 & (ctx->custom.cop_state.i2 | 0x8000)) >> 8);
    hcmp = (ctx->custom.cop_state.i1 & ctx->custom.cop_state.i2 & 0xFE);

    if (cst.state == COP_wait2)
	cst.state = COP_wait1b;

    for (;;) {
	if (cst.hpos == (ctx->custom.maxhpos & ~1)) {
	    cst.hpos = 0;
	    cst.count = 0;
	    cst.vpos++;
	}

	if (! dmaen (DMA_COPPER, ctx))
	    cst.state = COP_stop;

	if (cst.vpos > ctx->custom.vpos
	    || cst.state == COP_stop)
	{
	    ctx->custom.eventtab[ev_copper].active = 0;
	    return;
	}

	if (cst.hpos - COP_OFFSET == ctx->custom.plfstrt)
	    copper_adjust_diw (&cst, ctx);

	switch (cst.state) {
	 case COP_rdelay1:
	    cst.state = COP_read1;
	    break;

	 case COP_read1:
            if (copper_cant_read (cst.vdiw, cst.hpos, 0, ctx))
		break;

	    if (cst.do_move) {
		cst.do_move = 0;
		if (cst.i1 < (ctx->custom.copcon & 2 ? ((ctx->uademain.currprefs->chipset_mask & CSMASK_AGA) ? 0 : 0x40u) : 0x80u)) {
		    cst.state = COP_stop;
		    ctx->custom.eventtab[ev_copper].active = 0;
		    return;
		} else if (dangerous_reg (cst.i1)) {
		    ctx->custom.eventtab[ev_copper].active = 1;
		    ctx->custom.eventtab[ev_copper].oldcycles = ctx->custom.cycles;
		    ctx->custom.eventtab[ev_copper].evtime = ctx->custom.cycles + cst.hpos - current_hpos (ctx) + (cst.vpos - ctx->custom.cop_state.vpos) * ctx->custom.maxhpos;
		    return;
		}
	    }

	    cst.i1 = chipmem_bank.wget (cst.ip, ctx);
	    cst.ip += 2;
	    cst.state = COP_read2;
	    break;

	 case COP_read2:
            if (copper_cant_read (cst.vdiw, cst.hpos, 0, ctx))
		break;
	    cst.i2 = chipmem_bank.wget (cst.ip, ctx);
	    cst.ip += 2;
	    if (cst.ignore_next) {
		cst.ignore_next = 0;
		cst.state = COP_read1;
		break;
	    }
	    if ((cst.i1 & 1) == 0) {
		cst.state = COP_read1;
		cst.do_move = 1;
	    } else {
		vp = ctx->custom.vpos & (((cst.i2 >> 8) & 0x7F) | 0x80);
		hp = cst.count & (cst.i2 & 0xFE);
		vcmp = ((cst.i1 & (cst.i2 | 0x8000)) >> 8);
		hcmp = (cst.i1 & cst.i2 & 0xFE);

		if ((cst.i2 & 1) == 0) {
		    cst.state = COP_wait1;
		    if (cst.i1 == 0xFFFF && cst.i2 == 0xFFFE)
			cst.state = COP_stop;
		} else {
		    /* Skip instruction.  */
		    if ((vp > vcmp || (vp == vcmp && hp >= hcmp))
			&& ((cst.i2 & 0x8000) != 0 || ! (DMACONR(ctx) & 0x4000)))
			cst.ignore_next = 1;
		    cst.state = COP_read1;
		}
	    }
	    break;

	 case COP_wait1:
            if (copper_cant_read (cst.vdiw, cst.hpos, 0, ctx))
		break;

	    /* fall through */

	 case COP_wait1b:
	    {
		int do_wait2 = cst.state == COP_wait1b;
		cst.state = COP_wait2;
		if (vp == vcmp) {
		    int t = cst.count + 2;
		    int next_count = (t & ctx->custom.waitmasktab[cst.i2 & 0xfe]) | hcmp;
		    int nexthpos;
		    if (next_count < t)
			next_count = t;
		    nexthpos = cst.hpos + next_count - cst.count;
		    if (nexthpos < (ctx->custom.maxhpos & ~1)) {
			if (cst.hpos - COP_OFFSET < ctx->custom.plfstrt && nexthpos - COP_OFFSET >= ctx->custom.plfstrt)
			    copper_adjust_diw (&cst, ctx);
			cst.hpos = nexthpos;
			cst.count = next_count;
			do_wait2 = 1;
		    }
		}
		if (! do_wait2)
		    break;
	    }

	    /* fall through */
	    
	 case COP_wait2:
	    if (vp < vcmp) {
		if (cst.hpos - COP_OFFSET < ctx->custom.plfstrt)
		    copper_adjust_diw (&cst, ctx);

		cst.vpos++;
		cst.count = 0;
		cst.hpos = 0;
		continue;
	    }
	    hp = cst.count & (cst.i2 & 0xFE);
	    if (vp == vcmp && hp < hcmp)
		break;
#if 0
	    if (nexthpos != -1)
		if (nexthpos != cst.count)
		    fprintf (stderr,"ERROR\n");
	    nexthpos = -1;
#endif
	    /* Now we know that the comparisons were successful.  */
	    if ((cst.i2 & 0x8000) == 0x8000 || ! (DMACONR(ctx) & 0x4000))
		cst.state = COP_read1;
	    else {
		/* We need to wait for the blitter.  It won't stop while
		 * we're in update_copper, so we _could_ as well proceed to
		 * until_hpos in one big step.  There are some tricky
		 * issues to be considered, though, so use the slow method
		 * for now.  */
		cst.state = COP_bltwait;
	    }
	    break;

	 default:
	    /* Delay cycles.  */
	    break;	    
	}

	cst.hpos += 2;
	if (! copper_in_playfield (cst.vdiw, cst.hpos, ctx))
	    cst.count += 2;
    }
}

static void do_copper (struct uae_ctx *ctx)
{
  int hpos = current_hpos (ctx);
  update_copper (hpos, ctx);
  prepare_copper (ctx);
  if (ctx->custom.eventtab[ev_copper].evtime == ctx->custom.cycles && ctx->custom.eventtab[ev_copper].active)
    abort ();
}

static void vsync_handler (struct uae_ctx *ctx)
{
    if (ctx->uademain.currprefs->m68k_speed == -1)
	ctx->custom.rpt_did_reset = 0;

    INTREQ (0x8020, ctx);

    if (ctx->uademain.quit_program > 0)
	return;

    /* For now, let's only allow this to change at vsync time.  It gets too
     * hairy otherwise.  */
    if (ctx->custom.beamcon0 != ctx->custom.new_beamcon0)
	init_hz (ctx);

    ctx->custom.lof_changed = 0;

    ctx->custom.cop_state.ip = ctx->custom.cop1lc;
    ctx->custom.cop_state.state = COP_read1;
    ctx->custom.cop_state.vpos = 0;
    ctx->custom.cop_state.hpos = 0;
    ctx->custom.cop_state.count = 0;
    ctx->custom.cop_state.do_move = 0;
    ctx->custom.cop_state.ignore_next = 0;
    ctx->custom.cop_state.vdiw = DIW_waiting_start;

#ifdef HAVE_GETTIMEOFDAY
    {
	struct timeval tv;
	unsigned long int newtime;

	gettimeofday(&tv,NULL);
	newtime = (tv.tv_sec-ctx->custom.seconds_base) * 1000 + tv.tv_usec / 1000;

	if (!ctx->custom.bogusframe) {
	    ctx->custom.lastframetime = newtime - ctx->custom.msecs;
	    ctx->custom.frametime += ctx->custom.lastframetime;
	    ctx->custom.timeframes++;
	}
	ctx->custom.msecs = newtime;
	ctx->custom.bogusframe = 0;
    }
#endif
    CIA_vsync_handler(ctx);
}

static void hsync_handler (struct uae_ctx *ctx)
{
    int nr;

    ctx->custom.eventtab[ev_hsync].evtime += ctx->custom.cycles - ctx->custom.eventtab[ev_hsync].oldcycles;
    ctx->custom.eventtab[ev_hsync].oldcycles = ctx->custom.cycles;

    CIA_hsync_handler(ctx);
  
    update_audio(ctx);
    
    /* Sound data is fetched at the beginning of each line */
    for (nr = 0; nr < 4; nr++) {
	struct audio_channel_data *cdp = ctx->audio.audio_channel + nr;

	if (cdp->data_written == 2) {
	    cdp->data_written = 0;

#if AUDIO_DEBUG	   
	    if (cdp->state != 0 && cdp->pt >= cdp->ptend) {
		fprintf(stderr, "Audio DMA fetch overrun on channel %d: %.8x/%.8x\n", nr, cdp->pt, cdp->ptend);
	    }
#endif

	    cdp->nextdat = chipmem_bank.wget(cdp->pt, ctx);

	    cdp->nextdatpt = cdp->pt;
	    cdp->nextdatptend = cdp->ptend;

	    if (cdp->wlen != 1)
		cdp->pt += 2;

	    if (cdp->state == 2 || cdp->state == 3) {
		if (cdp->wlen == 1) {
		    cdp->pt = cdp->lc;
		    cdp->ptend = cdp->lc + 2 * (cdp->len ? cdp->len : 65536);
		    cdp->wlen = cdp->len;
		    cdp->intreq2 = 1;
		    if (ctx->audio.write_audio_state != NULL) {
			    uade_write_audio_set_state(ctx->audio.write_audio_state, nr,
						       PET_START_BUFFER, 0);
		    }
		} else {
		    cdp->wlen = (cdp->wlen - 1) & 0xFFFF;
		}
	    }
	}
    }
  
    if (++ctx->custom.vpos == (ctx->custom.maxvpos + (ctx->custom.lof != 0))) {
	ctx->custom.vpos = 0;
	vsync_handler(ctx);
    }
  
    ctx->custom.is_lastline = ctx->custom.vpos + 1 == ctx->custom.maxvpos + (ctx->custom.lof != 0) && ctx->uademain.currprefs->m68k_speed == -1 && ! ctx->custom.rpt_did_reset;
}

static void init_eventtab (struct uae_ctx *ctx)
{
    int i;

    for(i = 0; i < ev_max; i++) {
	ctx->custom.eventtab[i].active = 0;
	ctx->custom.eventtab[i].oldcycles = 0;
    }

    ctx->custom.eventtab[ev_cia].handler = CIA_handler;
    ctx->custom.eventtab[ev_copper].handler = do_copper;
    ctx->custom.eventtab[ev_hsync].handler = hsync_handler;
    ctx->custom.eventtab[ev_hsync].evtime = ctx->custom.maxhpos + ctx->custom.cycles;
    ctx->custom.eventtab[ev_hsync].active = 1;

    events_schedule (ctx);
}

void customreset(struct uae_ctx *ctx)
{
#ifdef HAVE_GETTIMEOFDAY
    struct timeval tv;
#endif

    ctx->custom.total_skipped = 0;
    ctx->custom.lof_changed = 0;

    ctx->custom.maxhpos = MAXHPOS_PAL;
    ctx->custom.maxvpos = MAXVPOS_PAL;
    ctx->custom.ntscmode = 0;

    CIA_reset (ctx);
    ctx->custom.cycles = 0;
    ctx->newcpu.regs.spcflags &= SPCFLAG_BRK;

    ctx->custom.vpos = 0;
    ctx->custom.lof = 0;

    ctx->custom.dmacon = ctx->custom.intena = 0;
    ctx->custom.cop_state.state = COP_stop;
    ctx->custom.copcon = 0;
    ctx->custom.cycles = 0;

    ctx->custom.new_beamcon0 = ctx->custom.ntscmode ? 0x00 : 0x20;
    init_hz (ctx);

    audio_reset(ctx);

    init_eventtab (ctx);

#ifdef HAVE_GETTIMEOFDAY
    gettimeofday (&tv, NULL);
    ctx->custom.seconds_base = tv.tv_sec;
    ctx->custom.bogusframe = 1;
#endif
}

void dumpcustom (struct uae_ctx *ctx)
{
    write_log ("DMACON: %x INTENA: %x INTREQ: %x VPOS: %x HPOS: %x CYCLES: %ld\n", DMACONR(ctx),
	       (unsigned int)ctx->custom.intena, (unsigned int)ctx->custom.intreq, (unsigned int)ctx->custom.vpos, (unsigned int)current_hpos(ctx), ctx->custom.cycles);
    write_log ("COP1LC: %08lx, COP2LC: %08lx\n", (unsigned long)ctx->custom.cop1lc, (unsigned long)ctx->custom.cop2lc);
    if (ctx->custom.timeframes) {
	write_log ("Average frame time: %d ms [frames: %d time: %d]\n",
		   ctx->custom.frametime / ctx->custom.timeframes, ctx->custom.timeframes, ctx->custom.frametime);
	if (ctx->custom.total_skipped)
	    write_log ("Skipped frames: %d\n", ctx->custom.total_skipped);
    }
}

int intlev (struct uae_ctx *ctx)
{
    uae_u16 imask = ctx->custom.intreq & ctx->custom.intena;
    if (imask && (ctx->custom.intena & 0x4000)){
	if (imask & 0x2000) return 6;
	if (imask & 0x1800) return 5;
	if (imask & 0x0780) return 4;
	if (imask & 0x0070) return 3;
	if (imask & 0x0008) return 2;
	if (imask & 0x0007) return 1;
    }
    return -1;
}

static void gen_custom_tables (struct uae_ctx *ctx)
{
    int i;
    for (i = 0; i < 256; i++) {
	unsigned int j;
	for (j = 0; j < 511; j = (j << 1) | 1)
	    if ((i & ~j) == 0)
		ctx->custom.waitmasktab[i] = ~j;
    }
}

void custom_init (struct uae_ctx *ctx)
{
    gen_custom_tables (ctx);
}

/* Custom chip memory bank */

static uae_u32 custom_lget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static uae_u32 custom_wget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static uae_u32 custom_bget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static void custom_lput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
static void custom_wput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
static void custom_bput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;

addrbank custom_bank = {
    custom_lget, custom_wget, custom_bget,
    custom_lput, custom_wput, custom_bput,
    default_xlate, default_check
};

static uae_u32 REGPARAM2 custom_wget (uaecptr addr, struct uae_ctx *ctx)
{
    switch (addr & 0x1FE) {
     case 0x002: return DMACONR(ctx);
     case 0x004: return VPOSR(ctx);
     case 0x006: return VHPOSR(ctx);

     case 0x008: return DSKDATR();

     case 0x00A: return JOY0DAT();
     case 0x00C: return JOY1DAT();
     case 0x00E: return CLXDAT();
     case 0x010: return ADKCONR(ctx);

     case 0x012: return POT0DAT(ctx);
     case 0x016: return POTGOR(ctx);
     case 0x01A: return DSKBYTR();
     case 0x01C: return INTENAR(ctx);
     case 0x01E: return INTREQR(ctx);
     case 0x07C: return DENISEID(ctx);
     default:
        // fprintf(stderr,"Non-read register read in custom chipset ($dff%x)",addr);
        custom_wput(addr, 0, ctx);
	return 0xffff;
    }
}

static uae_u32 REGPARAM2 custom_bget (uaecptr addr, struct uae_ctx *ctx)
{
    return custom_wget(addr & 0xfffe, ctx) >> (addr & 1 ? 0 : 8);
}

static uae_u32 REGPARAM2 custom_lget (uaecptr addr, struct uae_ctx *ctx)
{
    return ((uae_u32) custom_wget(addr & 0xfffe, ctx) << 16) | custom_wget((addr+2) & 0xfffe, ctx);
}

static void REGPARAM2 custom_wput_1 (int hpos, uaecptr addr, uae_u32 value,
                                     struct uae_ctx *ctx)
{

    addr &= 0x1FE;
    switch (addr) {
     case 0x020: DSKPTH (value); break;
     case 0x022: DSKPTL (value); break;
     case 0x024: DSKLEN (value); break;
     case 0x026: DSKDAT (value); break;

    case 0x02A: VPOSW (value, ctx); break;
     case 0x2E:  COPCON (value, ctx); break;
     case 0x34: POTGO (value, ctx); break;
     case 0x040: BLTCON0 (value); break;
     case 0x042: BLTCON1 (value); break;

     case 0x044: BLTAFWM (value); break;
     case 0x046: BLTALWM (value); break;

     case 0x050: BLTAPTH (value); break;
     case 0x052: BLTAPTL (value); break;
     case 0x04C: BLTBPTH (value); break;
     case 0x04E: BLTBPTL (value); break;
     case 0x048: BLTCPTH (value); break;
     case 0x04A: BLTCPTL (value); break;
     case 0x054: BLTDPTH (value); break;
     case 0x056: BLTDPTL (value); break;

     case 0x058: BLTSIZE (value); break;

     case 0x064: BLTAMOD (value); break;
     case 0x062: BLTBMOD (value); break;
     case 0x060: BLTCMOD (value); break;
     case 0x066: BLTDMOD (value); break;

     case 0x070: BLTCDAT (value); break;
     case 0x072: BLTBDAT (value); break;
     case 0x074: BLTADAT (value); break;

     case 0x07E: DSKSYNC (value); break;

     case 0x080: COP1LCH (value, ctx); break;
     case 0x082: COP1LCL (value, ctx); break;
     case 0x084: COP2LCH (value, ctx); break;
     case 0x086: COP2LCL (value, ctx); break;

     case 0x088: COPJMP1 (value, ctx); break;
     case 0x08A: COPJMP2 (value, ctx); break;

     case 0x08E: DIWSTRT (hpos, value); break;
     case 0x090: DIWSTOP (hpos, value); break;
     case 0x092: DDFSTRT (hpos, value); break;
     case 0x094: DDFSTOP (hpos, value); break;

     case 0x096: DMACON (value, ctx); break;
     case 0x098: CLXCON (value); break;
     case 0x09A: INTENA (value, ctx); break;
     case 0x09C: INTREQ (value, ctx); break;
     case 0x09E: ADKCON (value, ctx); break;

     case 0x0A0: AUDxLCH (0, value, ctx); break;
     case 0x0A2: AUDxLCL (0, value, ctx); break;
     case 0x0A4: AUDxLEN (0, value, ctx); break;
     case 0x0A6: AUDxPER (0, value, ctx); break;
     case 0x0A8: AUDxVOL (0, value, ctx); break;
     case 0x0AA: AUDxDAT (0, value, ctx); break;

     case 0x0B0: AUDxLCH (1, value, ctx); break;
     case 0x0B2: AUDxLCL (1, value, ctx); break;
     case 0x0B4: AUDxLEN (1, value, ctx); break;
     case 0x0B6: AUDxPER (1, value, ctx); break;
     case 0x0B8: AUDxVOL (1, value, ctx); break;
     case 0x0BA: AUDxDAT (1, value, ctx); break;

     case 0x0C0: AUDxLCH (2, value, ctx); break;
     case 0x0C2: AUDxLCL (2, value, ctx); break;
     case 0x0C4: AUDxLEN (2, value, ctx); break;
     case 0x0C6: AUDxPER (2, value, ctx); break;
     case 0x0C8: AUDxVOL (2, value, ctx); break;
     case 0x0CA: AUDxDAT (2, value, ctx); break;

     case 0x0D0: AUDxLCH (3, value, ctx); break;
     case 0x0D2: AUDxLCL (3, value, ctx); break;
     case 0x0D4: AUDxLEN (3, value, ctx); break;
     case 0x0D6: AUDxPER (3, value, ctx); break;
     case 0x0D8: AUDxVOL (3, value, ctx); break;
     case 0x0DA: AUDxDAT (3, value, ctx); break;

     case 0x0E0: BPLPTH (hpos, value, 0); break;
     case 0x0E2: BPLPTL (hpos, value, 0); break;
     case 0x0E4: BPLPTH (hpos, value, 1); break;
     case 0x0E6: BPLPTL (hpos, value, 1); break;
     case 0x0E8: BPLPTH (hpos, value, 2); break;
     case 0x0EA: BPLPTL (hpos, value, 2); break;
     case 0x0EC: BPLPTH (hpos, value, 3); break;
     case 0x0EE: BPLPTL (hpos, value, 3); break;
     case 0x0F0: BPLPTH (hpos, value, 4); break;
     case 0x0F2: BPLPTL (hpos, value, 4); break;
     case 0x0F4: BPLPTH (hpos, value, 5); break;
     case 0x0F6: BPLPTL (hpos, value, 5); break;
     case 0x0F8: BPLPTH (hpos, value, 6); break;
     case 0x0FA: BPLPTL (hpos, value, 6); break;
     case 0x0FC: BPLPTH (hpos, value, 7); break;
     case 0x0FE: BPLPTL (hpos, value, 7); break;

     case 0x100: BPLCON0 (hpos, value); break;
     case 0x102: BPLCON1 (hpos, value); break;
     case 0x104: BPLCON2 (hpos, value); break;
     case 0x106: BPLCON3 (hpos, value); break;

     case 0x108: BPL1MOD (hpos, value); break;
     case 0x10A: BPL2MOD (hpos, value); break;

     case 0x110: BPL1DAT (value); break;
     case 0x112: BPL2DAT (value); break;
     case 0x114: BPL3DAT (value); break;
     case 0x116: BPL4DAT (value); break;
     case 0x118: BPL5DAT (value); break;
     case 0x11A: BPL6DAT (value); break;
     case 0x11C: BPL7DAT (value); break;
     case 0x11E: BPL8DAT (value); break;

     case 0x180: case 0x182: case 0x184: case 0x186: case 0x188: case 0x18A:
     case 0x18C: case 0x18E: case 0x190: case 0x192: case 0x194: case 0x196:
     case 0x198: case 0x19A: case 0x19C: case 0x19E: case 0x1A0: case 0x1A2:
     case 0x1A4: case 0x1A6: case 0x1A8: case 0x1AA: case 0x1AC: case 0x1AE:
     case 0x1B0: case 0x1B2: case 0x1B4: case 0x1B6: case 0x1B8: case 0x1BA:
     case 0x1BC: case 0x1BE:
	COLOR (hpos, value & 0xFFF, (addr & 0x3E) / 2);
	break;
     case 0x120: case 0x124: case 0x128: case 0x12C:
     case 0x130: case 0x134: case 0x138: case 0x13C:
	SPRxPTH (hpos, value, (addr - 0x120) / 4);
	break;
     case 0x122: case 0x126: case 0x12A: case 0x12E:
     case 0x132: case 0x136: case 0x13A: case 0x13E:
	SPRxPTL (hpos, value, (addr - 0x122) / 4);
	break;
     case 0x140: case 0x148: case 0x150: case 0x158:
     case 0x160: case 0x168: case 0x170: case 0x178:
	SPRxPOS (hpos, value, (addr - 0x140) / 8);
	break;
     case 0x142: case 0x14A: case 0x152: case 0x15A:
     case 0x162: case 0x16A: case 0x172: case 0x17A:
	SPRxCTL (hpos, value, (addr - 0x142) / 8);
	break;
     case 0x144: case 0x14C: case 0x154: case 0x15C:
     case 0x164: case 0x16C: case 0x174: case 0x17C:
	SPRxDATA (hpos, value, (addr - 0x144) / 8);
	break;
     case 0x146: case 0x14E: case 0x156: case 0x15E:
     case 0x166: case 0x16E: case 0x176: case 0x17E:
	SPRxDATB (hpos, value, (addr - 0x146) / 8);
	break;

     case 0x36: JOYTEST (value); break;
     case 0x5A: BLTCON0L (value); break;
     case 0x5C: BLTSIZV (value); break;
     case 0x5E: BLTSIZH (value); break;
     case 0x1E4: DIWHIGH (hpos, value); break;
     case 0x10C: BPLCON4 (hpos, value); break;
     case 0x1FC: FMODE (value); break;

       /* shd's beamcon 0 patch */
    case 0x1DC: BEAMCON0 (value, ctx); break;

    }
}

static void REGPARAM2 custom_wput (uaecptr addr, uae_u32 value, struct uae_ctx *ctx)
{
    int hpos = current_hpos (ctx);
    update_copper (hpos, ctx);
    custom_wput_1 (hpos, addr, value, ctx);
}

static void REGPARAM2 custom_bput (uaecptr addr, uae_u32 value, struct uae_ctx *ctx)
{
    /* Is this correct now? (There are people who bput things to the upper byte of AUDxVOL). */
    uae_u16 rval = (value << 8) | (value & 0xFF);
    //    uae_u16 rval = value & 0xFF;
    //    addr=(uaecptr) (((char*) addr)-1);
    custom_wput(addr, rval, ctx);
}

static void REGPARAM2 custom_lput(uaecptr addr, uae_u32 value, struct uae_ctx *ctx)
{
    custom_wput(addr & 0xfffe, value >> 16, ctx);
    custom_wput((addr+2) & 0xfffe, (uae_u16) value, ctx);
}
