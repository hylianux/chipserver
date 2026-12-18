 /*
  * UAE - The Un*x Amiga Emulator
  *
  * MC68000 emulation
  *
  * (c) 1995 Bernd Schmidt
  */

#include <time.h>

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
#include "compiler.h"

#include "cia.h"

#include "uadectl.h"
#include <uade/uadeipc.h>

int areg_byteinc[] = { 1,1,1,1,1,1,1,2 };
int imm8_table[] = { 8,1,2,3,4,5,6,7 };

#define MAX(x,y) ((x) >= (y) ? (x) : (y))
#define COUNT_INSTRS 0

#if COUNT_INSTRS
static unsigned long int instrcount[65536];
static uae_u16 opcodenums[65536];

static int compfn (const void *el1, const void *el2)
{
    return instrcount[*(const uae_u16 *)el1] < instrcount[*(const uae_u16 *)el2];
}

static char *icountfilename (void)
{
    char *name = getenv ("INSNCOUNT");
    if (name)
	return name;
    return COUNT_INSTRS == 2 ? "frequent.68k" : "insncount";
}

void dump_counts (struct uae_ctx *ctx)
{
    FILE *f = fopen (icountfilename (), "w");
    unsigned long int total;
    int i;

    write_log ("Writing instruction count file...\n");
    for (i = 0; i < 65536; i++) {
	opcodenums[i] = i;
	total += instrcount[i];
    }
    qsort (opcodenums, 65536, sizeof(uae_u16), compfn);

    fprintf (f, "Total: %lu\n", total);
    for (i=0; i < 65536; i++) {
	unsigned long int cnt = instrcount[opcodenums[i]];
	struct instr *dp;
	struct mnemolookup *lookup;
	if (!cnt)
	    break;
	dp = ctx->readcpu.table68k + opcodenums[i];
	for (lookup = lookuptab;lookup->mnemo != dp->mnemo; lookup++)
	    ;
	fprintf (f, "%04x: %lu %s\n", opcodenums[i], cnt, lookup->name);
    }
    fclose (f);
}
#else
void dump_counts (struct uae_ctx *ctx)
{
}
#endif

static inline unsigned int cft_map (unsigned int f)
{
#ifndef HAVE_GET_WORD_UNSWAPPED
    return f;
#else
    return ((f >> 8) & 255) | ((f & 255) << 8);
#endif
}

static unsigned long op_illg_1 (uae_u32 opcode, struct uae_ctx *ctx) REGPARAM;

static unsigned long REGPARAM2 op_illg_1 (uae_u32 opcode, struct uae_ctx *ctx)
{
    op_illg (cft_map (opcode), ctx);
    return 4;
}

static void build_cpufunctbl (struct uae_ctx *ctx)
{
    int i;
    unsigned long opcode;
    struct cputbl *tbl = (ctx->uademain.currprefs->cpu_level == 3 ? op_smalltbl_0
			  : ctx->uademain.currprefs->cpu_level == 2 ? op_smalltbl_1
			  : ctx->uademain.currprefs->cpu_level == 1 ? op_smalltbl_2
			  : ctx->uademain.currprefs->cpu_compatible ? op_smalltbl_4
			  : op_smalltbl_3);

    /* write_log ("Building CPU function table (%d %d %d).\n", ctx->uademain.currprefs->cpu_level, ctx->uademain.currprefs->cpu_compatible, ctx->uademain.currprefs->address_space_24); */

    for (opcode = 0; opcode < 65536; opcode++)
	ctx->newcpu.cpufunctbl[cft_map (opcode)] = op_illg_1;
    for (i = 0; tbl[i].handler != NULL; i++) {
	if (! tbl[i].specific)
	    ctx->newcpu.cpufunctbl[cft_map (tbl[i].opcode)] = tbl[i].handler;
    }
    for (opcode = 0; opcode < 65536; opcode++) {
	cpuop_func *f;

	if (ctx->readcpu.table68k[opcode].mnemo == i_ILLG || ctx->readcpu.table68k[opcode].clev > ctx->uademain.currprefs->cpu_level)
	    continue;

	if (ctx->readcpu.table68k[opcode].handler != -1) {
	    f = ctx->newcpu.cpufunctbl[cft_map (ctx->readcpu.table68k[opcode].handler)];
	    if (f == op_illg_1)
		abort();
	    ctx->newcpu.cpufunctbl[cft_map (opcode)] = f;
	}
    }
    for (i = 0; tbl[i].handler != NULL; i++) {
	if (tbl[i].specific)
	    ctx->newcpu.cpufunctbl[cft_map (tbl[i].opcode)] = tbl[i].handler;
    }
}

static void update_68k_cycles (struct uae_ctx *ctx)
{
    ctx->newcpu.cycles_mask = 0;
    ctx->newcpu.cycles_val = ctx->uademain.currprefs->m68k_speed;
    if (ctx->uademain.currprefs->m68k_speed < 1) {
	ctx->newcpu.cycles_mask = 0xFFFFFFFF;
	ctx->newcpu.cycles_val = 0;
    }
}

void check_prefs_changed_cpu (struct uae_ctx *ctx)
{
    if (ctx->uademain.currprefs->cpu_level != ctx->uademain.changed_prefs->cpu_level
	|| ctx->uademain.currprefs->cpu_compatible != ctx->uademain.changed_prefs->cpu_compatible) {
	ctx->uademain.currprefs->cpu_level = ctx->uademain.changed_prefs->cpu_level;
	ctx->uademain.currprefs->cpu_compatible = ctx->uademain.changed_prefs->cpu_compatible;
	build_cpufunctbl (ctx);
    }
    if (ctx->uademain.currprefs->m68k_speed != ctx->uademain.changed_prefs->m68k_speed) {
	ctx->uademain.currprefs->m68k_speed = ctx->uademain.changed_prefs->m68k_speed;
	reset_frame_rate_hack (ctx);
	update_68k_cycles (ctx);
    }
}

void init_m68k (struct uae_ctx *ctx)
{
    int i;

    update_68k_cycles (ctx);

    for (i = 0 ; i < 256 ; i++) {
	int j;
	for (j = 0 ; j < 8 ; j++) {
		if (i & (1 << j)) break;
	}
	ctx->newcpu.movem_index1[i] = j;
	ctx->newcpu.movem_index2[i] = 7-j;
	ctx->newcpu.movem_next[i] = i & (~(1 << j));
    }
    for (i = 0 ; i < 256 ; i++) {
	int j;
	for (j = 7 ; j >= 0 ; j--) {
		if (i & (1 << j)) break;
	}
	ctx->newcpu.fpp_movem_index1[i] = j;
	ctx->newcpu.fpp_movem_index2[i] = 7-j;
	ctx->newcpu.fpp_movem_next[i] = i & (~(1 << j));
    }
#if COUNT_INSTRS
    {
	FILE *f = fopen (icountfilename (), "r");
	memset (instrcount, 0, sizeof instrcount);
	if (f) {
	    uae_u32 opcode, count, total;
	    char name[20];
	    write_log ("Reading instruction count file...\n");
	    fscanf (f, "Total: %lu\n", &total);
	    while (fscanf (f, "%lx: %lu %s\n", &opcode, &count, name) == 3) {
		instrcount[opcode] = count;
	    }
	    fclose(f);
	}
    }
#endif

    read_table68k (ctx);
    do_merges (ctx);

    build_cpufunctbl (ctx);
}

#define get_ibyte_1(o, ctx) get_byte(ctx->newcpu.regs.pc + (ctx->newcpu.regs.pc_p - ctx->newcpu.regs.pc_oldp) + (o) + 1, (ctx))
#define get_iword_1(o, ctx) get_word(ctx->newcpu.regs.pc + (ctx->newcpu.regs.pc_p - ctx->newcpu.regs.pc_oldp) + (o), (ctx))
#define get_ilong_1(o, ctx) get_long(ctx->newcpu.regs.pc + (ctx->newcpu.regs.pc_p - ctx->newcpu.regs.pc_oldp) + (o), (ctx))

