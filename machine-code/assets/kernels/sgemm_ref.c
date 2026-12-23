#include <stddef.h>
#include <string.h>
/* i-k-j order: the loop nest clang vectorises well. */
void sgemm_sq_ref(float *restrict c, const float *restrict a, const float *restrict b, size_t n) {
    memset(c, 0, n * n * sizeof *c);
    for (size_t i = 0; i < n; i++)
        for (size_t k = 0; k < n; k++)
            for (size_t j = 0; j < n; j++) c[i * n + j] += a[i * n + k] * b[k * n + j];
}
