 /*
  * UAE - The Un*x Amiga Emulator
  *
  * CIA chip support
  *
  * Copyright 1995 Bernd Schmidt, Alessandro Bissacco
  * Copyright 1996, 1997 Stefan Reinauer, Christian Schmitt
  */

#include "sysconfig.h"
#include "sysdeps.h"
#include <assert.h>

#include "options.h"
#include "events.h"
#include "memory.h"
#include "custom.h"
#include "cia.h"

#include "uadectl.h"

#define DIV10 5 /* Yes, a bad identifier. */

/* battclock stuff */
#define RTC_D_ADJ      8
#define RTC_D_IRQ      4
#define RTC_D_BUSY     2
#define RTC_D_HOLD     1
#define RTC_E_t1       8
#define RTC_E_t0       4
#define RTC_E_INTR     2
#define RTC_E_MASK     1
#define RTC_F_TEST     8
#define RTC_F_24_12    4
#define RTC_F_STOP     2
#define RTC_F_RSET     1

static void setclr(unsigned int *p, unsigned int val)
{
    if (val & 0x80) {
	*p |= val & 0x7F;
    } else {
	*p &= ~val;
    }
}

static void RethinkICRA(struct uae_ctx *ctx)
{
    if (ctx->cia.ciaaimask & ctx->cia.ciaaicr) {
	ctx->cia.ciaaicr |= 0x80;
	custom_bank.wput(0xDFF09C,0x8008, ctx);
    } else {
	ctx->cia.ciaaicr &= 0x7F;
/*	custom_bank.wput(0xDFF09C,0x0008);*/
    }
}

static void RethinkICRB(struct uae_ctx *ctx)
{
#if 0 /* ??? What's this then? */
    if (ctx->cia.ciabicr & 0x10) {
	custom_bank.wput(0xDFF09C,0x9000, ctx);
    }
#endif
    if (ctx->cia.ciabimask & ctx->cia.ciabicr) {
	ctx->cia.ciabicr |= 0x80;
	custom_bank.wput(0xDFF09C,0xA000, ctx);
    } else {
	ctx->cia.ciabicr &= 0x7F;
/*	custom_bank.wput(0xDFF09C,0x2000);*/
    }
}

static void CIA_update(struct uae_ctx *ctx)
{
    unsigned long int ccount = ctx->custom.cycles - ctx->custom.eventtab[ev_cia].oldcycles + ctx->cia.lastdiv10;
    unsigned long int ciaclocks = ccount / DIV10;

    int aovfla = 0, aovflb = 0, bovfla = 0, bovflb = 0;

    ctx->cia.lastdiv10 = ctx->cia.div10;
    ctx->cia.div10 = ccount % DIV10;

    /* CIA A timers */
    if ((ctx->cia.ciaacra & 0x21) == 0x01) {
	assert((ctx->cia.ciaata+1) >= ciaclocks);
	if ((ctx->cia.ciaata+1) == ciaclocks) {
	    aovfla = 1;
	    if ((ctx->cia.ciaacrb & 0x61) == 0x41) {
		if (ctx->cia.ciaatb-- == 0) aovflb = 1;
	    }
	}
	ctx->cia.ciaata -= ciaclocks;
    }
    if ((ctx->cia.ciaacrb & 0x61) == 0x01) {
	assert((ctx->cia.ciaatb+1) >= ciaclocks);
	if ((ctx->cia.ciaatb+1) == ciaclocks) aovflb = 1;
	ctx->cia.ciaatb -= ciaclocks;
    }

    /* CIA B timers */
    if ((ctx->cia.ciabcra & 0x21) == 0x01) {
	assert((ctx->cia.ciabta+1) >= ciaclocks);
	if ((ctx->cia.ciabta+1) == ciaclocks) {
	    bovfla = 1;
	    if ((ctx->cia.ciabcrb & 0x61) == 0x41) {
		if (ctx->cia.ciabtb-- == 0) bovflb = 1;
	    }
	}
	ctx->cia.ciabta -= ciaclocks;
    }
    if ((ctx->cia.ciabcrb & 0x61) == 0x01) {
	assert ((ctx->cia.ciabtb+1) >= ciaclocks);
	if ((ctx->cia.ciabtb+1) == ciaclocks) bovflb = 1;
	ctx->cia.ciabtb -= ciaclocks;
    }
    if (aovfla) {
	ctx->cia.ciaaicr |= 1; RethinkICRA(ctx);
	ctx->cia.ciaata = ctx->cia.ciaala;
	if (ctx->cia.ciaacra & 0x8) ctx->cia.ciaacra &= ~1;
    }
    if (aovflb) {
	ctx->cia.ciaaicr |= 2; RethinkICRA(ctx);
	ctx->cia.ciaatb = ctx->cia.ciaalb;
	if (ctx->cia.ciaacrb & 0x8) ctx->cia.ciaacrb &= ~1;
    }
    if (bovfla) {
	ctx->cia.ciabicr |= 1; RethinkICRB(ctx);
	ctx->cia.ciabta = ctx->cia.ciabla;
	if (ctx->cia.ciabcra & 0x8) ctx->cia.ciabcra &= ~1;
    }
    if (bovflb) {
	ctx->cia.ciabicr |= 2; RethinkICRB(ctx);
	ctx->cia.ciabtb = ctx->cia.ciablb;
	if (ctx->cia.ciabcrb & 0x8) ctx->cia.ciabcrb &= ~1;
    }
}

