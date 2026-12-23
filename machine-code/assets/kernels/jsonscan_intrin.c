#include <arm_neon.h>
#include <stddef.h>
/* The same algorithm through intrinsics: shows what register allocation and scheduling by hand add (or do not). */
static inline uint8x16_t cls(uint8x16_t v) {
    return vorrq_u8(vcgtq_u8(vdupq_n_u8(33), veorq_u8(v, vdupq_n_u8(2))), vceqq_u8(v, vdupq_n_u8('\\')));
}
size_t json_scan_intrin(const uint8_t *p, size_t n) {
    size_t i = 0;
    const uint8x16_t bit = {1, 2, 4, 8, 16, 32, 64, 128, 1, 2, 4, 8, 16, 32, 64, 128};
    for (; i + 64 <= n; i += 64) {
        uint8x16_t a = cls(vld1q_u8(p + i)), b = cls(vld1q_u8(p + i + 16)), c = cls(vld1q_u8(p + i + 32)), d = cls(vld1q_u8(p + i + 48));
        if (vmaxvq_u8(vorrq_u8(vorrq_u8(a, b), vorrq_u8(c, d)))) {
            uint8x16_t m = vpaddq_u8(vpaddq_u8(vandq_u8(a, bit), vandq_u8(b, bit)), vpaddq_u8(vandq_u8(c, bit), vandq_u8(d, bit)));
            return i + __builtin_ctzll(vgetq_lane_u64(vreinterpretq_u64_u8(vpaddq_u8(m, m)), 0));
        }
    }
    for (; i + 16 <= n; i += 16) {
        uint64_t m = vget_lane_u64(vreinterpret_u64_u8(vshrn_n_u16(vreinterpretq_u16_u8(cls(vld1q_u8(p + i))), 4)), 0);
        if (m) return i + __builtin_ctzll(m) / 4;
    }
    for (; i < n; i++)
        if (p[i] == '"' || p[i] == '\\' || p[i] < 0x20) break;
    return i;
}
