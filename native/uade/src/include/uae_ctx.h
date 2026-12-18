#ifndef _UADE_CTX_H_
#define _UADE_CTX_H_

#include <limits.h>

#include "sinctable.h"
#include "write_audio.h"
#include "sysdeps.h"
#include "machdep/m68k.h"

#include <uade/uadeipc.h>

/* Queue length 256 implies minimum emulated period of 8. This should be
 * sufficient for all imaginable purposes. This must be power of two. */
#define SINC_QUEUE_LENGTH 256

#ifndef REGPARAM
#define REGPARAM
#endif

typedef struct {
    int time, output;
} sinc_queue_t;

struct audio_channel_data {
    unsigned long adk_mask;
    unsigned long evtime;
    unsigned char dmaen, intreq2, data_written;
    uaecptr lc, pt;

    int state, wper, wlen;
    int current_sample;
    int sample_accum, sample_accum_time;
    int output_state;
    sinc_queue_t sinc_queue[SINC_QUEUE_LENGTH];
    int sinc_queue_time;
    int sinc_queue_head;
    int vol;
    uae_u16 dat, nextdat, per, len;    

    /* Debug variables */
    uaecptr ptend, nextdatpt, nextdatptend, datpt, datptend;
};

struct filter_state {
    float rc1, rc2, rc3, rc4, rc5;
};

/* events.h context. Note: Needs a forward declaration for struct uae_ctx */
struct uae_ctx;

typedef void (*evfunc)(struct uae_ctx *ctx);

struct ev
{
    int active;
    unsigned long int evtime, oldcycles;
    evfunc handler;
};

enum {
    ev_hsync, ev_copper, ev_cia,
    ev_blitter, ev_diskblk, ev_diskindex,
    ev_max
};

/* custom.c state related */
enum diw_states
{
    DIW_waiting_start, DIW_waiting_stop
};

enum copper_states {
    COP_stop,
    COP_rdelay1, COP_read1, COP_read2,
    COP_bltwait,
    COP_wait1, COP_wait1b, COP_wait2,
};

struct copper {
    /* The current instruction words.  */
    unsigned int i1, i2;
    enum copper_states state;
    /* Instruction pointer.  */
    uaecptr ip;
    int hpos, vpos, count;
    unsigned int ignore_next;
    unsigned int do_move;
    enum diw_states vdiw;
};

/* debug.c */
#define	MAX_HIST	10000

