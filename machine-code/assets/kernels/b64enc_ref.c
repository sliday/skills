#include <stddef.h>
#include <stdint.h>
static const char A[65] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
size_t b64enc_ref(char *restrict d, const uint8_t *restrict s, size_t n) {
    char *o = d;
    size_t i = 0;
    for (; i + 3 <= n; i += 3, d += 4) {
        uint32_t v = (uint32_t)s[i] << 16 | s[i + 1] << 8 | s[i + 2];
        d[0] = A[v >> 18]; d[1] = A[v >> 12 & 63]; d[2] = A[v >> 6 & 63]; d[3] = A[v & 63];
    }
    if (i < n) {
        uint32_t v = (uint32_t)s[i] << 16 | (i + 1 < n ? s[i + 1] << 8 : 0);
        d[0] = A[v >> 18]; d[1] = A[v >> 12 & 63]; d[2] = i + 1 < n ? A[v >> 6 & 63] : '='; d[3] = '=';
        d += 4;
    }
    return d - o;
}