uae_s32 ShowEA (int reg, amodes mode, wordsizes size, char *buf, struct uae_ctx *ctx)
{
    uae_u16 dp;
    uae_s8 disp8;
    uae_s16 disp16;
    int r;
    uae_u32 dispreg;
    uaecptr addr;
    uae_s32 offset = 0;
    char buffer[80];

    switch (mode){
     case Dreg:
	sprintf (buffer,"D%d", reg);
	break;
     case Areg:
	sprintf (buffer,"A%d", reg);
	break;
     case Aind:
	sprintf (buffer,"(A%d)", reg);
	break;
     case Aipi:
	sprintf (buffer,"(A%d)+", reg);
	break;
     case Apdi:
	sprintf (buffer,"-(A%d)", reg);
	break;
     case Ad16:
	disp16 = get_iword_1 (ctx->newcpu.m68kpc_offset, ctx); ctx->newcpu.m68kpc_offset += 2;
	addr = m68k_areg(ctx->newcpu.regs,reg) + (uae_s16)disp16;
	sprintf (buffer,"(A%d,$%04x) == $%08lx", reg, disp16 & 0xffff,
					(long unsigned int)addr);
	break;
     case Ad8r:
	dp = get_iword_1 (ctx->newcpu.m68kpc_offset, ctx); ctx->newcpu.m68kpc_offset += 2;
	disp8 = dp & 0xFF;
	r = (dp & 0x7000) >> 12;
	dispreg = dp & 0x8000 ? m68k_areg(ctx->newcpu.regs,r) : m68k_dreg(ctx->newcpu.regs,r);
	if (!(dp & 0x800)) dispreg = (uae_s32)(uae_s16)(dispreg);
	dispreg <<= (dp >> 9) & 3;

	if (dp & 0x100) {
	    uae_s32 outer = 0, disp = 0;
	    uae_s32 base = m68k_areg(ctx->newcpu.regs,reg);
	    char name[10];
	    sprintf (name,"A%d, ",reg);
	    if (dp & 0x80) { base = 0; name[0] = 0; }
	    if (dp & 0x40) dispreg = 0;
	    if ((dp & 0x30) == 0x20) { disp = (uae_s32)(uae_s16)get_iword_1 (ctx->newcpu.m68kpc_offset, ctx); ctx->newcpu.m68kpc_offset += 2; }
	    if ((dp & 0x30) == 0x30) { disp = get_ilong_1 (ctx->newcpu.m68kpc_offset, ctx); ctx->newcpu.m68kpc_offset += 4; }
	    base += disp;

	    if ((dp & 0x3) == 0x2) { outer = (uae_s32)(uae_s16)get_iword_1 (ctx->newcpu.m68kpc_offset, ctx); ctx->newcpu.m68kpc_offset += 2; }
	    if ((dp & 0x3) == 0x3) { outer = get_ilong_1 (ctx->newcpu.m68kpc_offset, ctx); ctx->newcpu.m68kpc_offset += 4; }

	    if (!(dp & 4)) base += dispreg;
	    if (dp & 3) base = get_long (base, ctx);
	    if (dp & 4) base += dispreg;

	    addr = base + outer;
	    sprintf (buffer,"(%s%c%d.%c*%d+%ld)+%ld == $%08lx", name,
		    dp & 0x8000 ? 'A' : 'D', (int)r, dp & 0x800 ? 'L' : 'W',
		    1 << ((dp >> 9) & 3),
		    disp,outer,
		    (long unsigned int)addr);
	} else {
	  addr = m68k_areg(ctx->newcpu.regs,reg) + (uae_s32)((uae_s8)disp8) + dispreg;
	  sprintf (buffer,"(A%d, %c%d.%c*%d, $%02x) == $%08lx", reg,
	       dp & 0x8000 ? 'A' : 'D', (int)r, dp & 0x800 ? 'L' : 'W',
	       1 << ((dp >> 9) & 3), disp8,
	       (long unsigned int)addr);
	}
	break;
     case PC16:
	addr = m68k_getpc (ctx) + ctx->newcpu.m68kpc_offset;
	disp16 = get_iword_1 (ctx->newcpu.m68kpc_offset, ctx); ctx->newcpu.m68kpc_offset += 2;
	addr += (uae_s16)disp16;
	sprintf (buffer,"(PC,$%04x) == $%08lx", disp16 & 0xffff,(long unsigned int)addr);
	break;
     case PC8r:
	addr = m68k_getpc (ctx) + ctx->newcpu.m68kpc_offset;
	dp = get_iword_1 (ctx->newcpu.m68kpc_offset, ctx); ctx->newcpu.m68kpc_offset += 2;
	disp8 = dp & 0xFF;
	r = (dp & 0x7000) >> 12;
	dispreg = dp & 0x8000 ? m68k_areg(ctx->newcpu.regs,r) : m68k_dreg(ctx->newcpu.regs,r);
	if (!(dp & 0x800)) dispreg = (uae_s32)(uae_s16)(dispreg);
	dispreg <<= (dp >> 9) & 3;

	if (dp & 0x100) {
	    uae_s32 outer = 0,disp = 0;
	    uae_s32 base = addr;
	    char name[10];
	    sprintf (name,"PC, ");
	    if (dp & 0x80) { base = 0; name[0] = 0; }
	    if (dp & 0x40) dispreg = 0;
	    if ((dp & 0x30) == 0x20) { disp = (uae_s32)(uae_s16)get_iword_1 (ctx->newcpu.m68kpc_offset, ctx); ctx->newcpu.m68kpc_offset += 2; }
	    if ((dp & 0x30) == 0x30) { disp = get_ilong_1 (ctx->newcpu.m68kpc_offset, ctx); ctx->newcpu.m68kpc_offset += 4; }
	    base += disp;

	    if ((dp & 0x3) == 0x2) { outer = (uae_s32)(uae_s16)get_iword_1 (ctx->newcpu.m68kpc_offset, ctx); ctx->newcpu.m68kpc_offset += 2; }
	    if ((dp & 0x3) == 0x3) { outer = get_ilong_1 (ctx->newcpu.m68kpc_offset, ctx); ctx->newcpu.m68kpc_offset += 4; }

	    if (!(dp & 4)) base += dispreg;
	    if (dp & 3) base = get_long (base, ctx);
	    if (dp & 4) base += dispreg;

	    addr = base + outer;
	    sprintf (buffer,"(%s%c%d.%c*%d+%ld)+%ld == $%08lx", name,
		    dp & 0x8000 ? 'A' : 'D', (int)r, dp & 0x800 ? 'L' : 'W',
		    1 << ((dp >> 9) & 3),
		    disp,outer,
		    (long unsigned int)addr);
	} else {
	  addr += (uae_s32)((uae_s8)disp8) + dispreg;
	  sprintf (buffer,"(PC, %c%d.%c*%d, $%02x) == $%08lx", dp & 0x8000 ? 'A' : 'D',
		(int)r, dp & 0x800 ? 'L' : 'W',  1 << ((dp >> 9) & 3),
		disp8, (long unsigned int)addr);
	}
	break;
     case absw:
	sprintf (buffer,"$%08lx", (long unsigned int)(uae_s32)(uae_s16)get_iword_1 (ctx->newcpu.m68kpc_offset, ctx));
	ctx->newcpu.m68kpc_offset += 2;
	break;
     case absl:
	sprintf (buffer,"$%08lx", (long unsigned int)get_ilong_1 (ctx->newcpu.m68kpc_offset, ctx));
	ctx->newcpu.m68kpc_offset += 4;
	break;
     case imm:
	switch (size){
	 case sz_byte:
	    sprintf (buffer,"#$%02x", (unsigned int)(get_iword_1 (ctx->newcpu.m68kpc_offset, ctx) & 0xff));
	    ctx->newcpu.m68kpc_offset += 2;
	    break;
	 case sz_word:
	    sprintf (buffer,"#$%04x", (unsigned int)(get_iword_1 (ctx->newcpu.m68kpc_offset, ctx) & 0xffff));
	    ctx->newcpu.m68kpc_offset += 2;
	    break;
	 case sz_long:
	    sprintf (buffer,"#$%08lx", (long unsigned int)(get_ilong_1 (ctx->newcpu.m68kpc_offset, ctx)));
	    ctx->newcpu.m68kpc_offset += 4;
	    break;
	 default:
	    break;
	}
	break;
     case imm0:
	offset = (uae_s32)(uae_s8)get_iword_1 (ctx->newcpu.m68kpc_offset, ctx);
	ctx->newcpu.m68kpc_offset += 2;
	sprintf (buffer,"#$%02x", (unsigned int)(offset & 0xff));
	break;
     case imm1:
	offset = (uae_s32)(uae_s16)get_iword_1 (ctx->newcpu.m68kpc_offset, ctx);
	ctx->newcpu.m68kpc_offset += 2;
	sprintf (buffer,"#$%04x", (unsigned int)(offset & 0xffff));
	break;
     case imm2:
	offset = (uae_s32)get_ilong_1 (ctx->newcpu.m68kpc_offset, ctx);
	ctx->newcpu.m68kpc_offset += 4;
	sprintf (buffer,"#$%08lx", (long unsigned int)offset);
	break;
     case immi:
	offset = (uae_s32)(uae_s8)(reg & 0xff);
	sprintf (buffer,"#$%08lx", (long unsigned int)offset);
	break;
     default:
	break;
    }
    if (buf == 0)
	printf ("%s", buffer);
    else
	strcat (buf, buffer);
    return offset;
}

