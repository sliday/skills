#include <stdint.h>
#include <math.h>
/* First index of the smallest value. NaN never wins; 0 when nothing is below +infinity. */
uint64_t argmin(const float *a, uint64_t n) {
    float m = INFINITY; uint64_t best = 0;
    for (uint64_t i = 0; i < n; i++) if (a[i] < m) { m = a[i]; best = i; }
    return best;
}
