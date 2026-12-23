#include <stdint.h>
#include <stddef.h>
/* The oracle: slow, obvious, right. Never shipped. */
size_t first_escape(const uint8_t *p, size_t n) {
    for (size_t i = 0; i < n; i++)
        if (p[i] < 0x20 || p[i] == '"' || p[i] == '\\') return i;
    return n;
}