/* The plan is that this will take over the job of exception 3 handling -
 * the CPU emulation functions will just do a longjmp to m68k_go whenever
 * they hit an odd address. */
static int verify_ea (int reg, amodes mode, wordsizes size, uae_u32 *val, struct uae_ctx *ctx)
{
    uae_u16 dp;
    uae_s8 disp8;
    uae_s16 disp16;
    int r;
    uae_u32 dispreg;
    uaecptr addr;

    switch (mode){
     case Dreg:
	*val = m68k_dreg (ctx->newcpu.regs, reg);
	return 1;
     case Areg:
	*val = m68k_areg (ctx->newcpu.regs, reg);
	return 1;

     case Aind:
     case Aipi:
	addr = m68k_areg (ctx->newcpu.regs, reg);
	break;
     case Apdi:
	addr = m68k_areg (ctx->newcpu.regs, reg);
	break;
     case Ad16:
	disp16 = get_iword_1 (ctx->newcpu.m68kpc_offset, ctx); ctx->newcpu.m68kpc_offset += 2;
	addr = m68k_areg(ctx->newcpu.regs,reg) + (uae_s16)disp16;
	break;
     case Ad8r:
	addr = m68k_areg (ctx->newcpu.regs, reg);
     d8r_common:
	dp = get_iword_1 (ctx->newcpu.m68kpc_offset, ctx); ctx->newcpu.m68kpc_offset += 2;
	disp8 = dp & 0xFF;
	r = (dp & 0x7000) >> 12;
	dispreg = dp & 0x8000 ? m68k_areg(ctx->newcpu.regs,r) : m68k_dreg(ctx->newcpu.regs,r);
	if (!(dp & 0x800)) dispreg = (uae_s32)(uae_s16)(dispreg);
	dispreg <<= (dp >> 9) & 3;

	if (dp & 0x100) {
	    uae_s32 outer = 0, disp = 0;
	    uae_s32 base = addr;
	    if (dp & 0x80) base = 0;
	    if (dp & 0x40) dispreg = 0;
	    if ((dp & 0x30) == 0x20) { disp = (uae_s32)(uae_s16)get_iword_1 (ctx->newcpu.m68kpc_offset, ctx); ctx->newcpu.m68kpc_offset += 2; }
	    if ((dp & 0x30) == 0x30) { disp = get_ilong_1 (ctx->newcpu.m68kpc_offset, ctx); ctx->newcpu.m68kpc_offset += 4; }
	    base += disp;

	    if ((dp & 0x3) == 0x2) { outer = (uae_s32)(uae_s16)get_iword_1 (ctx->newcpu.m68kpc_offset, ctx); ctx->newcpu.m68kpc_offset += 2; }
	    if ((dp & 0x3) == 0x3) { outer = get_ilong_1 (ctx->newcpu.m68kpc_offset, ctx); ctx->newcpu.m68kpc_offset += 4; }

	    if (!(dp & 4)) base += dispreg;
	    if (dp & 3) base = get_long (base, ctx);
	    if (dp & 4) base += dispreg;

	    addr = base + outer;
	} else {
	  addr += (uae_s32)((uae_s8)disp8) + dispreg;
	}
	break;
     case PC16:
	addr = m68k_getpc (ctx) + ctx->newcpu.m68kpc_offset;
	disp16 = get_iword_1 (ctx->newcpu.m68kpc_offset, ctx); ctx->newcpu.m68kpc_offset += 2;
	addr += (uae_s16)disp16;
	break;
     case PC8r:
	addr = m68k_getpc (ctx) + ctx->newcpu.m68kpc_offset;
	goto d8r_common;
     case absw:
	addr = (uae_s32)(uae_s16)get_iword_1 (ctx->newcpu.m68kpc_offset, ctx);
	ctx->newcpu.m68kpc_offset += 2;
	break;
     case absl:
	addr = get_ilong_1 (ctx->newcpu.m68kpc_offset, ctx);
	ctx->newcpu.m68kpc_offset += 4;
	break;
     case imm:
	switch (size){
	 case sz_byte:
	    *val = get_iword_1 (ctx->newcpu.m68kpc_offset, ctx) & 0xff;
	    ctx->newcpu.m68kpc_offset += 2;
	    break;
	 case sz_word:
	    *val = get_iword_1 (ctx->newcpu.m68kpc_offset, ctx) & 0xffff;
	    ctx->newcpu.m68kpc_offset += 2;
	    break;
	 case sz_long:
	    *val = get_ilong_1 (ctx->newcpu.m68kpc_offset, ctx);
	    ctx->newcpu.m68kpc_offset += 4;
	    break;
	 default:
	    break;
	}
	return 1;
     case imm0:
	*val = (uae_s32)(uae_s8)get_iword_1 (ctx->newcpu.m68kpc_offset, ctx);
	ctx->newcpu.m68kpc_offset += 2;
	return 1;
     case imm1:
	*val = (uae_s32)(uae_s16)get_iword_1 (ctx->newcpu.m68kpc_offset, ctx);
	ctx->newcpu.m68kpc_offset += 2;
	return 1;
     case imm2:
	*val = get_ilong_1 (ctx->newcpu.m68kpc_offset, ctx);
	ctx->newcpu.m68kpc_offset += 4;
	return 1;
     case immi:
	*val = (uae_s32)(uae_s8)(reg & 0xff);
	return 1;
     default:
	addr = 0;
	break;
    }
    if ((addr & 1) == 0)
	return 1;

    ctx->newcpu.last_addr_for_exception_3 = m68k_getpc (ctx) + ctx->newcpu.m68kpc_offset;
    ctx->newcpu.last_fault_for_exception_3 = addr;
    return 0;
}

uae_u32 get_disp_ea_020 (uae_u32 base, uae_u32 dp, struct uae_ctx *ctx)
{
    int reg = (dp >> 12) & 15;
    uae_s32 regd = ctx->newcpu.regs.regs[reg];
    if ((dp & 0x800) == 0)
	regd = (uae_s32)(uae_s16)regd;
    regd <<= (dp >> 9) & 3;
    if (dp & 0x100) {
	uae_s32 outer = 0;
	if (dp & 0x80) base = 0;
	if (dp & 0x40) regd = 0;

	if ((dp & 0x30) == 0x20) base += (uae_s32)(uae_s16)next_iword(ctx);
	if ((dp & 0x30) == 0x30) base += next_ilong(ctx);

	if ((dp & 0x3) == 0x2) outer = (uae_s32)(uae_s16)next_iword(ctx);
	if ((dp & 0x3) == 0x3) outer = next_ilong(ctx);

	if ((dp & 0x4) == 0) base += regd;
	if (dp & 0x3) base = get_long (base, ctx);
	if (dp & 0x4) base += regd;

	return base + outer;
    } else {
	return base + (uae_s32)((uae_s8)dp) + regd;
    }
}

