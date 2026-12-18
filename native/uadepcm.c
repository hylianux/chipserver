/* uadepcm: Amiga music in the 200-odd formats UADE plays (SoundMon, Future Composer, David
 * Whittaker, Jochen Hippel, TFMX, custom players, ...) to raw PCM. UADE (uade/, GPL-2+) runs
 * the original Amiga replay code in an emulated Amiga: uadecore, next to this program.
 *
 *   uadepcm <file> <subsong> <seconds> [rate]   s16le stereo on stdout (rate 8000-48000,
 *                                               default 48000); subsong from 0 (counted from
 *                                               the file's first subsong); seconds 0 = until
 *                                               the player stops (at most 10 minutes)
 *   uadepcm --info <file>                       one line of JSON: format, player, title,
 *                                               subsong count and each subsong's length in
 *                                               seconds (null = it loops past 10 minutes)
 *
 * UADE's data (players/, score, uaerc, eagleplayer.conf) is looked for in uade-data/ next to
 * this program, then in ../share/chipserver/uade, then in UADE_DATA_DIR.
 */
#include <libgen.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include <uade/uade.h>

#define MAX_SECONDS 600

static char base_dir[PATH_MAX], core_file[PATH_MAX];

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

static int find_data(void) {
    char self[PATH_MAX];
    ssize_t n = readlink("/proc/self/exe", self, sizeof self - 1);
    if (n <= 0) return 0;
    self[n] = 0;
    char *dir = dirname(self);
    const char *env = getenv("UADE_DATA_DIR");
    const char *tries[] = {"%s/uade-data", "%s/../share/chipserver/uade", NULL};
    for (int i = 0; tries[i]; i++) {
        snprintf(base_dir, sizeof base_dir, tries[i], dir);
        char probe[PATH_MAX + 16];
        snprintf(probe, sizeof probe, "%s/score", base_dir);
        if (access(probe, R_OK) == 0) break;
        base_dir[0] = 0;
    }
    if (!base_dir[0] && env) snprintf(base_dir, sizeof base_dir, "%s", env);
    if (!base_dir[0]) return 0;
    snprintf(core_file, sizeof core_file, "%s/uadecore", dir);
    if (access(core_file, X_OK) != 0) snprintf(core_file, sizeof core_file, "%s/uadecore", base_dir);
    return access(core_file, X_OK) == 0;
}

static struct uade_state *new_state(int rate, int seconds) {
    struct uade_config *uc = uade_new_config();
    char buf[32];
    uade_config_set_defaults(uc);
    uade_config_set_option(uc, UC_BASE_DIR, base_dir);
    uade_config_set_option(uc, UC_UADECORE_FILE, core_file);
    snprintf(buf, sizeof buf, "%d", rate);
    uade_config_set_option(uc, UC_FREQUENCY, buf);
    uade_config_set_option(uc, UC_ONE_SUBSONG, NULL);
    uade_config_set_option(uc, UC_NO_CONTENT_DB, NULL);
    snprintf(buf, sizeof buf, "%d", seconds);
    uade_config_set_option(uc, UC_TIMEOUT_VALUE, buf);
    uade_config_set_option(uc, UC_SUBSONG_TIMEOUT_VALUE, buf);
    uade_config_set_option(uc, UC_SILENCE_TIMEOUT_VALUE, "8");
    struct uade_state *st = uade_new_state(uc);
    free(uc);
    return st;
}

/* Starts the file's subsong (from 0); 1 on success. */
static int start(struct uade_state *st, const char *path, int subsong, const struct uade_song_info **info) {
    size_t size;
    void *buf = uade_read_file(&size, path);
    if (!buf) { fprintf(stderr, "uadepcm: cannot read %s\n", path); return 0; }
    int first = -1;
    if (subsong > 0) {                            /* find the file's numbering first */
        if (uade_play_from_buffer(path, buf, size, -1, st) != 1) { free(buf); return 0; }
        first = uade_get_song_info(st)->subsongs.min + subsong;
        uade_stop(st);
    }
    int r = uade_play_from_buffer(path, buf, size, first, st);
    free(buf);
    if (r != 1) { fprintf(stderr, "uadepcm: UADE has no player for %s\n", path); return 0; }
    *info = uade_get_song_info(st);
    return 1;
}

/* Seconds of audio until the subsong ends, or -1 when it runs to the limit. */
static double measure(const char *path, int subsong) {
    struct uade_state *st = new_state(8000, MAX_SECONDS);
    const struct uade_song_info *info;
    double t = -1;
    if (st && start(st, path, subsong, &info)) {
        char buf[8192];
        long long bytes = 0;
        ssize_t n;
        while ((n = uade_read(buf, sizeof buf, st)) > 0) bytes += n;
        t = bytes / 4.0 / 8000.0;
        if (n < 0 || t >= MAX_SECONDS - 1) t = -1;
        uade_stop(st);
    }
    if (st) uade_cleanup_state(st);
    return t;
}

static int info(const char *path) {
    struct uade_state *st = new_state(8000, MAX_SECONDS);
    const struct uade_song_info *in;
    if (!st || !start(st, path, 0, &in)) return 1;
    int count = in->subsongs.max - in->subsongs.min + 1;
    if (count < 1) count = 1;
    if (count > 64) count = 64;
    printf("{\"format\": ");
    json_string(in->formatname);
    printf(", \"player\": ");
    json_string(in->playername);
    printf(", \"title\": ");
    json_string(in->modulename);
    printf(", \"subsongs\": %d, \"default\": %d", count, in->subsongs.def - in->subsongs.min);
    uade_stop(st);
    uade_cleanup_state(st);
    printf(", \"lengths\": [");
    for (int s = 0; s < count; s++) {
        double t = s < 16 ? measure(path, s) : -1;   /* past 16: unknown, so it fades out */
        if (s) printf(", ");
        if (t < 0) printf("null"); else printf("%.2f", t);
    }
    printf("]}\n");
    return 0;
}

static int render(const char *path, int subsong, double seconds, int rate) {
    if (seconds <= 0 || seconds > MAX_SECONDS) seconds = MAX_SECONDS;
    struct uade_state *st = new_state(rate, (int)seconds + 1);
    const struct uade_song_info *in;
    if (!st || !start(st, path, subsong, &in)) return 1;
    long long left = (long long)(seconds * rate) * 4;
    char buf[8192];
    ssize_t n;
    while (left > 0 && (n = uade_read(buf, sizeof buf, st)) > 0) {
        if (n > left) n = (ssize_t)left;
        if (fwrite(buf, 1, n, stdout) != (size_t)n) break;
        left -= n;
    }
    fflush(stdout);
    uade_stop(st);
    uade_cleanup_state(st);
    return 0;
}

int main(int argc, char **argv) {
    if (!find_data()) {
        fprintf(stderr, "uadepcm: UADE's data (uade-data/score) or uadecore not found next to this program\n");
        return 1;
    }
    if (argc == 3 && !strcmp(argv[1], "--info")) return info(argv[2]);
    if (argc >= 4) {
        int rate = argc >= 5 ? atoi(argv[4]) : 48000;
        if (rate < 8000 || rate > 48000) rate = 48000;
        return render(argv[1], atoi(argv[2]), atof(argv[3]), rate);
    }
    fprintf(stderr, "usage: uadepcm <file> <subsong> <seconds> [rate] | uadepcm --info <file>\n");
    return 2;
}
