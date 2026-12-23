/* Race samples the floats. This proves the two rounding tricks for every product c*a = 0..65025: cc -O2 -ffp-contract=off prove.c -lm && ./a.out */
#include <stdio.h>
#include <stdint.h>
#include <math.h>
int main(void) {
    int near = 0, used = 0, one = 0;
    for (uint32_t x = 0; x <= 65025; x++) {
        volatile float q = (float)x / 255.0f;
        float v = x / 256.0f, w = (x * 257) / 65536.0f;
        near += fmaf(v, 1.0f / 255.0f, v) != q;             /* the obvious form: wrong for some x, and 200000 random cases did not see it */
        used += fmaf(w, 1.0f / 65535.0f, w) != q;           /* the form in premul.s */
        one += ((x + ((x + 128) >> 8) + 128) >> 8) != (uint32_t)rintf(q);
    }
    printf("v + v/255: %d differ   v + v/65535: %d differ   integer, gain 1: %d differ\n", near, used, one);
    return used || one;
}