uae_u32 get_disp_ea_000 (uae_u32 base, uae_u32 dp, struct uae_ctx *ctx)
{
    int reg = (dp >> 12) & 15;
    uae_s32 regd = ctx->newcpu.regs.regs[reg];
#if 1
    if ((dp & 0x800) == 0)
	regd = (uae_s32)(uae_s16)regd;
    return base + (uae_s8)dp + regd;
#else
    /* Branch-free code... benchmark this again now that
     * things are no longer inline.  */
    uae_s32 regd16;
    uae_u32 mask;
    mask = ((dp & 0x800) >> 11) - 1;
    regd16 = (uae_s32)(uae_s16)regd;
    regd16 &= mask;
    mask = ~mask;
    base += (uae_s8)dp;
    regd &= mask;
    regd |= regd16;
    return base + regd;
#endif
}

void MakeSR (struct uae_ctx *ctx)
{
#if 0
    assert((ctx->newcpu.regs.t1 & 1) == ctx->newcpu.regs.t1);
    assert((ctx->newcpu.regs.t0 & 1) == ctx->newcpu.regs.t0);
    assert((ctx->newcpu.regs.s & 1) == ctx->newcpu.regs.s);
    assert((ctx->newcpu.regs.m & 1) == ctx->newcpu.regs.m);
    assert((XFLG & 1) == XFLG);
    assert((NFLG & 1) == NFLG);
    assert((ZFLG & 1) == ZFLG);
    assert((VFLG & 1) == VFLG);
    assert((CFLG & 1) == CFLG);
#endif
    ctx->newcpu.regs.sr = ((ctx->newcpu.regs.t1 << 15) | (ctx->newcpu.regs.t0 << 14)
	       | (ctx->newcpu.regs.s << 13) | (ctx->newcpu.regs.m << 12) | (ctx->newcpu.regs.intmask << 8)
	       | (GET_XFLG (ctx) << 4) | (GET_NFLG (ctx) << 3) | (GET_ZFLG (ctx) << 2) | (GET_VFLG (ctx) << 1)
	       | GET_CFLG (ctx));
}

void MakeFromSR (struct uae_ctx *ctx)
{
    int oldm = ctx->newcpu.regs.m;
    int olds = ctx->newcpu.regs.s;

    ctx->newcpu.regs.t1 = (ctx->newcpu.regs.sr >> 15) & 1;
    ctx->newcpu.regs.t0 = (ctx->newcpu.regs.sr >> 14) & 1;
    ctx->newcpu.regs.s = (ctx->newcpu.regs.sr >> 13) & 1;
    ctx->newcpu.regs.m = (ctx->newcpu.regs.sr >> 12) & 1;
    ctx->newcpu.regs.intmask = (ctx->newcpu.regs.sr >> 8) & 7;
    SET_XFLG ((ctx->newcpu.regs.sr >> 4) & 1, ctx);
    SET_NFLG ((ctx->newcpu.regs.sr >> 3) & 1, ctx);
    SET_ZFLG ((ctx->newcpu.regs.sr >> 2) & 1, ctx);
    SET_VFLG ((ctx->newcpu.regs.sr >> 1) & 1, ctx);
    SET_CFLG (ctx->newcpu.regs.sr & 1, ctx);
    if (ctx->uademain.currprefs->cpu_level >= 2) {
	if (olds != ctx->newcpu.regs.s) {
	    if (olds) {
		if (oldm)
		    ctx->newcpu.regs.msp = m68k_areg(ctx->newcpu.regs, 7);
		else
		    ctx->newcpu.regs.isp = m68k_areg(ctx->newcpu.regs, 7);
		m68k_areg(ctx->newcpu.regs, 7) = ctx->newcpu.regs.usp;
	    } else {
		ctx->newcpu.regs.usp = m68k_areg(ctx->newcpu.regs, 7);
		m68k_areg(ctx->newcpu.regs, 7) = ctx->newcpu.regs.m ? ctx->newcpu.regs.msp : ctx->newcpu.regs.isp;
	    }
	} else if (olds && oldm != ctx->newcpu.regs.m) {
	    if (oldm) {
		ctx->newcpu.regs.msp = m68k_areg(ctx->newcpu.regs, 7);
		m68k_areg(ctx->newcpu.regs, 7) = ctx->newcpu.regs.isp;
	    } else {
		ctx->newcpu.regs.isp = m68k_areg(ctx->newcpu.regs, 7);
		m68k_areg(ctx->newcpu.regs, 7) = ctx->newcpu.regs.msp;
	    }
	}
    } else {
	if (olds != ctx->newcpu.regs.s) {
	    if (olds) {
		ctx->newcpu.regs.isp = m68k_areg(ctx->newcpu.regs, 7);
		m68k_areg(ctx->newcpu.regs, 7) = ctx->newcpu.regs.usp;
	    } else {
		ctx->newcpu.regs.usp = m68k_areg(ctx->newcpu.regs, 7);
		m68k_areg(ctx->newcpu.regs, 7) = ctx->newcpu.regs.isp;
	    }
	}
    }

    ctx->newcpu.regs.spcflags |= SPCFLAG_INT;
    if (ctx->newcpu.regs.t1 || ctx->newcpu.regs.t0)
	ctx->newcpu.regs.spcflags |= SPCFLAG_TRACE;
    else
	ctx->newcpu.regs.spcflags &= ~(SPCFLAG_TRACE | SPCFLAG_DOTRACE);
}

void Exception(int nr, uaecptr oldpc, struct uae_ctx *ctx)
{
    /* trap #5 indicates sound core is sending message for uade */
    if (nr == (32 + 5))
	uadecore_get_amiga_message(ctx);

#if EXCEPTION_COUNT
    ctx->newcpu.exception_freq[nr]++;
#endif

    MakeSR(ctx);
    if (!ctx->newcpu.regs.s) {
	ctx->newcpu.regs.usp = m68k_areg(ctx->newcpu.regs, 7);
	if (ctx->uademain.currprefs->cpu_level >= 2)
	    m68k_areg(ctx->newcpu.regs, 7) = ctx->newcpu.regs.m ? ctx->newcpu.regs.msp : ctx->newcpu.regs.isp;
	else
	    m68k_areg(ctx->newcpu.regs, 7) = ctx->newcpu.regs.isp;
	ctx->newcpu.regs.s = 1;
    }
    if (ctx->uademain.currprefs->cpu_level > 0) {
	if (nr == 2 || nr == 3) {
	    int i;
	    /* @@@ this is probably wrong (?) */
	    for (i = 0 ; i < 12 ; i++) {
		m68k_areg(ctx->newcpu.regs, 7) -= 2;
		put_word (m68k_areg(ctx->newcpu.regs, 7), 0, ctx);
	    }
	    m68k_areg(ctx->newcpu.regs, 7) -= 2;
	    put_word (m68k_areg(ctx->newcpu.regs, 7), 0xa000 + nr * 4, ctx);
	} else if (nr ==5 || nr == 6 || nr == 7 || nr == 9) {
	    m68k_areg(ctx->newcpu.regs, 7) -= 4;
	    put_long (m68k_areg(ctx->newcpu.regs, 7), oldpc, ctx);
	    m68k_areg(ctx->newcpu.regs, 7) -= 2;
	    put_word (m68k_areg(ctx->newcpu.regs, 7), 0x2000 + nr * 4, ctx);
	} else if (ctx->newcpu.regs.m && nr >= 24 && nr < 32) {
	    m68k_areg(ctx->newcpu.regs, 7) -= 2;
	    put_word (m68k_areg(ctx->newcpu.regs, 7), nr * 4, ctx);
	    m68k_areg(ctx->newcpu.regs, 7) -= 4;
	    put_long (m68k_areg(ctx->newcpu.regs, 7), m68k_getpc (ctx), ctx);
	    m68k_areg(ctx->newcpu.regs, 7) -= 2;
	    put_word (m68k_areg(ctx->newcpu.regs, 7), ctx->newcpu.regs.sr, ctx);
	    ctx->newcpu.regs.sr |= (1 << 13);
	    ctx->newcpu.regs.msp = m68k_areg(ctx->newcpu.regs, 7);
	    m68k_areg(ctx->newcpu.regs, 7) = ctx->newcpu.regs.isp;
	    m68k_areg(ctx->newcpu.regs, 7) -= 2;
	    put_word (m68k_areg(ctx->newcpu.regs, 7), 0x1000 + nr * 4, ctx);
	} else {
	    m68k_areg(ctx->newcpu.regs, 7) -= 2;
	    put_word (m68k_areg(ctx->newcpu.regs, 7), nr * 4, ctx);

	}
    } else {
	if (nr == 2 || nr == 3) {
	    m68k_areg(ctx->newcpu.regs, 7) -= 12;
	    /* ??????? */
	    if (nr == 3) {
		put_long (m68k_areg(ctx->newcpu.regs, 7), ctx->newcpu.last_fault_for_exception_3, ctx);
		put_word (m68k_areg(ctx->newcpu.regs, 7)+4, ctx->newcpu.last_op_for_exception_3, ctx);
		put_long (m68k_areg(ctx->newcpu.regs, 7)+8, ctx->newcpu.last_addr_for_exception_3, ctx);
	    }
	    write_log ("Exception!\n");
	    goto kludge_me_do;
	}
    }
    m68k_areg(ctx->newcpu.regs, 7) -= 4;
    put_long (m68k_areg(ctx->newcpu.regs, 7), m68k_getpc (ctx), ctx);
kludge_me_do:
    m68k_areg(ctx->newcpu.regs, 7) -= 2;
    put_word (m68k_areg(ctx->newcpu.regs, 7), ctx->newcpu.regs.sr, ctx);
    m68k_setpc (get_long (ctx->newcpu.regs.vbr + 4*nr, ctx), ctx);
    fill_prefetch_0 (ctx);
    ctx->newcpu.regs.t1 = ctx->newcpu.regs.t0 = ctx->newcpu.regs.m = 0;
    ctx->newcpu.regs.spcflags &= ~(SPCFLAG_TRACE | SPCFLAG_DOTRACE);
}

