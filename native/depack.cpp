// depack: unpack one compressed or archived music file to stdout.
//
//   depack <file|->     the unpacked bytes on stdout, the packer's name on stderr ("-" reads
//                       stdin); exit 1 if the data is neither a format ancient knows nor an
//                       LHA archive
//
// Packers come from ancient (native/ancient, BSD-2): Amiga XPK (NUKE, DUKE, SQSH, ...), PowerPacker,
// ByteKiller, MMCMP, gzip, bzip2 and many more. LHA/LZH archives come from lhasa (native/lhasa, ISC):
// the first regular file in the archive is written.
#include <cstdio>
#include <cstring>
#include <vector>
#include <ancient/ancient.hpp>

extern "C" {
#include "lhasa.h"
}

static bool read_all(const char *path, std::vector<uint8_t> &out) {
    FILE *f = std::strcmp(path, "-") == 0 ? stdin : std::fopen(path, "rb");
    if (!f) return false;
    uint8_t buf[65536];
    size_t n;
    while ((n = std::fread(buf, 1, sizeof buf, f)) > 0) out.insert(out.end(), buf, buf + n);
    if (f != stdin) std::fclose(f);
    return true;
}

static int lha(std::vector<uint8_t> &data) {
    FILE *f = fmemopen(data.data(), data.size(), "rb");
    if (!f) return 1;
    LHAInputStream *stream = lha_input_stream_from_FILE(f);
    if (!stream) { std::fclose(f); return 1; }
    LHAReader *reader = lha_reader_new(stream);
    int rc = 1;
    for (LHAFileHeader *h; reader && (h = lha_reader_next_file(reader)) != nullptr;) {
        if (std::strcmp(h->compress_method, LHA_COMPRESS_TYPE_DIR) == 0) continue;
        std::fprintf(stderr, "LHA %s: %s\n", h->compress_method, h->filename ? h->filename : "");
        uint8_t buf[65536];
        size_t n, total = 0;
        while ((n = lha_reader_read(reader, buf, sizeof buf)) > 0) {
            if (std::fwrite(buf, 1, n, stdout) != n) break;
            total += n;
        }
        rc = total == h->length ? 0 : 1;
        if (rc) std::fprintf(stderr, "depack: LHA member is damaged (%zu of %llu bytes)\n", total, (unsigned long long)h->length);
        break;
    }
    if (reader) lha_reader_free(reader);
    lha_input_stream_free(stream);
    std::fclose(f);
    return rc;
}

int main(int argc, char **argv) {
    if (argc != 2) {
        std::fprintf(stderr, "usage: depack <file>\n");
        return 2;
    }
    std::vector<uint8_t> packed;
    if (!read_all(argv[1], packed)) {
        std::fprintf(stderr, "depack: cannot read %s\n", argv[1]);
        return 1;
    }
    if (ancient::Decompressor::detect(packed)) {
        try {
            ancient::Decompressor d(packed, true, true);
            std::vector<uint8_t> raw = d.decompress(true);
            std::fprintf(stderr, "%s\n", d.getName().c_str());
            return std::fwrite(raw.data(), 1, raw.size(), stdout) == raw.size() ? 0 : 1;
        } catch (const ancient::Error &) {
            std::fprintf(stderr, "depack: damaged or unsupported packed data\n");
            return 1;
        }
    }
    if (packed.empty()) return 1;
    return lha(packed);
}