static void CIA_calctimers(struct uae_ctx *ctx)
{
    int ciaatimea = -1, ciaatimeb = -1, ciabtimea = -1, ciabtimeb = -1;

    ctx->custom.eventtab[ev_cia].oldcycles = ctx->custom.cycles;

    if ((ctx->cia.ciaacra & 0x21) == 0x01) {
	ciaatimea = (DIV10-ctx->cia.div10) + DIV10*ctx->cia.ciaata;
    }
    if ((ctx->cia.ciaacrb & 0x61) == 0x41) {
	/* Timer B will not get any pulses if Timer A is off. */
	if (ciaatimea >= 0) {
	    /* If Timer A is in one-shot mode, and Timer B needs more than
	     * one pulse, it will not underflow. */
	    if (ctx->cia.ciaatb == 0 || (ctx->cia.ciaacra & 0x8) == 0) {
		/* Otherwise, we can determine the time of the underflow. */
		ciaatimeb = ciaatimea + ctx->cia.ciaala * DIV10 * ctx->cia.ciaatb;
	    }
	}
    }
    if ((ctx->cia.ciaacrb & 0x61) == 0x01) {
	ciaatimeb = (DIV10-ctx->cia.div10) + DIV10*ctx->cia.ciaatb;
    }

    if ((ctx->cia.ciabcra & 0x21) == 0x01) {
	ciabtimea = (DIV10-ctx->cia.div10) + DIV10*ctx->cia.ciabta;
    }
    if ((ctx->cia.ciabcrb & 0x61) == 0x41) {
	/* Timer B will not get any pulses if Timer A is off. */
	if (ciabtimea >= 0) {
	    /* If Timer A is in one-shot mode, and Timer B needs more than
	     * one pulse, it will not underflow. */
	    if (ctx->cia.ciabtb == 0 || (ctx->cia.ciabcra & 0x8) == 0) {
		/* Otherwise, we can determine the time of the underflow. */
		ciabtimeb = ciabtimea + ctx->cia.ciabla * DIV10 * ctx->cia.ciabtb;
	    }
	}
    }
    if ((ctx->cia.ciabcrb & 0x61) == 0x01) {
	ciabtimeb = (DIV10-ctx->cia.div10) + DIV10*ctx->cia.ciabtb;
    }
    ctx->custom.eventtab[ev_cia].active = (ciaatimea != -1 || ciaatimeb != -1
			       || ciabtimea != -1 || ciabtimeb != -1);
    if (ctx->custom.eventtab[ev_cia].active) {
	unsigned long int ciatime = ~0L;
	if (ciaatimea != -1)
	  ciatime = ciaatimea;
	if (ciaatimeb != -1 && ((unsigned long int) ciaatimeb) < ciatime)
	  ciatime = ciaatimeb;
	if (ciabtimea != -1 && ((unsigned long int) ciabtimea) < ciatime)
	  ciatime = ciabtimea;
	if (ciabtimeb != -1 && ((unsigned long int) ciabtimeb) < ciatime)
	  ciatime = ciabtimeb;
	ctx->custom.eventtab[ev_cia].evtime = ciatime + ctx->custom.cycles;
    }
    events_schedule(ctx);
}