static void Interrupt(int nr, struct uae_ctx *ctx)
{
    assert(nr < 8 && nr >= 0);
#if EXCEPTION_COUNT
    ctx->newcpu.exception_freq[24+nr]++;
#endif
    ctx->newcpu.lastint_regs = ctx->newcpu.regs;
    ctx->newcpu.lastint_no = nr;
    Exception(nr+24, 0, ctx);

    if (ctx->debug.debugging)
	ctx->debug.debug_interrupt_happened = 1;

    ctx->newcpu.regs.intmask = nr;
    ctx->newcpu.regs.spcflags |= SPCFLAG_INT;
}

void m68k_move2c (int regno, uae_u32 *regp, struct uae_ctx *ctx)
{
    if (ctx->uademain.currprefs->cpu_level == 1 && (regno & 0x7FF) > 1)
	op_illg (0x4E7B, ctx);
    else
	switch (regno) {
	 case 0: ctx->newcpu.regs.sfc = *regp & 7; break;
	 case 1: ctx->newcpu.regs.dfc = *regp & 7; break;
	 case 2: ctx->newcpu.cacr = *regp & 0x3; break;	/* ignore C and CE */
	 case 0x800: ctx->newcpu.regs.usp = *regp; break;
	 case 0x801: ctx->newcpu.regs.vbr = *regp; break;
	 case 0x802: ctx->newcpu.caar = *regp &0xfc; break;
	 case 0x803: ctx->newcpu.regs.msp = *regp; if (ctx->newcpu.regs.m == 1) m68k_areg(ctx->newcpu.regs, 7) = ctx->newcpu.regs.msp; break;
	 case 0x804: ctx->newcpu.regs.isp = *regp; if (ctx->newcpu.regs.m == 0) m68k_areg(ctx->newcpu.regs, 7) = ctx->newcpu.regs.isp; break;
	 default:
            op_illg (0x4E7B, ctx);
	    break;
	}
}

void m68k_movec2 (int regno, uae_u32 *regp, struct uae_ctx *ctx)
{
    if (ctx->uademain.currprefs->cpu_level == 1 && (regno & 0x7FF) > 1)
	op_illg (0x4E7A, ctx);
    else
	switch (regno) {
	 case 0: *regp = ctx->newcpu.regs.sfc; break;
	 case 1: *regp = ctx->newcpu.regs.dfc; break;
	 case 2: *regp = ctx->newcpu.cacr; break;
	 case 0x800: *regp = ctx->newcpu.regs.usp; break;
	 case 0x801: *regp = ctx->newcpu.regs.vbr; break;
	 case 0x802: *regp = ctx->newcpu.caar; break;
	 case 0x803: *regp = ctx->newcpu.regs.m == 1 ? m68k_areg(ctx->newcpu.regs, 7) : ctx->newcpu.regs.msp; break;
	 case 0x804: *regp = ctx->newcpu.regs.m == 0 ? m68k_areg(ctx->newcpu.regs, 7) : ctx->newcpu.regs.isp; break;
	 default:
            op_illg (0x4E7A, ctx);
	    break;
	}
}

static inline int
div_unsigned(uae_u32 src_hi, uae_u32 src_lo, uae_u32 div, uae_u32 *quot, uae_u32 *rem)
{
	uae_u32 q = 0, cbit = 0;
	int i;

	if (div <= src_hi) {
	    return 1;
	}
	for (i = 0 ; i < 32 ; i++) {
		cbit = src_hi & 0x80000000ul;
		src_hi <<= 1;
		if (src_lo & 0x80000000ul) src_hi++;
		src_lo <<= 1;
		q = q << 1;
		if (cbit || div <= src_hi) {
			q |= 1;
			src_hi -= div;
		}
	}
	*quot = q;
	*rem = src_hi;
	return 0;
}

