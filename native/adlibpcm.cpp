/* adlibpcm: AdLib / OPL FM music (HSC, AMD, RAD, D00, A2M, CMF, IMF, ... ) to raw PCM, with
 * AdPlug (adplug/, LGPL-2.1) and the Nuked OPL3 emulator it carries.
 *
 *   adlibpcm <file> <subsong> <seconds> [rate]   s16le stereo on stdout (rate 8000-48000,
 *                                                default 48000); subsong from 0; seconds 0 =
 *                                                to the song's end (at most 10 minutes)
 *   adlibpcm --info <file>                       one line of JSON: format, title, author,
 *                                                subsong count and each subsong's length in
 *                                                seconds (null = it loops past 10 minutes)
 */
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include "adplug.h"
#include "nemuopl.h"
#include "silentopl.h"

static const double MAX_SECONDS = 600.0;

static void json_string(const std::string &s) {
    putchar('"');
    for (unsigned char c : s) {
        if (c == '"' || c == '\\') printf("\\%c", c);
        else if (c < 0x20 || c >= 0x7f) printf("\\u%04x", c);   /* DOS names: treat as Latin-1 */
        else putchar(c);
    }
    putchar('"');
}

static std::string trim(std::string s) {
    while (!s.empty() && (unsigned char)s.back() <= ' ') s.pop_back();
    size_t i = 0;
    while (i < s.size() && (unsigned char)s[i] <= ' ') i++;
    return s.substr(i);
}

/* Seconds until the player says the song is over (it loops), or -1 past MAX_SECONDS. */
static double measure(CPlayer *p, int subsong) {
    p->rewind(subsong);
    double t = 0;
    while (t < MAX_SECONDS) {
        bool more = p->update();
        float hz = p->getrefresh();
        t += 1.0 / (hz > 0 ? hz : 70.0);
        if (!more) return t;
    }
    return -1;
}

static int info(const char *path) {
    CSilentopl opl;
    CPlayer *p = CAdPlug::factory(path, &opl);
    if (!p) { fprintf(stderr, "adlibpcm: not an AdLib file AdPlug knows: %s\n", path); return 1; }
    int subsongs = p->getsubsongs();
    if (subsongs < 1) subsongs = 1;
    if (subsongs > 256) subsongs = 256;
    printf("{\"format\": ");
    json_string(trim(p->gettype()));
    printf(", \"title\": ");
    json_string(trim(p->gettitle()));
    printf(", \"author\": ");
    json_string(trim(p->getauthor()));
    printf(", \"subsongs\": %d, \"lengths\": [", subsongs);
    for (int s = 0; s < subsongs; s++) {
        double t = measure(p, s);
        if (s) printf(", ");
        if (t < 0) printf("null"); else printf("%.2f", t);
    }
    printf("]}\n");
    delete p;
    return 0;
}

static int render(const char *path, int subsong, double seconds, int rate) {
    CNemuopl opl(rate);
    CPlayer *p = CAdPlug::factory(path, &opl);
    if (!p) { fprintf(stderr, "adlibpcm: not an AdLib file AdPlug knows: %s\n", path); return 1; }
    if (subsong < 0 || subsong >= (int)p->getsubsongs()) subsong = 0;
    p->rewind(subsong);
    if (seconds <= 0 || seconds > MAX_SECONDS) seconds = MAX_SECONDS;
    long long left = (long long)(seconds * rate);
    std::vector<short> buf;
    double carry = 0;
    bool more = true;
    while (left > 0 && more) {
        more = p->update();
        float hz = p->getrefresh();
        double frames = rate / (hz > 0 ? hz : 70.0) + carry;
        long long n = (long long)frames;
        carry = frames - n;
        if (n > left) n = left;
        if (n <= 0) continue;
        buf.resize(n * 2);
        opl.update(buf.data(), (int)n);
        if (fwrite(buf.data(), 4, n, stdout) != (size_t)n) break;   /* the reader went away */
        left -= n;
    }
    fflush(stdout);
    delete p;
    return 0;
}

int main(int argc, char **argv) {
    if (argc == 3 && !strcmp(argv[1], "--info")) return info(argv[2]);
    if (argc >= 4) {
        int rate = argc >= 5 ? atoi(argv[4]) : 48000;
        if (rate < 8000 || rate > 48000) rate = 48000;
        return render(argv[1], atoi(argv[2]), atof(argv[3]), rate);
    }
    fprintf(stderr, "usage: adlibpcm <file> <subsong> <seconds> [rate] | adlibpcm --info <file>\n");
    return 2;
}