void CIA_handler(struct uae_ctx *ctx)
{
    CIA_update(ctx);
    CIA_calctimers(ctx);
}

void diskindex_handler(struct uae_ctx *ctx)
{
    ctx->custom.eventtab[ev_diskindex].evtime += ctx->custom.cycles - ctx->custom.eventtab[ev_diskindex].oldcycles;
    ctx->custom.eventtab[ev_diskindex].oldcycles = ctx->custom.cycles;
/*    fprintf(stderr,".\n");*/
    ctx->cia.ciabicr |= 0x10;
    RethinkICRB(ctx);
}

void CIA_hsync_handler(struct uae_ctx *ctx)
{
    if (ctx->cia.ciabtodon)
	ctx->cia.ciabtod++;
    ctx->cia.ciabtod &= 0xFFFFFF;

    if (ctx->cia.ciabtod == ctx->cia.ciabalarm) {
	ctx->cia.ciabicr |= 4; RethinkICRB(ctx);
    }

}

void CIA_vsync_handler(struct uae_ctx *ctx)
{
    if (ctx->cia.ciaatodon)
	ctx->cia.ciaatod++;
    ctx->cia.ciaatod &= 0xFFFFFF;
    if (ctx->cia.ciaatod == ctx->cia.ciaaalarm) {
	ctx->cia.ciaaicr |= 4; RethinkICRA(ctx);
    }
}

static uae_u8 ReadCIAA(unsigned int addr, struct uae_ctx *ctx)
{
    unsigned int tmp;

    switch(addr & 0xf) {
     case 0:
	tmp = 0;
	if ((JSEM_ISMOUSE (0, ctx->uademain.currprefs))
	    || (!JSEM_ISMOUSE (0, ctx->uademain.currprefs) && !(ctx->custom.joy0button & 1)))
	    tmp |= 0x40;
	if (!(ctx->custom.joy1button & 1))
	    tmp |= 0x80;
	return tmp;
     case 1:
	return ctx->cia.ciaaprb;
     case 2:
	return ctx->cia.ciaadra;
     case 3:
	return ctx->cia.ciaadrb;
     case 4:
	return ctx->cia.ciaata & 0xff;
     case 5:
	return ctx->cia.ciaata >> 8;
     case 6:
	return ctx->cia.ciaatb & 0xff;
     case 7:
	return ctx->cia.ciaatb >> 8;
     case 8:
	if (ctx->cia.ciaatlatch) {
	    ctx->cia.ciaatlatch = 0;
	    return ctx->cia.ciaatol & 0xff;
	} else
	    return ctx->cia.ciaatod & 0xff;
     case 9:
	if (ctx->cia.ciaatlatch)
	    return (ctx->cia.ciaatol >> 8) & 0xff;
	else
	    return (ctx->cia.ciaatod >> 8) & 0xff;
     case 10:
	ctx->cia.ciaatlatch = 1;
	ctx->cia.ciaatol = ctx->cia.ciaatod; /* ??? only if not already latched? */
	return (ctx->cia.ciaatol >> 16) & 0xff;
     case 12:
	if (ctx->cia.ciaasdr == 1) ctx->cia.ciaasdr_unread = 2;
	return ctx->cia.ciaasdr;
     case 13:
	tmp = ctx->cia.ciaaicr; ctx->cia.ciaaicr = 0; RethinkICRA(ctx); return tmp;
     case 14:
	return ctx->cia.ciaacra;
     case 15:
	return ctx->cia.ciaacrb;
    }
    return 0;
}

static uae_u8 ReadCIAB(unsigned int addr, struct uae_ctx *ctx)
{
    unsigned int tmp;

    switch(addr & 0xf) {
     case 0:
	return ctx->cia.ciabpra;
     case 1:
	return ctx->cia.ciabprb;
     case 2:
	return ctx->cia.ciabdra;
     case 3:
	return ctx->cia.ciabdrb;
     case 4:
	return ctx->cia.ciabta & 0xff;
     case 5:
	return ctx->cia.ciabta >> 8;
     case 6:
	return ctx->cia.ciabtb & 0xff;
     case 7:
	return ctx->cia.ciabtb >> 8;
     case 8:
	if (ctx->cia.ciabtlatch) {
	    ctx->cia.ciabtlatch = 0;
	    return ctx->cia.ciabtol & 0xff;
	} else
	    return ctx->cia.ciabtod & 0xff;
     case 9:
	if (ctx->cia.ciabtlatch)
	    return (ctx->cia.ciabtol >> 8) & 0xff;
	else
	    return (ctx->cia.ciabtod >> 8) & 0xff;
     case 10:
	ctx->cia.ciabtlatch = 1;
	ctx->cia.ciabtol = ctx->cia.ciabtod;
	return (ctx->cia.ciabtol >> 16) & 0xff;
     case 12:
	return ctx->cia.ciabsdr;
     case 13:
	tmp = ctx->cia.ciabicr; ctx->cia.ciabicr = 0; RethinkICRB(ctx);
	return tmp;
     case 14:
	return ctx->cia.ciabcra;
     case 15:
	return ctx->cia.ciabcrb;
    }
    return 0;
}

