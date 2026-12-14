// sidpcm: render a C64 SID tune to raw PCM on stdout (signed 16-bit little-endian, mono).
//   sidpcm <file.sid> <song: 1-based, 0 = the tune's default> <seconds> [rate]
// Builds against libsidplayfp 2.x or 3.x. No ROMs are loaded, so RSID tunes that need the
// KERNAL/BASIC ROMs fail; PSID tunes (the usual kind) play.
#include <sidplayfp/sidplayfp.h>
#include <sidplayfp/SidTune.h>
#include <sidplayfp/SidInfo.h>
#include <sidplayfp/SidConfig.h>
#include <sidplayfp/sidversion.h>
#include <sidplayfp/builders/residfp.h>

#include <cstdio>
#include <cstdlib>
#include <vector>

#if LIBSIDPLAYFP_VERSION_MAJ >= 3
#define SIDPCM_V3 1   // play(cycles) + mix(); builders need no create(); mono/stereo set by initMixer
#endif

int main(int argc, char **argv) {
    if (argc < 4) {
        std::fprintf(stderr, "usage: %s file.sid song seconds [rate]\n", argv[0]);
        return 2;
    }
    const unsigned song = std::strtoul(argv[2], nullptr, 10);
    const double seconds = std::strtod(argv[3], nullptr);
    const unsigned rate = argc > 4 ? std::strtoul(argv[4], nullptr, 10) : 48000;

    SidTune tune(argv[1]);
    if (!tune.getStatus()) {
        std::fprintf(stderr, "sidpcm: %s\n", tune.statusString());
        return 1;
    }
    tune.selectSong(song);

    sidplayfp engine;
    ReSIDfpBuilder builder("sidpcm");
#ifndef SIDPCM_V3
    builder.create(engine.info().maxsids());
    if (!builder.getStatus()) {
        std::fprintf(stderr, "sidpcm: %s\n", builder.error());
        return 1;
    }
#endif
    SidConfig cfg;
    cfg.frequency = rate;
    cfg.samplingMethod = SidConfig::RESAMPLE_INTERPOLATE;
#ifndef SIDPCM_V3
    cfg.playback = SidConfig::MONO;
#endif
    cfg.sidEmulation = &builder;
    if (!engine.config(cfg) || !engine.load(&tune)) {
        std::fprintf(stderr, "sidpcm: %s\n", engine.error());
        return 1;
    }

    const unsigned long total = static_cast<unsigned long>(seconds * rate);
    unsigned long written = 0;
#ifdef SIDPCM_V3
    engine.initMixer(false);
    std::vector<short> buf(1 << 16);
    while (written < total) {
        const int produced = engine.play(5000);   // CPU cycles per step
        if (produced < 0) {
            std::fprintf(stderr, "sidpcm: %s\n", engine.error());
            return 1;
        }
        if (static_cast<size_t>(produced) > buf.size()) buf.resize(produced);
        unsigned n = engine.mix(buf.data(), produced);
        if (written + n > total) n = total - written;
        if (n && std::fwrite(buf.data(), sizeof(short), n, stdout) != n) return 0;   // reader went away
        written += n;
    }
#else
    std::vector<short> buf(4096);
    while (written < total) {
        unsigned n = engine.play(buf.data(), buf.size());
        if (!n) {
            std::fprintf(stderr, "sidpcm: %s\n", engine.error());
            return 1;
        }
        if (written + n > total) n = total - written;
        if (std::fwrite(buf.data(), sizeof(short), n, stdout) != n) return 0;
        written += n;
    }
#endif
    return 0;
}
