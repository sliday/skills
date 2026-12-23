#include <stdint.h>
/* _ref: the branch-free way to write it in C. _branchy: the way people write it first. */
int line_clear_ref(uint16_t *restrict d, const uint16_t *restrict s) {
    int w = 23;
    for (int i = 23; i >= 0; i--) { d[w] = s[i]; w -= s[i] != 0x3ff; }
    for (int i = 0; i < 24; i++) d[i] = i <= w ? 0 : d[i];
    return w + 1;
}
int line_clear_branchy(uint16_t *restrict d, const uint16_t *restrict s) {
    int w = 23;
    for (int i = 23; i >= 0; i--)
        if (s[i] != 0x3ff) d[w--] = s[i];
    int k = w + 1;
    while (w >= 0) d[w--] = 0;
    return k;
}
