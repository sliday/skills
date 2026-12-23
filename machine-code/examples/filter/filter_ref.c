#include <stdint.h>
#include <stddef.h>
size_t filter(uint32_t *dst, const uint32_t *src, size_t n, uint32_t k) {
    size_t m = 0;
    for (size_t i = 0; i < n; i++)
        if (src[i] < k) dst[m++] = src[i];
    return m;
}