static void WriteCIAA(uae_u16 addr,uae_u8 val, struct uae_ctx *ctx)
{
    switch(addr & 0xf) {
     case 0:
	ctx->cia.ciaapra = (ctx->cia.ciaapra & ~0x3) | (val & 0x3); 
	ctx->cia.gui_ledstate = 0;
	if (!ctx->cia.gui_ledstate_forced) {
	  ctx->cia.gui_ledstate = (~ctx->cia.ciaapra & 2) >> 1;
	} else {
	  ctx->cia.gui_ledstate = ctx->cia.gui_ledstate_forced & 1;
	}
	break;
     case 1:
	ctx->cia.ciaaprb = val;
	if (ctx->cia.prtopen==1) {
#ifndef __DOS__
	    fprintf (ctx->cia.prttmp, "%c",val);
#else
	    fputc (val, ctx->cia.prttmp);
	    fflush (ctx->cia.prttmp);
#endif
	    if (val==0x04) {
#if defined(__unix) && !defined(__BEOS__) && !defined(__DOS__)
		pclose (ctx->cia.prttmp);
#else
		fclose (ctx->cia.prttmp);
#endif
		ctx->cia.prtopen = 0;
	    }
	} else {
#if defined(__unix) && !defined(__BEOS__) && !defined(__DOS__)
	  // ctx->cia.prttmp = (FILE *)popen ((const char *)currprefs.prtname, "w");
#else
	  // ctx->cia.prttmp = (FILE *)fopen ((const char *)currprefs.prtname, "wb");
#endif
	    ctx->cia.prttmp = stderr;
	    if (ctx->cia.prttmp != NULL) {
		ctx->cia.prtopen = 1;
#ifndef __DOS__
		fprintf (ctx->cia.prttmp,"%c",val);
#else
		fputc (val, ctx->cia.prttmp);
		fflush (ctx->cia.prttmp);
#endif
	    }
	}
	ctx->cia.ciaaicr |= 0x10;
	break;
     case 2:
	ctx->cia.ciaadra = val; break;
     case 3:
	ctx->cia.ciaadrb = val; break;
     case 4:
	CIA_update(ctx);
	ctx->cia.ciaala = (ctx->cia.ciaala & 0xff00) | val;
	CIA_calctimers(ctx);
	break;
     case 5:
	CIA_update(ctx);
	ctx->cia.ciaala = (ctx->cia.ciaala & 0xff) | (val << 8);
	if ((ctx->cia.ciaacra & 1) == 0)
	    ctx->cia.ciaata = ctx->cia.ciaala;
	if (ctx->cia.ciaacra & 8) {
	    ctx->cia.ciaata = ctx->cia.ciaala;
	    ctx->cia.ciaacra |= 1;
	}
	CIA_calctimers(ctx);
	break;
     case 6:
	CIA_update(ctx);
	ctx->cia.ciaalb = (ctx->cia.ciaalb & 0xff00) | val;
	CIA_calctimers(ctx);
	break;
     case 7:
	CIA_update(ctx);
	ctx->cia.ciaalb = (ctx->cia.ciaalb & 0xff) | (val << 8);
	if ((ctx->cia.ciaacrb & 1) == 0)
	    ctx->cia.ciaatb = ctx->cia.ciaalb;
	if (ctx->cia.ciaacrb & 8) {
	    ctx->cia.ciaatb = ctx->cia.ciaalb;
	    ctx->cia.ciaacrb |= 1;
	}
	CIA_calctimers(ctx);
	break;
     case 8:
	if (ctx->cia.ciaacrb & 0x80) {
	    ctx->cia.ciaaalarm = (ctx->cia.ciaaalarm & ~0xff) | val;
	} else {
	    ctx->cia.ciaatod = (ctx->cia.ciaatod & ~0xff) | val;
	    ctx->cia.ciaatodon = 1;
	}
	break;
     case 9:
	if (ctx->cia.ciaacrb & 0x80) {
	    ctx->cia.ciaaalarm = (ctx->cia.ciaaalarm & ~0xff00) | (val << 8);
	} else {
	    ctx->cia.ciaatod = (ctx->cia.ciaatod & ~0xff00) | (val << 8);
	    ctx->cia.ciaatodon = 0;
	}
	break;
     case 10:
	if (ctx->cia.ciaacrb & 0x80) {
	    ctx->cia.ciaaalarm = (ctx->cia.ciaaalarm & ~0xff0000) | (val << 16);
	} else {
	    ctx->cia.ciaatod = (ctx->cia.ciaatod & ~0xff0000) | (val << 16);
	    ctx->cia.ciaatodon = 0;
	}
	break;
     case 12:
	ctx->cia.ciaasdr = val; break;
     case 13:
	setclr(&ctx->cia.ciaaimask,val); break; /* ??? call RethinkICR() ? */
     case 14:
	CIA_update(ctx);
	ctx->cia.ciaacra = val;
	if (ctx->cia.ciaacra & 0x10) {
	    ctx->cia.ciaacra &= ~0x10;
	    ctx->cia.ciaata = ctx->cia.ciaala;
	}
	if (ctx->cia.ciaacra & 0x40) {
	    ctx->cia.kback = 1;
	}
	CIA_calctimers(ctx);
	break;
     case 15:
	CIA_update(ctx);
	ctx->cia.ciaacrb = val;
	if (ctx->cia.ciaacrb & 0x10) {
	    ctx->cia.ciaacrb &= ~0x10;
	    ctx->cia.ciaatb = ctx->cia.ciaalb;
	}
	CIA_calctimers(ctx);
	break;
    }
}