void m68k_divl (uae_u32 opcode, uae_u32 src, uae_u16 extra, uaecptr oldpc, struct uae_ctx *ctx)
{
#if defined(uae_s64)
    if (src == 0) {
	Exception (5, oldpc, ctx);
	return;
    }
    if (extra & 0x800) {
	/* signed variant */
	uae_s64 a = (uae_s64)(uae_s32)m68k_dreg(ctx->newcpu.regs, (extra >> 12) & 7);
	uae_s64 quot, rem;

	if (extra & 0x400) {
	    a &= 0xffffffffu;
	    a |= (uae_s64)m68k_dreg(ctx->newcpu.regs, extra & 7) << 32;
	}
	rem = a % (uae_s64)(uae_s32)src;
	quot = a / (uae_s64)(uae_s32)src;
	if ((quot & UVAL64(0xffffffff80000000)) != 0
	    && (quot & UVAL64(0xffffffff80000000)) != UVAL64(0xffffffff80000000))
	{
	    SET_VFLG (1, ctx);
	    SET_NFLG (1, ctx);
	    SET_CFLG (0, ctx);
	} else {
	    if (((uae_s32)rem < 0) != ((uae_s64)a < 0)) rem = -rem;
	    SET_VFLG (0, ctx);
	    SET_CFLG (0, ctx);
	    SET_ZFLG (((uae_s32)quot) == 0, ctx);
	    SET_NFLG (((uae_s32)quot) < 0, ctx);
	    m68k_dreg(ctx->newcpu.regs, extra & 7) = rem;
	    m68k_dreg(ctx->newcpu.regs, (extra >> 12) & 7) = quot;
	}
    } else {
	/* unsigned */
	uae_u64 a = (uae_u64)(uae_u32)m68k_dreg(ctx->newcpu.regs, (extra >> 12) & 7);
	uae_u64 quot, rem;

	if (extra & 0x400) {
	    a &= 0xffffffffu;
	    a |= (uae_u64)m68k_dreg(ctx->newcpu.regs, extra & 7) << 32;
	}
	rem = a % (uae_u64)src;
	quot = a / (uae_u64)src;
	if (quot > 0xffffffffu) {
	    SET_VFLG (1, ctx);
	    SET_NFLG (1, ctx);
	    SET_CFLG (0, ctx);
	} else {
	    SET_VFLG (0, ctx);
	    SET_CFLG (0, ctx);
	    SET_ZFLG (((uae_s32)quot) == 0, ctx);
	    SET_NFLG (((uae_s32)quot) < 0, ctx);
	    m68k_dreg(ctx->newcpu.regs, extra & 7) = rem;
	    m68k_dreg(ctx->newcpu.regs, (extra >> 12) & 7) = quot;
	}
    }
#else
    if (src == 0) {
	Exception (5, oldpc, ctx);
	return;
    }
    if (extra & 0x800) {
	/* signed variant */
	uae_s32 lo = (uae_s32)m68k_dreg(ctx->newcpu.regs, (extra >> 12) & 7);
	uae_s32 hi = lo < 0 ? -1 : 0;
	uae_s32 save_high;
	uae_u32 quot, rem;
	uae_u32 sign;

	if (extra & 0x400) {
	    hi = (uae_s32)m68k_dreg(ctx->newcpu.regs, extra & 7);
	}
	save_high = hi;
	sign = (hi ^ src);
	if (hi < 0) {
	    hi = ~hi;
	    lo = -lo;
	    if (lo == 0) hi++;
	}
	if ((uae_s32)src < 0) src = -src;
	if (div_unsigned(hi, lo, src, &quot, &rem) ||
	    (sign & 0x80000000) ? quot > 0x80000000 : quot > 0x7fffffff) {
	    SET_VFLG (1, ctx);
	    SET_NFLG (1, ctx);
	    SET_CFLG (0, ctx);
	} else {
	    if (sign & 0x80000000) quot = -quot;
	    if (((uae_s32)rem < 0) != (save_high < 0)) rem = -rem;
	    SET_VFLG (0, ctx);
	    SET_CFLG (0, ctx);
	    SET_ZFLG (((uae_s32)quot) == 0, ctx);
	    SET_NFLG (((uae_s32)quot) < 0, ctx);
	    m68k_dreg(ctx->newcpu.regs, extra & 7) = rem;
	    m68k_dreg(ctx->newcpu.regs, (extra >> 12) & 7) = quot;
	}
    } else {
	/* unsigned */
	uae_u32 lo = (uae_u32)m68k_dreg(ctx->newcpu.regs, (extra >> 12) & 7);
	uae_u32 hi = 0;
	uae_u32 quot, rem;

	if (extra & 0x400) {
	    hi = (uae_u32)m68k_dreg(ctx->newcpu.regs, extra & 7);
	}
	if (div_unsigned(hi, lo, src, &quot, &rem)) {
	    SET_VFLG (1, ctx);
	    SET_NFLG (1, ctx);
	    SET_CFLG (0, ctx);
	} else {
	    SET_VFLG (0, ctx);
	    SET_CFLG (0, ctx);
	    SET_ZFLG (((uae_s32)quot) == 0, ctx);
	    SET_NFLG (((uae_s32)quot) < 0, ctx);
	    m68k_dreg(ctx->newcpu.regs, extra & 7) = rem;
	    m68k_dreg(ctx->newcpu.regs, (extra >> 12) & 7) = quot;
	}
    }
#endif
}

static inline void
mul_unsigned(uae_u32 src1, uae_u32 src2, uae_u32 *dst_hi, uae_u32 *dst_lo)
{
	uae_u32 r0 = (src1 & 0xffff) * (src2 & 0xffff);
	uae_u32 r1 = ((src1 >> 16) & 0xffff) * (src2 & 0xffff);
	uae_u32 r2 = (src1 & 0xffff) * ((src2 >> 16) & 0xffff);
	uae_u32 r3 = ((src1 >> 16) & 0xffff) * ((src2 >> 16) & 0xffff);
	uae_u32 lo;

	lo = r0 + ((r1 << 16) & 0xffff0000ul);
	if (lo < r0) r3++;
	r0 = lo;
	lo = r0 + ((r2 << 16) & 0xffff0000ul);
	if (lo < r0) r3++;
	r3 += ((r1 >> 16) & 0xffff) + ((r2 >> 16) & 0xffff);
	*dst_lo = lo;
	*dst_hi = r3;
}

void m68k_mull (uae_u32 opcode, uae_u32 src, uae_u16 extra, struct uae_ctx *ctx)
{
#if defined(uae_s64)
    if (extra & 0x800) {
	/* signed variant */
	uae_s64 a = (uae_s64)(uae_s32)m68k_dreg(ctx->newcpu.regs, (extra >> 12) & 7);

	a *= (uae_s64)(uae_s32)src;
	SET_VFLG (0, ctx);
	SET_CFLG (0, ctx);
	SET_ZFLG (a == 0, ctx);
	SET_NFLG (a < 0, ctx);
	if (extra & 0x400)
	    m68k_dreg(ctx->newcpu.regs, extra & 7) = a >> 32;
	else if ((a & UVAL64(0xffffffff80000000)) != 0
		 && (a & UVAL64(0xffffffff80000000)) != UVAL64(0xffffffff80000000))
	{
	    SET_VFLG (1, ctx);
	}
	m68k_dreg(ctx->newcpu.regs, (extra >> 12) & 7) = (uae_u32)a;
    } else {
	/* unsigned */
	uae_u64 a = (uae_u64)(uae_u32)m68k_dreg(ctx->newcpu.regs, (extra >> 12) & 7);

	a *= (uae_u64)src;
	SET_VFLG (0, ctx);
	SET_CFLG (0, ctx);
	SET_ZFLG (a == 0, ctx);
	SET_NFLG (((uae_s64)a) < 0, ctx);
	if (extra & 0x400)
	    m68k_dreg(ctx->newcpu.regs, extra & 7) = a >> 32;
	else if ((a & UVAL64(0xffffffff00000000)) != 0) {
	    SET_VFLG (1, ctx);
	}
	m68k_dreg(ctx->newcpu.regs, (extra >> 12) & 7) = (uae_u32)a;
    }
#else
    if (extra & 0x800) {
	/* signed variant */
	uae_s32 src1,src2;
	uae_u32 dst_lo,dst_hi;
	uae_u32 sign;

	src1 = (uae_s32)src;
	src2 = (uae_s32)m68k_dreg(ctx->newcpu.regs, (extra >> 12) & 7);
	sign = (src1 ^ src2);
	if (src1 < 0) src1 = -src1;
	if (src2 < 0) src2 = -src2;
	mul_unsigned((uae_u32)src1,(uae_u32)src2,&dst_hi,&dst_lo);
	if (sign & 0x80000000) {
		dst_hi = ~dst_hi;
		dst_lo = -dst_lo;
		if (dst_lo == 0) dst_hi++;
	}
	SET_VFLG (0, ctx);
	SET_CFLG (0, ctx);
	SET_ZFLG (dst_hi == 0 && dst_lo == 0, ctx);
	SET_NFLG (((uae_s32)dst_hi) < 0, ctx);
	if (extra & 0x400)
	    m68k_dreg(ctx->newcpu.regs, extra & 7) = dst_hi;
	else if ((dst_hi != 0 || (dst_lo & 0x80000000) != 0)
		 && ((dst_hi & 0xffffffff) != 0xffffffff
		     || (dst_lo & 0x80000000) != 0x80000000))
	{
	    SET_VFLG (1, ctx);
	}
	m68k_dreg(ctx->newcpu.regs, (extra >> 12) & 7) = dst_lo;
    } else {
	/* unsigned */
	uae_u32 dst_lo,dst_hi;

	mul_unsigned(src,(uae_u32)m68k_dreg(ctx->newcpu.regs, (extra >> 12) & 7),&dst_hi,&dst_lo);

	SET_VFLG (0, ctx);
	SET_CFLG (0, ctx);
	SET_ZFLG (dst_hi == 0 && dst_lo == 0, ctx);
	SET_NFLG (((uae_s32)dst_hi) < 0, ctx);
	if (extra & 0x400)
	    m68k_dreg(ctx->newcpu.regs, extra & 7) = dst_hi;
	else if (dst_hi != 0) {
	    SET_VFLG (1, ctx);
	}
	m68k_dreg(ctx->newcpu.regs, (extra >> 12) & 7) = dst_lo;
    }
#endif
}
static char* ccnames[] =
{ "T ","F ","HI","LS","CC","CS","NE","EQ",
  "VC","VS","PL","MI","GE","LT","GT","LE" };

