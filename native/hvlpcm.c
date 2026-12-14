/* hvlpcm: AHX and HivelyTracker (HVL) tunes to raw PCM, with the HivelyTracker replayer.
 *
 *   hvlpcm <file> <subsong> <seconds> [rate]   s16le stereo on stdout (rate 8000-48000,
 *                                              default 48000); seconds 0 = to the song's end
 *                                              (at most 10 minutes)
 *   hvlpcm --info <file>                       one line of JSON: title, subsong count and, per
 *                                              subsong, seconds to the song's end (null = it
 *                                              loops past 10 minutes)
 *
 * The replayer produces one frame per 1/50 s (more for speed-multiplied tunes, handled inside).
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "hivelytracker/types.h"
#include "hivelytracker/replay.h"

#define MAX_FRAMES (10 * 60 * 50)

static void json_string(const char *s) {
    putchar('"');
    for (; *s; s++) {
        unsigned char c = (unsigned char)*s;
        if (c == '"' || c == '\\') printf("\\%c", c);
        else if (c < 0x20 || c >= 0x7f) printf("\\u%04x", c);   /* Amiga names: Latin-1 at most */
        else putchar(c);
    }
    putchar('"');
}

static int info(const char *path) {
    const uint32 rate = 8000;                   /* low rate: measuring only */
    struct hvl_tune *ht = hvl_LoadTune((TEXT *)path, rate, 2);
    if (!ht) { fprintf(stderr, "hvlpcm: cannot load %s\n", path); return 1; }
    int8 *buf = malloc(rate * 4 / 50 * 4 + 64);
    printf("{\"title\": ");
    json_string((const char *)ht->ht_Name);
    printf(", \"version\": %d, \"subsongs\": %d, \"lengths\": [", ht->ht_Version, ht->ht_SubsongNr + 1);
    for (int s = 0; s <= ht->ht_SubsongNr; s++) {
        if (s) printf(", ");
        if (!hvl_InitSubsong(ht, s)) { printf("null"); continue; }
        ht->ht_SongEndReached = 0;
        int frames = 0;
        while (frames < MAX_FRAMES && !ht->ht_SongEndReached) {
            hvl_DecodeFrame(ht, buf, buf + 2, 4);
            frames++;
        }
        if (ht->ht_SongEndReached) printf("%.2f", frames / 50.0);
        else printf("null");
    }
    printf("]}\n");
    free(buf);
    hvl_FreeTune(ht);
    return 0;
}

int main(int argc, char **argv) {
    hvl_InitReplayer();
    if (argc == 3 && strcmp(argv[1], "--info") == 0) return info(argv[2]);
    if (argc < 4) {
        fprintf(stderr, "usage: hvlpcm <file> <subsong> <seconds> [rate]\n       hvlpcm --info <file>\n");
        return 2;
    }
    int subsong = atoi(argv[2]);
    double seconds = atof(argv[3]);
    uint32 rate = argc > 4 ? (uint32)atoi(argv[4]) : 48000;
    if (rate < 8000 || rate > 48000) { fprintf(stderr, "hvlpcm: rate must be 8000-48000\n"); return 2; }

    struct hvl_tune *ht = hvl_LoadTune((TEXT *)argv[1], rate, 2);   /* 2 = 50% stereo, like AHX */
    if (!ht) { fprintf(stderr, "hvlpcm: cannot load %s\n", argv[1]); return 1; }
    if (!hvl_InitSubsong(ht, subsong)) { fprintf(stderr, "hvlpcm: no subsong %d\n", subsong); return 1; }
    ht->ht_SongEndReached = 0;

    int frame_bytes = rate * 4 / 50;            /* stereo s16 per 1/50 s */
    int8 *buf = malloc(frame_bytes + 64);
    long frames = seconds > 0 ? (long)(seconds * 50 + 0.5) : MAX_FRAMES;
    for (long f = 0; f < frames; f++) {
        if (seconds <= 0 && ht->ht_SongEndReached) break;
        hvl_DecodeFrame(ht, buf, buf + 2, 4);
        if (fwrite(buf, frame_bytes, 1, stdout) != 1) break;   /* reader went away */
    }
    free(buf);
    hvl_FreeTune(ht);
    return 0;
}
