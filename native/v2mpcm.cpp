/* v2mpcm: Farbrausch V2 synthesizer music (.v2m) to raw PCM, with V2 Redux (v2redux/, CC0),
 * which renders each song with the engine of the demo it came from.
 *
 *   v2mpcm <file> <subsong> <seconds>    s16le stereo at 44100 Hz on stdout; subsong is
 *                                        ignored (a v2m holds one song); seconds 0 = to the
 *                                        song's end plus its ring-out (at most 10 minutes)
 *   v2mpcm --info <file>                 one line of JSON: format version, era and length
 */
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

#include "v2redux.h"

static const double MAX_SECONDS = 600.0;
static const int RATE = 44100;

static std::vector<unsigned char> slurp(const char *path) {
    std::vector<unsigned char> data;
    FILE *f = fopen(path, "rb");
    if (!f) return data;
    unsigned char buf[65536];
    size_t n;
    while ((n = fread(buf, 1, sizeof buf, f)) > 0) data.insert(data.end(), buf, buf + n);
    fclose(f);
    return data;
}

static const char *why(v2redux::Result r) {
    switch (r) {
    case v2redux::Result::BadFile: return "not a V2M file";
    case v2redux::Result::UnsupportedVersion: return "a V2M version this player doesn't support";
    case v2redux::Result::FpEnvBroken: return "the floating point setup is broken";
    default: return "cannot open";
    }
}

int main(int argc, char **argv) {
    bool info = argc == 3 && !strcmp(argv[1], "--info");
    if (!info && argc < 4) {
        fprintf(stderr, "usage: v2mpcm <file> <subsong> <seconds> | v2mpcm --info <file>\n");
        return 2;
    }
    const char *path = info ? argv[2] : argv[1];
    std::vector<unsigned char> data = slurp(path);
    if (data.empty()) { fprintf(stderr, "v2mpcm: cannot read %s\n", path); return 1; }
    v2redux::Player player;
    v2redux::Result r = player.open(data.data(), data.size());
    if (r != v2redux::Result::OK) { fprintf(stderr, "v2mpcm: %s: %s\n", path, why(r)); return 1; }
    double length = player.lengthMs() / 1000.0;
    if (info) {
        const char *era = player.eraLabel();
        printf("{\"format\": \"V2M v%d\", \"era\": \"%s\", \"subsongs\": 1, \"lengths\": [", player.fileVersion(),
               era ? era : "");
        if (length > 0 && length < MAX_SECONDS) printf("%.2f", length + 2.0); else printf("null");
        printf("]}\n");
        return 0;
    }
    double seconds = atof(argv[3]);
    if (seconds <= 0 || seconds > MAX_SECONDS) seconds = MAX_SECONDS;
    player.setSongEnd(v2redux::Player::SongEnd::AfterTail, 4000);
    player.play(0);
    long long left = (long long)(seconds * RATE);
    const int chunk = 2048;
    std::vector<float> f(chunk * 2);
    std::vector<short> s(chunk * 2);
    while (left > 0) {
        int n = left < chunk ? (int)left : chunk;
        player.render(f.data(), n);
        for (int i = 0; i < n * 2; i++) {
            float v = f[i] * 32767.0f;
            s[i] = v > 32767.0f ? 32767 : v < -32768.0f ? -32768 : (short)lrintf(v);
        }
        if (fwrite(s.data(), 4, n, stdout) != (size_t)n) break;
        left -= n;
        if (!player.isPlaying()) break;
    }
    fflush(stdout);
    return 0;
}
