#include <stdint.h>
#include <stddef.h>
#include <math.h>
/* RGBA8: color * alpha / 255 * gain, rounded half to even, at most 255. dst may be src, so no restrict. */
void premul(uint8_t *dst, const uint8_t *src, size_t w, size_t h, size_t dst_stride, size_t src_stride, float gain) {
    for (size_t y = 0; y < h; y++) {
        uint8_t *d = dst + y * dst_stride;
        const uint8_t *s = src + y * src_stride;
        for (size_t x = 0; x < w; x++) {
            uint32_t a = s[4 * x + 3];
            for (int c = 0; c < 3; c++) {
                float t = rintf((float)(s[4 * x + c] * a) / 255.0f * gain);
                d[4 * x + c] = t > 255.0f ? 255 : (uint8_t)t;
            }
            d[4 * x + 3] = a;
        }
    }
}
