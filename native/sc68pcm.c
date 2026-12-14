/* sc68pcm: Atari ST / Amiga SC68 files to raw PCM, with libsc68 (native/sc68, GPL-3).
 *
 *   sc68pcm <file> <track> <seconds> [rate]   s16le stereo on stdout; track 1-based, 0 = the
 *                                             disk's default; seconds 0 = to the track's end
 *                                             (at most 10 minutes); rate default 48000
 *   sc68pcm --info <file>                     one line of JSON: album, artist, default track,
 *                                             and per track: title, seconds (null = unknown)
 *
 * The library's config file is neither read nor written (no_load_config/no_save_config).
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "sc68/sc68.h"

#define MAX_SECONDS 600

static void json_string(const char *s) {
    if (!s) { printf("null"); return; }
    putchar('"');
    for (; *s; s++) {
        unsigned char c = (unsigned char)*s;
        if (c == '"' || c == '\\') printf("\\%c", c);
        else if (c < 0x20 || c >= 0x7f) printf("\\u%04x", c);   /* Atari names: Latin-1 at most */
        else putchar(c);
    }
    putchar('"');
}

static void quiet(int bit, sc68_t *sc68, const char *fmt, va_list list) {
    (void)bit; (void)sc68; (void)fmt; (void)list;
}

static sc68_t *open_file(const char *path, unsigned rate) {
    sc68_init_t init;
    memset(&init, 0, sizeof init);
    init.msg_handler = (sc68_msg_t)quiet;
    init.flags.no_load_config = 1;
    init.flags.no_save_config = 1;
    if (sc68_init(&init)) { fprintf(stderr, "sc68pcm: init failed\n"); return 0; }
    sc68_create_t create;
    memset(&create, 0, sizeof create);
    create.sampling_rate = rate;
    create.name = "sc68pcm";
    sc68_t *sc68 = sc68_create(&create);
    if (!sc68) { fprintf(stderr, "sc68pcm: create failed\n"); return 0; }
    if (sc68_load_uri(sc68, path)) {
        fprintf(stderr, "sc68pcm: cannot load %s: %s\n", path, sc68_error(sc68) ? sc68_error(sc68) : "");
        sc68_destroy(sc68);
        return 0;
    }
    return sc68;
}

static void finish(sc68_t *sc68) {
    sc68_close(sc68);
    sc68_destroy(sc68);
    sc68_shutdown();
}

static int info(const char *path) {
    sc68_t *sc68 = open_file(path, 44100);
    if (!sc68) return 1;
    sc68_music_info_t disk;
    if (sc68_music_info(sc68, &disk, 1, 0)) { fprintf(stderr, "sc68pcm: no music info\n"); finish(sc68); return 1; }
    printf("{\"album\": ");
    json_string(disk.album);
    printf(", \"artist\": ");
    json_string(disk.artist);
    printf(", \"hardware\": ");
    json_string(disk.trk.hw);
    printf(", \"tracks\": %d, \"default_track\": %d, \"track_info\": [", disk.tracks,
           sc68_cntl(sc68, SC68_GET_DEFTRK));
    for (int t = 1; t <= disk.tracks; t++) {
        sc68_music_info_t ti;
        if (t > 1) printf(", ");
        if (sc68_music_info(sc68, &ti, t, 0)) { printf("null"); continue; }
        printf("{\"title\": ");
        json_string(ti.title);
        printf(", \"artist\": ");
        json_string(ti.artist);
        if (ti.trk.time_ms) printf(", \"seconds\": %.2f}", ti.trk.time_ms / 1000.0);
        else printf(", \"seconds\": null}");
    }
    printf("]}\n");
    finish(sc68);
    return 0;
}

int main(int argc, char **argv) {
    if (argc == 3 && strcmp(argv[1], "--info") == 0) return info(argv[2]);
    if (argc < 4) {
        fprintf(stderr, "usage: sc68pcm <file> <track> <seconds> [rate]\n       sc68pcm --info <file>\n");
        return 2;
    }
    int track = atoi(argv[2]);
    double seconds = atof(argv[3]);
    unsigned rate = argc > 4 ? (unsigned)atoi(argv[4]) : 48000;
    if (rate < 8000 || rate > 96000) { fprintf(stderr, "sc68pcm: rate must be 8000-96000\n"); return 2; }

    sc68_t *sc68 = open_file(argv[1], rate);
    if (!sc68) return 1;
    /* a fixed length plays on through loops; "to the end" plays the track once */
    if (sc68_play(sc68, track > 0 ? track : SC68_DEF_TRACK, seconds > 0 ? SC68_INF_LOOP : 1) == SC68_ERROR) {
        fprintf(stderr, "sc68pcm: cannot play track %d\n", track);
        finish(sc68);
        return 1;
    }
    unsigned actual = (unsigned)sc68_cntl(sc68, SC68_GET_SPR);
    if (actual && actual != rate) fprintf(stderr, "sc68pcm: library chose %u Hz, not %u\n", actual, rate);

    long left = (long)((seconds > 0 ? seconds : MAX_SECONDS) * rate + 0.5);   /* frames */
    static short buf[1024 * 2];
    while (left > 0) {
        int n = left < 1024 ? (int)left : 1024;
        int code = sc68_process(sc68, buf, &n);
        if (code == SC68_ERROR) { fprintf(stderr, "sc68pcm: %s\n", sc68_error(sc68) ? sc68_error(sc68) : "error"); break; }
        if (n > 0 && fwrite(buf, 4, (size_t)n, stdout) != (size_t)n) break;   /* reader went away */
        left -= n;
        if (seconds <= 0 && (code & SC68_END)) break;
    }
    finish(sc68);
    return 0;
}
