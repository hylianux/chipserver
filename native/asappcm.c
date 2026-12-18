/* asappcm: Atari 8-bit POKEY music (SAP, including digitized-sample tunes, and the CMC, MPT,
 * RMT, TMC, ... tracker formats) to raw PCM, with ASAP (asap/, GPL-2+).
 *
 *   asappcm <file> <subsong> <seconds>   s16le stereo at 44100 Hz on stdout; subsong from 0;
 *                                        seconds 0 = the length the file gives (else 10 min)
 *   asappcm --info <file>                one line of JSON: format, title, author, subsong
 *                                        count, the default subsong and each subsong's
 *                                        length in seconds (null = unknown or it loops)
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "asap/asap.h"

#define MAX_SECONDS 600

static void json_string(const char *s) {
    putchar('"');
    for (; *s; s++) {
        unsigned char c = (unsigned char)*s;
        if (c == '"' || c == '\\') printf("\\%c", c);
        else if (c < 0x20 || c >= 0x7f) printf("\\u%04x", c);
        else putchar(c);
    }
    putchar('"');
}

static unsigned char *slurp(const char *path, int *len) {
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    unsigned char *buf = malloc(ASAPInfo_MAX_MODULE_LENGTH + 1);
    *len = (int)fread(buf, 1, ASAPInfo_MAX_MODULE_LENGTH + 1, f);
    fclose(f);
    if (*len > ASAPInfo_MAX_MODULE_LENGTH) { free(buf); return NULL; }
    return buf;
}

static ASAP *open_tune(const char *path) {
    int len;
    unsigned char *data = slurp(path, &len);
    if (!data) { fprintf(stderr, "asappcm: cannot read %s\n", path); return NULL; }
    ASAP *asap = ASAP_New();
    if (!ASAP_Load(asap, path, data, len)) {
        fprintf(stderr, "asappcm: ASAP cannot play %s\n", path);
        ASAP_Delete(asap);
        free(data);
        return NULL;
    }
    free(data);
    return asap;
}

static int info(const char *path) {
    ASAP *asap = open_tune(path);
    if (!asap) return 1;
    const ASAPInfo *in = ASAP_GetInfo(asap);
    int songs = ASAPInfo_GetSongs(in);
    const char *ext = strrchr(path, '.');
    printf("{\"format\": ");
    json_string(ext ? ext + 1 : "");
    printf(", \"title\": ");
    json_string(ASAPInfo_GetTitle(in));
    printf(", \"author\": ");
    json_string(ASAPInfo_GetAuthor(in));
    printf(", \"subsongs\": %d, \"default\": %d, \"channels\": %d, \"lengths\": [",
           songs, ASAPInfo_GetDefaultSong(in), ASAPInfo_GetChannels(in));
    for (int s = 0; s < songs; s++) {
        int ms = ASAPInfo_GetDuration(in, s);
        if (s) printf(", ");
        if (ms <= 0 || ASAPInfo_GetLoop(in, s)) printf("null"); else printf("%.2f", ms / 1000.0);
    }
    printf("]}\n");
    ASAP_Delete(asap);
    return 0;
}

static int render(const char *path, int song, double seconds) {
    ASAP *asap = open_tune(path);
    if (!asap) return 1;
    const ASAPInfo *in = ASAP_GetInfo(asap);
    if (song < 0 || song >= ASAPInfo_GetSongs(in)) song = ASAPInfo_GetDefaultSong(in);
    if (seconds <= 0) {
        int ms = ASAPInfo_GetDuration(in, song);
        seconds = ms > 0 ? ms / 1000.0 : MAX_SECONDS;
    }
    if (seconds > MAX_SECONDS) seconds = MAX_SECONDS;
    if (!ASAP_PlaySong(asap, song, (int)(seconds * 1000))) {
        fprintf(stderr, "asappcm: cannot start subsong %d\n", song);
        ASAP_Delete(asap);
        return 1;
    }
    int stereo = ASAPInfo_GetChannels(in) == 2;
    unsigned char buf[8192], out[16384];
    for (;;) {
        int n = ASAP_Generate(asap, buf, sizeof buf, ASAPSampleFormat_S16_L_E);
        if (n <= 0) break;
        const unsigned char *p = buf;
        int m = n;
        if (!stereo) {                             /* mono POKEY: the same sample on both sides */
            for (int i = 0; i + 1 < n; i += 2) {
                out[i * 2] = out[i * 2 + 2] = buf[i];
                out[i * 2 + 1] = out[i * 2 + 3] = buf[i + 1];
            }
            p = out;
            m = n * 2;
        }
        if (fwrite(p, 1, m, stdout) != (size_t)m) break;
        if (n < (int)sizeof buf) break;
    }
    fflush(stdout);
    ASAP_Delete(asap);
    return 0;
}

int main(int argc, char **argv) {
    if (argc == 3 && !strcmp(argv[1], "--info")) return info(argv[2]);
    if (argc >= 4) return render(argv[1], atoi(argv[2]), atof(argv[3]));
    fprintf(stderr, "usage: asappcm <file> <subsong> <seconds> | asappcm --info <file>\n");
    return 2;
}
