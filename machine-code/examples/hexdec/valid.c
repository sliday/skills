#include <stdint.h>
#include <stddef.h>
void gen(uint8_t *p, size_t n, uint64_t s) {
    for (size_t i = 0; i < n; i++) { s = s * 6364136223846793005u + 1442695040888963407u; p[i] = "0123456789abcdefABCDEF"[(s >> 40) % 22]; }
}