static void WriteCIAB(uae_u16 addr,uae_u8 val, struct uae_ctx *ctx)
{
    switch(addr & 0xf) {
     case 0:
        ctx->cia.ciabpra  = val;
	break;
     case 1:
	ctx->cia.ciabprb = val; break;
     case 2:
	ctx->cia.ciabdra = val; break;
     case 3:
	ctx->cia.ciabdrb = val; break;
     case 4:
	CIA_update(ctx);
	ctx->cia.ciabla = (ctx->cia.ciabla & 0xff00) | val;
	CIA_calctimers(ctx);
	break;
     case 5:
	CIA_update(ctx);
	ctx->cia.ciabla = (ctx->cia.ciabla & 0xff) | (val << 8);
	if ((ctx->cia.ciabcra & 1) == 0)
	    ctx->cia.ciabta = ctx->cia.ciabla;
	if (ctx->cia.ciabcra & 8) {
	    ctx->cia.ciabta = ctx->cia.ciabla;
	    ctx->cia.ciabcra |= 1;
	}
	CIA_calctimers(ctx);
	break;
     case 6:
	CIA_update(ctx);
	ctx->cia.ciablb = (ctx->cia.ciablb & 0xff00) | val;
	CIA_calctimers(ctx);
	break;
     case 7:
	CIA_update(ctx);
	ctx->cia.ciablb = (ctx->cia.ciablb & 0xff) | (val << 8);
	if ((ctx->cia.ciabcrb & 1) == 0)
	    ctx->cia.ciabtb = ctx->cia.ciablb;
	if (ctx->cia.ciabcrb & 8) {
	    ctx->cia.ciabtb = ctx->cia.ciablb;
	    ctx->cia.ciabcrb |= 1;
	}
	CIA_calctimers(ctx);
	break;
     case 8:
	if (ctx->cia.ciabcrb & 0x80) {
	    ctx->cia.ciabalarm = (ctx->cia.ciabalarm & ~0xff) | val;
	} else {
	    ctx->cia.ciabtod = (ctx->cia.ciabtod & ~0xff) | val;
	    ctx->cia.ciabtodon = 1;
	}
	break;
     case 9:
	if (ctx->cia.ciabcrb & 0x80) {
	    ctx->cia.ciabalarm = (ctx->cia.ciabalarm & ~0xff00) | (val << 8);
	} else {
	    ctx->cia.ciabtod = (ctx->cia.ciabtod & ~0xff00) | (val << 8);
	    ctx->cia.ciabtodon = 0;
	}
	break;
     case 10:
	if (ctx->cia.ciabcrb & 0x80) {
	    ctx->cia.ciabalarm = (ctx->cia.ciabalarm & ~0xff0000) | (val << 16);
	} else {
	    ctx->cia.ciabtod = (ctx->cia.ciabtod & ~0xff0000) | (val << 16);
	    ctx->cia.ciabtodon = 0;
	}
	break;
     case 12:
	ctx->cia.ciabsdr = val;
	break;
     case 13:
	setclr(&ctx->cia.ciabimask,val);
	break;
     case 14:
	CIA_update(ctx);
	ctx->cia.ciabcra = val;
	if (ctx->cia.ciabcra & 0x10) {
	    ctx->cia.ciabcra &= ~0x10;
	    ctx->cia.ciabta = ctx->cia.ciabla;
	}
	CIA_calctimers(ctx);
	break;
     case 15:
	CIA_update(ctx);
	ctx->cia.ciabcrb = val;
	if (ctx->cia.ciabcrb & 0x10) {
	    ctx->cia.ciabcrb &= ~0x10;
	    ctx->cia.ciabtb = ctx->cia.ciablb;
	}
	CIA_calctimers(ctx);
	break;
    }
}