/* memory.c */
typedef uae_u32 (*mem_get_func)(uaecptr, struct uae_ctx *ctx) REGPARAM;
typedef void (*mem_put_func)(uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;
typedef uae_u8 *(*xlate_func)(uaecptr, struct uae_ctx *ctx) REGPARAM;
typedef int (*check_func)(uaecptr, uae_u32, struct uae_ctx *ctx) REGPARAM;

typedef struct {
    /* These ones should be self-explanatory... */
    mem_get_func lget, wget, bget;
    mem_put_func lput, wput, bput;
    /* Use xlateaddr to translate an Amiga address to a uae_u8 * that can
     * be used to address memory without calling the wget/wput functions.
     * This doesn't work for all memory banks, so this function may call
     * abort(). */
    xlate_func xlateaddr;
    /* To prevent calls to abort(), use check before calling xlateaddr.
     * It checks not only that the memory bank can do xlateaddr, but also
     * that the pointer points to an area of at least the specified size.
     * This is used for example to translate bitplane pointers in custom.c */
    check_func check;
} addrbank;

/* newcpu.c */
typedef char flagtype;
typedef unsigned long cpuop_func (uae_u32, struct uae_ctx *ctx) REGPARAM;

#define EXCEPTION_COUNT 0


struct regstruct
{
    uae_u32 regs[16];
    uaecptr  usp,isp,msp;
    uae_u16 sr;
    flagtype t1;
    flagtype t0;
    flagtype s;
    flagtype m;
    flagtype x;
    flagtype stopped;
    int intmask;

    uae_u32 pc;
    uae_u8 *pc_p;
    uae_u8 *pc_oldp;

    uae_u32 vbr,sfc,dfc;

    double fp[8];
    uae_u32 fpcr,fpsr,fpiar;

    uae_u32 spcflags;
    uae_u32 kick_mask;

    /* Fellow sources say this is 4 longwords. That's impossible. It needs
     * to be at least a longword. The HRM has some cryptic comment about two
     * instructions being on the same longword boundary.
     * The way this is implemented now seems like a good compromise.
     */
    uae_u32 prefetch;
};

/* uade.c */
struct uade_file;
struct binary_deduper;

struct uade_song {
  char playername[PATH_MAX];       /* filename of eagleplayer */
  char modulename[PATH_MAX];       /* filename of song */
  char scorename[PATH_MAX];        /* filename of score file */

  int min_subsong;
  int max_subsong;
  int cur_subsong;
};

/* uademain.c */
struct uae_prefs;

/* readcpu.c */
struct instr {
    long int handler;
    unsigned char dreg;
    unsigned char sreg;
    signed char dpos;
    signed char spos;
    unsigned char sduse;
    int flagdead:8, flaglive:8;
    unsigned int mnemo:8;
    unsigned int cc:4;
    unsigned int plev:2;
    unsigned int size:2;
    unsigned int smode:5;
    unsigned int stype:3;
    unsigned int dmode:5;
    unsigned int suse:1;
    unsigned int duse:1;
    unsigned int unused1:1;
    unsigned int clev:3;
    unsigned int unused2:5;
};

/* sd-sound-generic.c */
#define MAX_SOUND_BUF_SIZE (65536)

/* state_detection.c */
struct state_detection;

/* uade_logging.c */
struct uade_logging;

/* All context */
struct uae_ctx {
    struct {
	void (*sample_handler) (struct uae_ctx *ctx);
	void (*sample_prehandler) (unsigned long best_evtime, struct uae_ctx *ctx);

        struct audio_channel_data audio_channel[4];

        /* Average time in bus cycles to output a new sample */
        float sample_evtime_interval;
        float next_sample_evtime;

        int audio_mutemask;

        struct uade_write_audio *write_audio_state;

        int use_text_scope;

        int sound_use_filter;

        unsigned long last_audio_cycles;

        int audperhack;

        struct filter_state sound_filter_state[2];

        float a500e_filter1_a0;
        float a500e_filter2_a0;
        float filter_a0; /* a500 and a1200 use the same */
    } audio;

    struct {
        unsigned int clock_control_d;
        unsigned int clock_control_e;
        unsigned int clock_control_f;

        unsigned int ciaaicr,ciaaimask,ciabicr,ciabimask;
        unsigned int ciaacra,ciaacrb,ciabcra,ciabcrb;
        unsigned long ciaata,ciaatb,ciabta,ciabtb;
        unsigned long ciaatod,ciabtod,ciaatol,ciabtol,ciaaalarm,ciabalarm;
        int ciaatlatch,ciabtlatch;

        unsigned int ciaapra, ciabpra;

        unsigned int gui_ledstate;
        int gui_ledstate_forced;

        unsigned long ciaala,ciaalb,ciabla,ciablb;
        int ciaatodon, ciabtodon;
        unsigned int ciaaprb,ciaadra,ciaadrb,ciaasdr;
        unsigned int ciabprb,ciabdra,ciabdrb,ciabsdr;

        int div10;
        int lastdiv10;

        int kbstate, kback, ciaasdr_unread;

        int prtopen;
        FILE *prttmp;
    } cia;

    struct {
        unsigned int total_skipped;

        /* Mouse and joystick emulation */

        int buttonstate[3];
        int joy0button, joy1button;

        /* Events */
        unsigned long int cycles, nextevent, is_lastline;
        int rpt_did_reset;
        struct ev eventtab[ev_max];

        int vpos;
        uae_u16 lof;
        int next_lineno;
        int lof_changed;

        uae_u16 cregs[256];

        uae_u16 intena,intreq;
        uae_u16 dmacon;
        uae_u16 adkcon; /* used by audio code */

        uae_u32 cop1lc,cop2lc,copcon;

        int maxhpos;
        int maxvpos;
        unsigned int beamcon0, new_beamcon0;
        int ntscmode;

        int plffirstline, plflastline, plfstrt, plflinelen;
        struct copper cop_state;

        uae_u16 potgo_value;

        uae_u16 pot0dat_cnt;

        unsigned int waitmasktab[256];

        /*
         * Statistics
         */
        unsigned long int msecs, lastframetime;
        unsigned long int frametime, timeframes;
        unsigned long int seconds_base;
        /*
         * Set to 1 to leave out the current frame in average frame time
         * calculation. Useful if the debugger was active.
         */
        int bogusframe;
    } custom;

    struct {
        int debugger_active;
        uaecptr skipaddr;
        int do_skip;
        int wait_interrupt;
        int debugging;
        int debug_interrupt_happened;
        int firsthist;
        int lasthist;
#ifdef NEED_TO_DEBUG_BADLY
        struct regstruct history[MAX_HIST];
        union flagu historyf[MAX_HIST];
#else
        uaecptr history[MAX_HIST];
#endif
        uae_u32 *vlist;
    } debug;

    struct {
        struct flag_struct regflags;
    } machdep;

    struct {
	/* Chip memory */
	uae_u8 *chipmemory;
	/* Kick memory */
	uae_u8 *kickmemory;
	/* Slow memory */
	uae_u8 *bogomemory;
	/* A3000 motherboard fast memory */
	uae_u8 *a3000memory;

	addrbank *mem_banks[65536];

	uae_u32 allocated_chipmem;
	uae_u32 allocated_fastmem;
	uae_u32 allocated_bogomem;
	uae_u32 allocated_gfxmem;
	uae_u32 allocated_z3fastmem;
	uae_u32 allocated_a3000mem;

	uae_u32 chipmem_mask;
	uae_u32 kickmem_mask;
	uae_u32 bogomem_mask;
	uae_u32 a3000mem_mask;

	int mbres_val;
    } memory;

    struct {
        struct regstruct regs;
        struct regstruct lastint_regs;
        int broken_in;
        int caar;
        int cacr;

        /* Opcode of faulting instruction */
        uae_u16 last_op_for_exception_3;
        /* PC at fault time */
        uaecptr last_addr_for_exception_3;
        /* Address that generated the exception */
        uaecptr last_fault_for_exception_3;

        int movem_index1[256];
        int movem_index2[256];
        int movem_next[256];

        int fpp_movem_index1[256];
        int fpp_movem_index2[256];
        int fpp_movem_next[256];

        cpuop_func *cpufunctbl[65536];

#if EXCEPTION_COUNT
        int exception_freq[0x100];
#endif

        int n_insns;
        int n_spcinsns;

        uaecptr last_trace_ad;

        struct regstruct regs_backup[16];
        int backup_pointer;
        long int m68kpc_offset;
        int lastint_no;
        unsigned long cycles_mask;
        unsigned long cycles_val;
    } newcpu;

    struct {
        struct uade_ipc ipc;

        int uadecore_audio_skip;
        int uadecore_audio_output;
        int uadecore_audio_start_slow;
        int uadecore_debug;
        int uadecore_read_size;
        int uadecore_reboot;
        int uadecore_time_critical;
        int uadecore_has_been_booted;

        int disable_modulechange;
        int old_ledstate;
        int big_endian;
        int execdebug;
        int highmem;
        struct uade_song song;
        int speed_hack;

        char epoptions[256];
        size_t epoptionsize;

        struct uade_file *cachedfile;
        char cachedfilename[PATH_MAX];

        // For detecting song end by tracking all pattern positions that are visited
        struct binary_deduper *song_end_helper;
    } uade;

    struct {
        struct uae_prefs *currprefs;
        struct uae_prefs *changed_prefs;
        int quit_program;
    } uademain;

    struct {
        int nr_cpuop_funcs;
        struct instr *table68k;
        int mismatch;
    } readcpu;

    struct {
        uae_u16 sndbuffer[MAX_SOUND_BUF_SIZE / 2];
        uae_u16 *sndbufpt;

        int sound_bytes_per_second;
    } sound;

    // Initialized lazily in uade_state_detection_init()
    struct state_detection *state_detection;

    // Initialized lazily in uade_logging_str()
    struct uade_logging *uade_logging;
};


static inline int cctrue(int cc, struct uae_ctx *ctx)
{
    uae_u32 cznv = ctx->machdep.regflags.cznv;
    switch(cc){
     case 0: return 1;                       /* T */
     case 1: return 0;                       /* F */
     case 2: return (cznv & 0x41) == 0; /* !GET_CFLG && !GET_ZFLG;  HI */
     case 3: return (cznv & 0x41) != 0; /* GET_CFLG || GET_ZFLG;    LS */
     case 4: return (cznv & 1) == 0;        /* !GET_CFLG;               CC */
     case 5: return (cznv & 1) != 0;           /* GET_CFLG;                CS */
     case 6: return (cznv & 0x40) == 0; /* !GET_ZFLG;               NE */
     case 7: return (cznv & 0x40) != 0; /* GET_ZFLG;                EQ */
     case 8: return (cznv & 0x800) == 0;/* !GET_VFLG;               VC */
     case 9: return (cznv & 0x800) != 0;/* GET_VFLG;                VS */
     case 10:return (cznv & 0x80) == 0; /* !GET_NFLG;               PL */
     case 11:return (cznv & 0x80) != 0; /* GET_NFLG;                MI */
     case 12:return (((cznv << 4) ^ cznv) & 0x800) == 0; /* GET_NFLG == GET_VFLG;             GE */
     case 13:return (((cznv << 4) ^ cznv) & 0x800) != 0;/* GET_NFLG != GET_VFLG;             LT */
     case 14:
	cznv &= 0x8c0;
	return (((cznv << 4) ^ cznv) & 0x840) == 0; /* !GET_ZFLG && (GET_NFLG == GET_VFLG);  GT */
     case 15:
	cznv &= 0x8c0;
	return (((cznv << 4) ^ cznv) & 0x840) != 0; /* GET_ZFLG || (GET_NFLG != GET_VFLG);   LE */
    }
    abort();
    return 0;
}

#endif
