#include <stdint.h>
#include <stddef.h>
/* mc race --gen: strings with nothing to escape, so the search runs to the end. */
void gen(uint8_t *p, size_t n, uint64_t s) {
    for (size_t i = 0; i < n; i++) { s = s * 6364136223846793005u + 1442695040888963407u; uint8_t c = 0x20 + (s >> 57) % 95; p[i] = c == '"' || c == '\\' ? 'x' : c; }
}