void m68k_reset (struct uae_ctx *ctx)
{
#if EXCEPTION_COUNT
  {
    int i;
    for(i=0;i<256;i++)
      ctx->newcpu.exception_freq[i] = 0;
  }
#endif

  fill_prefetch_0 (ctx);
  ctx->newcpu.regs.kick_mask = 0xF80000;
  ctx->newcpu.regs.s = 1;
  ctx->newcpu.regs.m = 0;
  ctx->newcpu.regs.stopped = 0;
  ctx->newcpu.regs.t1 = 0;
  ctx->newcpu.regs.t0 = 0;
  SET_ZFLG (0, ctx);
  SET_XFLG (0, ctx);
  SET_CFLG (0, ctx);
  SET_VFLG (0, ctx);
  SET_NFLG (0, ctx);
  ctx->newcpu.regs.spcflags = 0;
  ctx->newcpu.regs.intmask = 7;
  ctx->newcpu.regs.vbr = ctx->newcpu.regs.sfc = ctx->newcpu.regs.dfc = 0;
  ctx->newcpu.regs.fpcr = ctx->newcpu.regs.fpsr = ctx->newcpu.regs.fpiar = 0;
}

unsigned long REGPARAM2 op_illg (uae_u32 opcode, struct uae_ctx *ctx)
{
    uaecptr pc = m68k_getpc (ctx);

    if (ctx->uade.uadecore_debug) {
      fprintf(stderr, "op_illg(): going into debug\n");
      activate_debugger(ctx);
    }

    if (opcode == 0x4E7B && get_long (0x10, ctx) == 0 && (pc & 0xF80000) == 0xF80000) {
	write_log ("Your Kickstart requires a 68020 CPU. Giving up.\n");
	ctx->newcpu.broken_in = 1;
	ctx->newcpu.regs.spcflags |= SPCFLAG_BRK;
	ctx->uademain.quit_program = 1;
    }
    if (opcode == 0xFF0D) {
	if ((pc & 0xF80000) == 0xF80000) {
	    /* This is from the dummy Kickstart replacement */
	    uae_u16 arg = get_iword (2, ctx);
	    m68k_incpc (4, ctx);
	    fill_prefetch_0 (ctx);
	    return 4;
	} else if ((pc & 0xF80000) == 0xF00000) {
	    /* User-mode STOP replacement */
	    m68k_setstopped (1, ctx);
	    return 4;
	}
    }

    if ((opcode & 0xF000) == 0xA000 && (pc & 0xF80000) == 0xF00000) {
	/* Calltrap. */
	m68k_incpc(2, ctx);
	/* call_calltrap (opcode & 0xFFF); */
	fill_prefetch_0 (ctx);
	return 4;
    }

    if ((opcode & 0xF000) == 0xF000) {
	Exception(0xB,0, ctx);
	return 4;
    }
    if ((opcode & 0xF000) == 0xA000) {
	if ((pc & 0xF80000) == 0xF00000) {
	  /* Calltrap. */
	  /* call_calltrap (opcode & 0xFFF); */
	}
	Exception(0xA,0, ctx);
	return 4;
    }
    write_log ("Illegal instruction: %04x at %08lx\n", opcode, pc);
    Exception (4,0, ctx);
    return 4;
}

void mmu_op(uae_u32 opcode, uae_u16 extra, struct uae_ctx *ctx)
{
    if ((extra & 0xB000) == 0) { /* PMOVE instruction */

    } else if ((extra & 0xF000) == 0x2000) { /* PLOAD instruction */
    } else if ((extra & 0xF000) == 0x8000) { /* PTEST instruction */
    } else
	op_illg (opcode, ctx);
}

static void do_trace (struct uae_ctx *ctx)
{
    if (ctx->newcpu.regs.t0) {
	uae_u16 opcode;
	/* should also include TRAP, CHK, SR modification FPcc */
	/* probably never used so why bother */
	/* We can afford this to be inefficient... */
	m68k_setpc (m68k_getpc (ctx), ctx);
	fill_prefetch_0 (ctx);
	opcode = get_word (ctx->newcpu.regs.pc, ctx);
	if (opcode == 0x4e72 		/* RTE */
	    || opcode == 0x4e74 		/* RTD */
	    || opcode == 0x4e75 		/* RTS */
	    || opcode == 0x4e77 		/* RTR */
	    || opcode == 0x4e76 		/* TRAPV */
	    || (opcode & 0xffc0) == 0x4e80 	/* JSR */
	    || (opcode & 0xffc0) == 0x4ec0 	/* JMP */
	    || (opcode & 0xff00) == 0x6100  /* BSR */
	    || ((opcode & 0xf000) == 0x6000	/* Bcc */
		&& cctrue((opcode >> 8) & 0xf, ctx))
	    || ((opcode & 0xf0f0) == 0x5050 /* DBcc */
		&& !cctrue((opcode >> 8) & 0xf, ctx)
		&& (uae_s16)m68k_dreg(ctx->newcpu.regs, opcode & 7) != 0))
	{
	    ctx->newcpu.last_trace_ad = m68k_getpc (ctx);
	    ctx->newcpu.regs.spcflags &= ~SPCFLAG_TRACE;
	    ctx->newcpu.regs.spcflags |= SPCFLAG_DOTRACE;
	}
    } else if (ctx->newcpu.regs.t1) {
	ctx->newcpu.last_trace_ad = m68k_getpc (ctx);
	ctx->newcpu.regs.spcflags &= ~SPCFLAG_TRACE;
	ctx->newcpu.regs.spcflags |= SPCFLAG_DOTRACE;
    }
}


static int do_specialties (struct uae_ctx *ctx)
{
    while (ctx->newcpu.regs.spcflags & SPCFLAG_STOP) {
        if (ctx->uade.uadecore_reboot)
	    return 1;
	/* Advance to the next event so the wake lands exactly on the
	   interrupt cycle, not rounded up to a fixed grid (which would
	   make the wake phase depend on the cycle the halt began). */
	do_cycles (MAX(1, ctx->custom.nextevent - ctx->custom.cycles), ctx);
	if (ctx->newcpu.regs.spcflags & (SPCFLAG_INT | SPCFLAG_DOINT)){
	    int intr = intlev (ctx);
	    ctx->newcpu.regs.spcflags &= ~(SPCFLAG_INT | SPCFLAG_DOINT);
	    if (intr != -1 && intr > ctx->newcpu.regs.intmask) {
		Interrupt (intr, ctx);
		ctx->newcpu.regs.stopped = 0;
		ctx->newcpu.regs.spcflags &= ~SPCFLAG_STOP;
	    }
	}
    }

    if (ctx->newcpu.regs.spcflags & SPCFLAG_DOINT) {
	int intr = intlev (ctx);
	ctx->newcpu.regs.spcflags &= ~SPCFLAG_DOINT;
	if (intr != -1 && intr > ctx->newcpu.regs.intmask) {
	    Interrupt (intr, ctx);
	    ctx->newcpu.regs.stopped = 0;
	}
    }
    if (ctx->newcpu.regs.spcflags & SPCFLAG_INT) {
	ctx->newcpu.regs.spcflags &= ~SPCFLAG_INT;
	ctx->newcpu.regs.spcflags |= SPCFLAG_DOINT;
    }
    if (ctx->newcpu.regs.spcflags & (SPCFLAG_BRK | SPCFLAG_MODE_CHANGE)) {
	ctx->newcpu.regs.spcflags &= ~(SPCFLAG_BRK | SPCFLAG_MODE_CHANGE);
	return 1;
    }
    return 0;
}

