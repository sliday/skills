// u64 sum8(const u8 *s, u64 n): sum of bytes, SME2.   x0 s, x1 n -> x0
//   x9 bytes per group of 4 vectors (256 on M4), x10 done, x11 bytes a turn, x12 last full start, w8 ZA slice base
//   z8 = ones: udot against it adds 4 bytes per 32-bit lane. 8 ZA groups take turns, so no group waits for itself
// Way in, way out and the trip of the result cost about 220 cycles: below 16 KB call sum8_neon.s
// A lane holds 2^32: good for 8 GB. Needs hw.optional.arm.FEAT_SME2 = 1
.arch_extension sme2
.text
.globl _sum8
.p2align 6
_sum8:
 stp d8, d9, [sp, #-64]!
 stp d10, d11, [sp, #16]
 stp d12, d13, [sp, #32]
 stp d14, d15, [sp, #48]
 smstart
 cntb x9, all, mul #4
 mov z8.b, #1
 zero {za}
 mov w8, #0
 mov x10, #0
 ptrue pn8.b
 lsl x11, x9, #3            // 8 groups a turn
 subs x12, x1, x11
 b.lo 2f
1: add x13, x0, x10
.irp k, 0, 1, 2, 3, 4, 5, 6, 7
 ld1b {z0.b-z3.b}, pn8/z, [x13]
 udot za.s[w8, \k, vgx4], {z0.b-z3.b}, z8.b
 add x13, x13, x9
.endr
 add x10, x10, x11
 cmp x10, x12
 b.ls 1b
2: whilelo pn8.b, x10, x1, vlx4
 b.none 4f
3: ld1b {z0.b-z3.b}, pn8/z, [x0, x10]
 udot za.s[w8, 0, vgx4], {z0.b-z3.b}, z8.b
 add x10, x10, x9
 whilelo pn8.b, x10, x1, vlx4
 b.any 3b
4: ptrue p0.s
 mov z20.d, #0
.irp k, 0, 1, 2, 3, 4, 5, 6, 7
 mova {z0.d-z3.d}, za.d[w8, \k, vgx4]
 uaddv d4, p0, z0.s
 uaddv d5, p0, z1.s
 uaddv d6, p0, z2.s
 uaddv d7, p0, z3.s
 add z4.d, z4.d, z5.d
 add z6.d, z6.d, z7.d
 add z4.d, z4.d, z6.d
 add z20.d, z20.d, z4.d
.endr
 fmov x0, d20
 smstop
 ldp d10, d11, [sp, #16]
 ldp d12, d13, [sp, #32]
 ldp d14, d15, [sp, #48]
 ldp d8, d9, [sp], #64
 ret
