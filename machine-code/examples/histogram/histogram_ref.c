#include <stdint.h>
#include <stddef.h>
void histogram(const uint8_t *restrict p, size_t n, uint32_t *restrict h) {
    for (int i = 0; i < 256; i++) h[i] = 0;
    for (size_t i = 0; i < n; i++) h[p[i]]++;
}
