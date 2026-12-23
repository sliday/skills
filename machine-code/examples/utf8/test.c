// Random bytes are almost never valid UTF-8, so `mc race` alone would test one answer. Here: each 1 to 3 byte string and
// each 4 byte string with a lead byte, at moving places in valid text, then mixed text with one planted fault, then speed.
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#ifdef __APPLE__
#include <libproc.h>
#include <pthread.h>
#include <unistd.h>
#define UNIT "cycles"
static double now(void) { struct rusage_info_v4 u; proc_pid_rusage(getpid(), RUSAGE_INFO_V4, (rusage_info_t *)&u); return u.ri_cycles; }
#else
#define UNIT "ns"
static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC_RAW, &t); return t.tv_sec * 1e9 + t.tv_nsec; }
#endif
uint64_t utf8(const uint8_t *, size_t), utf8_ref(const uint8_t *, size_t);
static uint64_t s = 88172645463325252ull;
static uint64_t r(void) { s ^= s << 13; s ^= s >> 7; return s ^= s << 17; }
static int put(uint8_t *p, int kind) {            // one valid code point of 1..4 bytes
    uint32_t c = kind == 1 ? r() % 0x80 : kind == 2 ? 0x80 + r() % 0x780 : kind == 3 ? 0x800 + r() % 0xf800 : 0x10000 + r() % 0x100000;
    if (c >= 0xd800 && c < 0xe000) c = 0x20ac;
    if (c < 0x80) return p[0] = c, 1;
    if (c < 0x800) return p[0] = 0xc0 | c >> 6, p[1] = 0x80 | (c & 63), 2;
    if (c < 0x10000) return p[0] = 0xe0 | c >> 12, p[1] = 0x80 | (c >> 6 & 63), p[2] = 0x80 | (c & 63), 3;
    return p[0] = 0xf0 | c >> 18, p[1] = 0x80 | (c >> 12 & 63), p[2] = 0x80 | (c >> 6 & 63), p[3] = 0x80 | (c & 63), 4;
}
static size_t text(uint8_t *p, size_t n, int mix) {   // exactly n bytes. mix 0: ASCII, 1: mostly ASCII, 2: 1-4 bytes equally, 3: 3 bytes
    size_t i = 0;
    while (i + 4 <= n) i += put(p + i, mix == 0 ? 1 : mix == 1 ? (r() % 16 ? 1 : 2) : mix == 2 ? 1 + r() % 4 : 3);
    while (i < n) p[i++] = 'a';
    return n;
}
static uint8_t *page;                              // 1 MB, then a page that faults
static unsigned long cases, valid;
static void check(const uint8_t *b, size_t n) {
    uint8_t *p = page + (1 << 20) - n;             // ends at the fault page
    memcpy(p, b, n);
    uint64_t w = utf8_ref(p, n), g = utf8(p, n), h = w;
    if (n < 4096) { p = page + (r() & 8191); memcpy(p, b, n); for (int i = 0; i < 16; i++) p[n + i] = r(); h = utf8(p, n); }
    cases++, valid += w;
    if (g != w || h != w) { printf("FAIL n=%zu want %llu got %llu %llu:", n, w, g, h); for (size_t i = 0; i < n && i < 96; i++) printf(" %02x", b[i]); puts(""); exit(1); }
}
int main(int argc, char **argv) {
    static uint8_t b[1 << 16];
    page = mmap(0, (1 << 20) + 65536, PROT_READ | PROT_WRITE, MAP_ANON | MAP_PRIVATE, -1, 0);
    mprotect(page + (1 << 20), 65536, PROT_NONE);
    check(b, 0);
    for (uint32_t x = 0; x < 1 << 24; x++) {        // all 3 byte strings (so all 1 and 2 byte ones, as prefixes)
        if (!(x & 0xff80) && (x & 127) > 2) { x |= 127; continue; }
        size_t at = x * 2654435761u >> 25, n = at + 3 + (x * 40503u >> 13) % 80 * !(x & 1);
        uint8_t t[256]; memset(t, 'x', sizeof t); t[at] = x >> 16, t[at + 1] = x >> 8, t[at + 2] = x;
        check(t, n);
        if (x % 64 == 0) check(t, at + 1), check(t, at + 2);
    }
    for (uint32_t x = 0; x < 16u << 20; x++) {      // leads f0..ff, then each pair of next bytes, the last one from a short list
        static const uint8_t L[16] = {0, 0x7f, 0x80, 0x8f, 0x90, 0x9f, 0xa0, 0xbf, 0xc0, 0xc2, 0xdf, 0xe0, 0xef, 0xf0, 0xf4, 0xff};
        size_t at = x * 2654435761u >> 26;
        uint8_t t[128]; memset(t, 'x', sizeof t); t[at] = 0xf0 | x >> 20, t[at + 1] = x >> 12, t[at + 2] = x >> 4, t[at + 3] = L[x & 15];
        check(t, at + 4 + (x & 16 ? 50 : 0));
    }
    for (int i = 0; i < 2000000; i++) {
        size_t n = r() % (i % 50 ? 200 : 3000);
        text(b, n, i & 3);
        if (n && i % 3 == 1) b[r() % n] = r();
        if (n && i % 3 == 2) b[r() % n] ^= 1 << (r() & 7);
        check(b, n);
    }
    printf("utf8: %lu cases equal, %lu of them valid\n", cases, valid);
    if (argc > 1) return 0;
#ifdef __APPLE__
    pthread_set_qos_class_self_np(QOS_CLASS_USER_INTERACTIVE, 0);
#endif
    static const char *N[] = {"ASCII", "1 in 16 is 2 bytes", "1-4 bytes mixed", "3 byte text"};
    static const size_t Z[] = {12, 100, 1000, 65536};
    for (int m = 0; m < 4; m++) for (int z = 0; z < 4; z++) {
        size_t n = text(b, Z[z], m); double best[2] = {1e30, 1e30}; uint64_t ok = 1;
        int k = 400000 / (n + 100) + 1;
        for (int q = 0; q < 400; q++) for (int h = 0; h < 2; h++) {
            uint64_t (*volatile f)(const uint8_t *, size_t) = h ? utf8 : utf8_ref;
            double t = now(); for (int i = 0; i < k; i++) ok &= f(b, n); t = (now() - t) / k; if (t < best[h]) best[h] = t;
        }
        printf("%-20s n=%-6zu  clang %9.1f  hand %8.1f " UNIT "  %5.1fx  %6.3f " UNIT "/byte%s\n", N[m], n, best[0], best[1], best[0] / best[1], best[1] / n, ok ? "" : "  INVALID");
    }
}