void m68k_run_1 (struct uae_ctx *ctx)
{
  int cycles;
  uae_u32 opcode;

#if EXCEPTION_COUNT
  int uade_revs = 0;
  int uade_otime = 0;
  int uade_insts = 0;
#endif

  while (1) {

    opcode = GET_OPCODE(ctx);

#if COUNT_INSTRS == 2
    if (ctx->readcpu.table68k[cft_map (opcode)].handler != -1)
      instrcount[ctx->readcpu.table68k[cft_map (opcode)].handler]++;
#elif COUNT_INSTRS == 1
    instrcount[opcode]++;
#endif
    
    cycles = (*ctx->newcpu.cpufunctbl[opcode])(opcode, ctx);

    if (ctx->uade.uadecore_time_critical)
      cycles = 1;

    /*n_insns++;*/
    cycles &= ctx->newcpu.cycles_mask;
    cycles |= ctx->newcpu.cycles_val;
    do_cycles (cycles, ctx);

    if (ctx->newcpu.regs.spcflags) {
      if (do_specialties (ctx))
	break;
    }

    if (ctx->uade.uadecore_reboot)
      break;

#if EXCEPTION_COUNT
    uade_insts++;
    uade_revs++;
    if (uade_revs >= 1000) {
      int i;
      uade_revs -= 1000;
      i = time(0);
      if ((i - uade_otime) > 0) {
	uade_otime = i;
	/* fprintf(stderr, "insts: %d\n", uade_insts); */
	uade_insts = 0;
	fprintf(stderr, "exceptions: ");
	for (i=1; i<64; i++) {
	  if (ctx->newcpu.exception_freq[i])
	    fprintf(stderr, "%.3x: %.8d ", i*4, ctx->newcpu.exception_freq[i]);
	}
	fprintf(stderr, "\n");
      }
    }
#endif
  }
}

void m68k_go(struct uae_ctx *ctx)
{
    reset_frame_rate_hack (ctx);
    update_68k_cycles (ctx);

    while (ctx->uademain.quit_program == 0) {
	uadecore_reset (ctx);
	m68k_reset (ctx);
	customreset (ctx);

	uadecore_handle_r_state(ctx);

	while (ctx->uade.uadecore_reboot == 0 && ctx->uademain.quit_program == 0) {
	    if (ctx->debug.debugging)
		debug (ctx);
	    if (ctx->uademain.quit_program != 0)
		break;
	    m68k_run_1 (ctx);
	}

	uadecore_logging_flush(ctx);

	if (ctx->uade.uadecore_reboot) {
	    if (uade_send_short_message(UADE_COMMAND_TOKEN,
					&ctx->uade.ipc) < 0) {
		fprintf(stderr, "can not send reboot ack token\n");
		exit(1);
	    }
	}
    }
}

static void m68k_verify (uaecptr addr, uaecptr *nextpc, struct uae_ctx *ctx)
{
    uae_u32 opcode, val;
    struct instr *dp;

    opcode = get_iword_1(0, ctx);
    ctx->newcpu.last_op_for_exception_3 = opcode;
    ctx->newcpu.m68kpc_offset = 2;

    if (ctx->newcpu.cpufunctbl[cft_map (opcode)] == op_illg_1) {
	opcode = 0x4AFC;
    }
    dp = ctx->readcpu.table68k + opcode;

    if (dp->suse) {
	if (!verify_ea (dp->sreg, dp->smode, dp->size, &val, ctx)) {
	    Exception (3, 0, ctx);
	    return;
	}
    }
    if (dp->duse) {
	if (!verify_ea (dp->dreg, dp->dmode, dp->size, &val, ctx)) {
	    Exception (3, 0, ctx);
	    return;
	}
    }
}

void m68k_disasm (uaecptr addr, uaecptr *nextpc, int cnt, struct uae_ctx *ctx)
{
    uaecptr newpc = 0;
    ctx->newcpu.m68kpc_offset = addr - m68k_getpc (ctx);
    while (cnt-- > 0) {
	char instrname[20],*ccpt;
	int opwords;
	uae_u32 opcode;
	const struct mnemolookup *lookup;
	struct instr *dp;
	printf ("%08lx: ", m68k_getpc (ctx) + ctx->newcpu.m68kpc_offset);
	for (opwords = 0; opwords < 5; opwords++){
	    printf ("%04x ", get_iword_1 (ctx->newcpu.m68kpc_offset + opwords*2, ctx));
	}
	opcode = get_iword_1 (ctx->newcpu.m68kpc_offset, ctx);
	ctx->newcpu.m68kpc_offset += 2;
	if (ctx->newcpu.cpufunctbl[cft_map (opcode)] == op_illg_1) {
	    opcode = 0x4AFC;
	}
	dp = ctx->readcpu.table68k + opcode;
	for (lookup = lookuptab; lookup->mnemo != dp->mnemo; lookup++)
	    ;

	strcpy (instrname, lookup->name);
	ccpt = strstr (instrname, "cc");
	if (ccpt != 0) {
	    strncpy (ccpt, ccnames[dp->cc], 2);
	}
	printf ("%s", instrname);
	switch (dp->size){
	 case sz_byte: printf (".B "); break;
	 case sz_word: printf (".W "); break;
	 case sz_long: printf (".L "); break;
	 default: printf ("   "); break;
	}

	if (dp->suse) {
	    newpc = m68k_getpc (ctx) + ctx->newcpu.m68kpc_offset;
	    newpc += ShowEA (dp->sreg, dp->smode, dp->size, 0, ctx);
	}
	if (dp->suse && dp->duse)
	    printf (",");
	if (dp->duse) {
	    newpc = m68k_getpc (ctx) + ctx->newcpu.m68kpc_offset;
	    newpc += ShowEA (dp->dreg, dp->dmode, dp->size, 0, ctx);
	}
	if (ccpt != 0) {
	    if (cctrue(dp->cc, ctx))
		printf (" == %08lx (TRUE)", newpc);
	    else
		printf (" == %08lx (FALSE)", newpc);
	} else if ((opcode & 0xff00) == 0x6100) /* BSR */
	    printf (" == %08lx", newpc);
	printf ("\n");
    }
    if (nextpc)
	*nextpc = m68k_getpc (ctx) + ctx->newcpu.m68kpc_offset;
}

void m68k_dumpstate (uaecptr *nextpc, struct uae_ctx *ctx)
{
    int i;
    for (i = 0; i < 8; i++){
	printf ("D%d: %08lx ", i, m68k_dreg(ctx->newcpu.regs, i));
	if ((i & 3) == 3) printf ("\n");
    }
    for (i = 0; i < 8; i++){
	printf ("A%d: %08lx ", i, m68k_areg(ctx->newcpu.regs, i));
	if ((i & 3) == 3) printf ("\n");
    }
    if (ctx->newcpu.regs.s == 0) ctx->newcpu.regs.usp = m68k_areg(ctx->newcpu.regs, 7);
    if (ctx->newcpu.regs.s && ctx->newcpu.regs.m) ctx->newcpu.regs.msp = m68k_areg(ctx->newcpu.regs, 7);
    if (ctx->newcpu.regs.s && ctx->newcpu.regs.m == 0) ctx->newcpu.regs.isp = m68k_areg(ctx->newcpu.regs, 7);
    printf ("USP=%08lx ISP=%08lx MSP=%08lx VBR=%08lx\n",
	    ctx->newcpu.regs.usp,ctx->newcpu.regs.isp,ctx->newcpu.regs.msp,ctx->newcpu.regs.vbr);
    printf ("T=%d%d S=%d M=%d X=%d N=%d Z=%d V=%d C=%d IMASK=%d\n",
	    ctx->newcpu.regs.t1, ctx->newcpu.regs.t0, ctx->newcpu.regs.s, ctx->newcpu.regs.m,
	    GET_XFLG (ctx), GET_NFLG (ctx), GET_ZFLG (ctx), GET_VFLG (ctx), GET_CFLG (ctx), ctx->newcpu.regs.intmask);
    for (i = 0; i < 8; i++){
	printf ("FP%d: %g ", i, ctx->newcpu.regs.fp[i]);
	if ((i & 3) == 3) printf ("\n");
    }
    printf ("N=%d Z=%d I=%d NAN=%d\n",
		(ctx->newcpu.regs.fpsr & 0x8000000) != 0,
		(ctx->newcpu.regs.fpsr & 0x4000000) != 0,
		(ctx->newcpu.regs.fpsr & 0x2000000) != 0,
		(ctx->newcpu.regs.fpsr & 0x1000000) != 0);
    if (ctx->uademain.currprefs->cpu_compatible)
      printf ("prefetch %08lx\n", (unsigned long)do_get_mem_long(&ctx->newcpu.regs.prefetch));

    m68k_disasm(m68k_getpc (ctx), nextpc, 1, ctx);
    if (nextpc)
	printf ("next PC: %08lx\n", *nextpc);
}