void CIA_reset(struct uae_ctx *ctx)
{
    ctx->cia.clock_control_d = RTC_D_ADJ + RTC_D_HOLD;
    ctx->cia.clock_control_e = 0;
    ctx->cia.clock_control_f = RTC_F_24_12;
    ctx->cia.gui_ledstate_forced = 0;
    ctx->cia.ciaasdr_unread = 0;

    ctx->cia.kback = 1;
    ctx->cia.kbstate = 0;

    ctx->cia.ciaatlatch = ctx->cia.ciabtlatch = 0;
    ctx->cia.ciaapra = 3;
    ctx->cia.ciaatod = ctx->cia.ciabtod = 0; ctx->cia.ciaatodon = ctx->cia.ciabtodon = 0;
    ctx->cia.ciaaicr = ctx->cia.ciabicr = ctx->cia.ciaaimask = ctx->cia.ciabimask = 0;
    ctx->cia.ciaacra = ctx->cia.ciaacrb = ctx->cia.ciabcra = ctx->cia.ciabcrb = 0x4; /* outmode = toggle; */
    ctx->cia.ciaala = ctx->cia.ciaalb = ctx->cia.ciabla = ctx->cia.ciablb = ctx->cia.ciaata = ctx->cia.ciaatb = ctx->cia.ciabta = ctx->cia.ciabtb = 0xFFFF;
    ctx->cia.div10 = 0;
    ctx->cia.lastdiv10 = 0;
    CIA_calctimers(ctx);
    ctx->cia.ciabpra = 0x8C;

    /* we don't want ersatzkick or kickstart roms in uade */
    /*
      if (! ersatzkickfile)
      map_banks(&kickmem_bank, 0, 32);
    */
}

void dumpcia(struct uae_ctx *ctx)
{
    fprintf(stderr,"A: CRA: %02x, CRB: %02x, IMASK: %02x, TOD: %08lx %7s TA: %04lx, TB: %04lx\n",
	   (int)ctx->cia.ciaacra, (int)ctx->cia.ciaacrb, (int)ctx->cia.ciaaimask, ctx->cia.ciaatod,
	   ctx->cia.ciaatlatch ? " latched" : "", ctx->cia.ciaata, ctx->cia.ciaatb);
    fprintf(stderr,"B: CRA: %02x, CRB: %02x, IMASK: %02x, TOD: %08lx %7s TA: %04lx, TB: %04lx\n",
	   (int)ctx->cia.ciabcra, (int)ctx->cia.ciabcrb, (int)ctx->cia.ciabimask, ctx->cia.ciabtod,
	   ctx->cia.ciabtlatch ? " latched" : "", ctx->cia.ciabta, ctx->cia.ciabtb);
}

/* CIA memory access */

