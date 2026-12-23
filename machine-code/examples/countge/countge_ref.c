#include <stdint.h>
uint64_t countge(const uint8_t *s, uint64_t n, uint32_t k) {
    uint64_t r = 0;
    for (uint64_t i = 0; i < n; i++) r += s[i] >= k;
    return r;
}
