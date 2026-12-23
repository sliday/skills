#include <stdint.h>
/* Running sum: d[i] = s[0] + ... + s[i]. Returns the total. d == s is allowed. */
uint32_t prefix(uint32_t *d, const uint32_t *s, uint64_t n) {
    uint32_t t = 0;
    for (uint64_t i = 0; i < n; i++) d[i] = t += s[i];
    return t;
}
