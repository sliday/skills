#include <stdint.h>
#include <stddef.h>
/* The oracle: slow, obvious, right. Never shipped. */
static int digit(uint8_t c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}
uint64_t hexdec(uint8_t *restrict dst, const uint8_t *restrict src, uint64_t n) {
    for (uint64_t i = 0; i < n; i++) {
        int h = digit(src[2 * i]), l = digit(src[2 * i + 1]);
        if (h < 0 || l < 0) return i;
        dst[i] = (uint8_t)(h << 4 | l);
    }
    return n;
}