static uae_u32 cia_lget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static uae_u32 cia_wget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static uae_u32 cia_bget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static void cia_lput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
static void cia_wput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
static void cia_bput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;

addrbank cia_bank = {
    cia_lget, cia_wget, cia_bget,
    cia_lput, cia_wput, cia_bput,
    default_xlate, default_check
};

static uae_u32 REGPARAM2 cia_lget (uaecptr addr, struct uae_ctx *ctx)
{
    return cia_bget(addr+3, ctx);
}

static uae_u32 REGPARAM2 cia_wget (uaecptr addr, struct uae_ctx *ctx)
{
    return cia_bget(addr+1, ctx);
}

static uae_u32 REGPARAM2 cia_bget (uaecptr addr, struct uae_ctx *ctx)
{
    if ((addr & 0x3001) == 0x2001)
	return ReadCIAA((addr & 0xF00) >> 8, ctx);
    if ((addr & 0x3001) == 0x1000)
	return ReadCIAB((addr & 0xF00) >> 8, ctx);
    return 0;
}

static void REGPARAM2 cia_lput (uaecptr addr, uae_u32 value, struct uae_ctx *ctx)
{
    cia_bput(addr+3,value, ctx); /* FIXME ? */
}

static void REGPARAM2 cia_wput (uaecptr addr, uae_u32 value, struct uae_ctx *ctx)
{
    cia_bput(addr+1,value, ctx);
}

static void REGPARAM2 cia_bput (uaecptr addr, uae_u32 value, struct uae_ctx *ctx)
{
    if ((addr & 0x3001) == 0x2001)
	WriteCIAA((addr & 0xF00) >> 8,value, ctx);
    if ((addr & 0x3001) == 0x1000)
	WriteCIAB((addr & 0xF00) >> 8,value, ctx);
}

/* battclock memory access */

static uae_u32 clock_lget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static uae_u32 clock_wget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static uae_u32 clock_bget (uaecptr, struct uae_ctx *ctx) REGPARAM;
static void clock_lput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
static void clock_wput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
static void clock_bput (uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;

addrbank clock_bank = {
    clock_lget, clock_wget, clock_bget,
    clock_lput, clock_wput, clock_bput,
    default_xlate, default_check
};

static uae_u32 REGPARAM2 clock_lget (uaecptr addr, struct uae_ctx *ctx)
{
    return clock_bget(addr+3, ctx);
}

static uae_u32 REGPARAM2 clock_wget (uaecptr addr, struct uae_ctx *ctx)
{
    return clock_bget(addr+1, ctx);
}

static uae_u32 REGPARAM2 clock_bget (uaecptr addr, struct uae_ctx *ctx)
{
    time_t t = time(NULL);
    struct tm *ct;
    ct=localtime(&t);
    switch (addr & 0x3f)
    {
     case 0x03: return ct->tm_sec % 10;
     case 0x07: return ct->tm_sec / 10;
     case 0x0b: return ct->tm_min % 10;
     case 0x0f: return ct->tm_min / 10;
     case 0x13: return ct->tm_hour % 10;
     case 0x17: return ct->tm_hour / 10;
     case 0x1b: return ct->tm_mday % 10;
     case 0x1f: return ct->tm_mday / 10;
     case 0x23: return (ct->tm_mon+1) % 10;
     case 0x27: return (ct->tm_mon+1) / 10;
     case 0x2b: return ct->tm_year % 10;
     case 0x2f: return ct->tm_year / 10;

     case 0x33: return ct->tm_wday;  /*Hack by -=SR=- */
     case 0x37: return ctx->cia.clock_control_d;
     case 0x3b: return ctx->cia.clock_control_e;
     case 0x3f: return ctx->cia.clock_control_f;
    }
    return 0;
}

static void REGPARAM2 clock_lput (uaecptr addr, uae_u32 value, struct uae_ctx *ctx)
{
    /* No way */
}

static void REGPARAM2 clock_wput (uaecptr addr, uae_u32 value, struct uae_ctx *ctx)
{
    /* No way */
}

static void REGPARAM2 clock_bput (uaecptr addr, uae_u32 value, struct uae_ctx *ctx)
{
    switch (addr & 0x3f)
    {
     case 0x37: ctx->cia.clock_control_d=value; break;
     case 0x3b: ctx->cia.clock_control_e=value; break;
     case 0x3f: ctx->cia.clock_control_f=value; break;
    }
}
