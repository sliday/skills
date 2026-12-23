// void premul(u8 *dst, const u8 *src, size_t w, size_t h, size_t dst_stride, size_t src_stride, f32 gain)
// x0 dst  x1 src  x2 w  x3 h  x4 dst_stride  x5 src_stride  s0 gain
// state: none between pixels.
// x = c*a in 0..65025. v = x*257/65536 is exact (24 bits); v + v*k in one fmla, k = 1/65535, equals (float)x/255.0f
//   for all 65026 x (prove.c), so no fdiv. Then * gain, fcvtnu (half to even), saturate.
// gain == 1: (x + ((x+128)>>8) + 128) >> 8 = urshr + raddhn, equal for all 65026 x (prove.c).
// alpha: copied (8 pixels: xtn; 4 pixels: tbx keeps the source byte); in the 1-2 pixel and gain 1 paths times 255.
// map: x6 4w  x7 offset of the last vector pair  x9 dst  x10 src  x11 pixels left  x14 pixels in the tail
//   general: v0,v1 pixels  v24,v25 last 8 pixels of the row (read before any store: dst may be src)
//            v26-29 index r,g,b,a*257  v22,v23 output index  v30 k  v31 g
//   gain 1:  v0,v2 pixels  v24,v26 last 8 pixels  v1,v3,v25,v27 ones  v28 alpha index
// floor, general: 43 NEON ops per 8 pixels / 4 = 10.75 cycles. gain 1: 14 ops, 3.5 cycles.
.text
.globl _premul
.p2align 6

.macro FP r, g                          // 4 products x*257 -> 4 rounded u32
  ucvtf  v\r\().4s, v\r\().4s, #16
  fmla   v\r\().4s, v\r\().4s, v30.4s
  fmul   v\r\().4s, v\r\().4s, v\g\().4s
  fcvtnu v\r\().4s, v\r\().4s
.endm
.macro P8_g a, b
  tbl    v2.16b, {v\a\().16b, v\b\().16b}, v26.16b     // r, g, b as u16, a*257 as u16
  tbl    v3.16b, {v\a\().16b, v\b\().16b}, v27.16b
  tbl    v4.16b, {v\a\().16b, v\b\().16b}, v28.16b
  tbl    v5.16b, {v\a\().16b, v\b\().16b}, v29.16b
  umull  v6.4s, v2.4h, v5.4h
  umull2 v7.4s, v2.8h, v5.8h
  umull  v16.4s, v3.4h, v5.4h
  umull2 v17.4s, v3.8h, v5.8h
  umull  v18.4s, v4.4h, v5.4h
  umull2 v19.4s, v4.8h, v5.8h
  FP 6, 31
  FP 7, 31
  FP 16, 31
  FP 17, 31
  FP 18, 31
  FP 19, 31
  uzp1   v6.8h, v6.8h, v7.8h
  uzp1   v16.8h, v16.8h, v17.8h
  uzp1   v18.8h, v18.8h, v19.8h
  uqxtn  v20.8b, v6.8h
  xtn    v21.8b, v5.8h                  // alpha
  uqxtn2 v20.16b, v16.8h
  uqxtn2 v21.16b, v18.8h
  tbl    v\a\().16b, {v20.16b, v21.16b}, v22.16b
  tbl    v\b\().16b, {v20.16b, v21.16b}, v23.16b
.endm
.macro T4_g a, b                        // like P8_g, only the 4 pixels in \b
  tbl    v2.16b, {v\a\().16b, v\b\().16b}, v26.16b
  tbl    v3.16b, {v\a\().16b, v\b\().16b}, v27.16b
  tbl    v4.16b, {v\a\().16b, v\b\().16b}, v28.16b
  tbl    v5.16b, {v\a\().16b, v\b\().16b}, v29.16b
  umull2 v6.4s, v2.8h, v5.8h
  umull2 v16.4s, v3.8h, v5.8h
  umull2 v18.4s, v4.8h, v5.8h
  FP 6, 31
  FP 16, 31
  FP 18, 31
  uzp1   v6.8h, v6.8h, v6.8h
  uzp1   v16.8h, v16.8h, v16.8h
  uzp1   v18.8h, v18.8h, v18.8h
  uqxtn  v20.8b, v6.8h
  xtn    v21.8b, v5.8h
  uqxtn2 v20.16b, v16.8h
  uqxtn2 v21.16b, v18.8h
  tbl    v\b\().16b, {v20.16b, v21.16b}, v23.16b
.endm
.macro P4_g a                           // v26 r|g, v27 b, v28 a*257, v22 output index
  tbl    v2.16b, {v\a\().16b}, v26.16b
  tbl    v3.16b, {v\a\().16b}, v27.16b
  tbl    v5.16b, {v\a\().16b}, v28.16b
  umull  v6.4s, v2.4h, v5.4h
  umull2 v7.4s, v2.8h, v5.8h
  umull  v16.4s, v3.4h, v5.4h
  FP 6, 31
  FP 7, 31
  FP 16, 31
  uzp1   v6.8h, v6.8h, v7.8h
  uzp1   v16.8h, v16.8h, v16.8h
  uqxtn  v6.8b, v6.8h
  uqxtn2 v6.16b, v16.8h
  tbx    v\a\().16b, {v6.16b}, v22.16b
.endm
.macro P2_g                             // v28 alpha index, v1 ones, v29 {g,g,g,1}
  tbl    v6.16b, {v0.16b, v1.16b}, v28.16b
  zip1   v5.16b, v0.16b, v0.16b
  umull  v4.4s, v5.4h, v6.4h
  umull2 v5.4s, v5.8h, v6.8h
  FP 4, 29
  FP 5, 29
  uzp1   v4.8h, v4.8h, v5.8h
  uqxtn  v0.8b, v4.8h
.endm

.macro H2_1 a, t, p, q                  // \a and the ones after it: 4 pixels
  tbl    v\t\().16b, {v\a\().16b, v\p\().16b}, v28.16b
  umull2 v\q\().8h, v\a\().16b, v\t\().16b
  umull  v\t\().8h, v\a\().8b, v\t\().8b
  urshr  v5.8h, v\t\().8h, #8
  urshr  v6.8h, v\q\().8h, #8
  raddhn v\a\().8b, v\t\().8h, v5.8h
  raddhn2 v\a\().16b, v\q\().8h, v6.8h
.endm
.macro P4_1 a
  .if \a == 0
  H2_1 0, 4, 1, 7
  .elseif \a == 2
  H2_1 2, 16, 3, 17
  .elseif \a == 24
  H2_1 24, 4, 25, 7
  .else
  H2_1 26, 16, 27, 17
  .endif
.endm
.macro P8_1 a, b
  P4_1 \a
  P4_1 \b
.endm
.macro T4_1 a, b
  P4_1 \b
.endm
.macro P2_1
  tbl    v6.8b, {v0.16b, v1.16b}, v28.8b
  umull  v4.8h, v0.8b, v6.8b
  urshr  v5.8h, v4.8h, #8
  raddhn v0.8b, v4.8h, v5.8h
.endm

.macro C8_g
  adr    x8, L8
  ldp    q26, q27, [x8]
  ldp    q28, q29, [x8, #32]
  ldp    q22, q23, [x8, #64]
.endm
.macro C4_g
  adr    x8, L4
  ldp    q26, q27, [x8]
  ldp    q28, q22, [x8, #32]
.endm
.macro C2_g
  ldr    q28, L2
  movi   v1.16b, #255
  fmov   v29.4s, #1.0
  ext    v29.16b, v31.16b, v29.16b, #4
.endm
.macro C8_1
  ldr    q28, L1
  movi   v1.16b, #255
  movi   v3.16b, #255
  movi   v25.16b, #255
  movi   v27.16b, #255
.endm
.macro C4_1
  ldr    q28, L1
  movi   v1.16b, #255
.endm
.macro C2_1
  C4_1
.endm

.macro ROWS k, b, t, u                  // pixel registers 0,\b and \t,\u
  cmp    x2, #4
  b.ls   4f
  C8_\k
  subs   x11, x2, #8
  b.hi   8f
  sub    x7, x6, #16
5: ldr   q0, [x1]                       // 5..8: first and last 4 pixels
  ldr    q\b, [x1, x7]
  add    x1, x1, x5
  P8_\k  0, \b
  str    q0, [x0]
  str    q\b, [x0, x7]
  add    x0, x0, x4
  subs   x3, x3, #1
  b.ne   5b
  ret
8: sub   x7, x6, #32
  sub    x8, x2, #1
  and    x8, x8, #4                     // 0: 1..4 pixels after the last full 8, 4: 5..8
  add    x14, x8, #4                    // pixels the tail does
9: add   x12, x1, x7
  add    x13, x0, x7
  ldp    q\t, q\u, [x12]
  mov    x9, x0
  mov    x10, x1
  sub    x11, x2, x14
.p2align 5
0: ldp   q0, q\b, [x10], #32
  P8_\k  0, \b
  stp    q0, q\b, [x9], #32
  subs   x11, x11, #8
  b.hi   0b
  tbz    x14, #3, 7f
  P8_\k  \t, \u
  stp    q\t, q\u, [x13]
  add    x0, x0, x4
  add    x1, x1, x5
  subs   x3, x3, #1
  b.ne   9b
  ret
7: T4_\k \t, \u
  str    q\u, [x13, #16]
  add    x0, x0, x4
  add    x1, x1, x5
  subs   x3, x3, #1
  b.ne   9b
  ret
4: b.ne  3f
  C4_\k
6: ldr   q0, [x1]
  add    x1, x1, x5
  P4_\k  0
  str    q0, [x0]
  add    x0, x0, x4
  subs   x3, x3, #1
  b.ne   6b
  ret
3: cmp   x2, #2
  b.ls   2f
  C4_\k
3: ldr   d0, [x1]
  add    x9, x1, #8
  ld1    {v0.s}[2], [x9]
  add    x1, x1, x5
  P4_\k  0
  add    x9, x0, #8
  str    d0, [x0]
  st1    {v0.s}[2], [x9]
  add    x0, x0, x4
  subs   x3, x3, #1
  b.ne   3b
  ret
2: C2_\k
  b.eq   2f
1: ldr   s0, [x1]
  add    x1, x1, x5
  P2_\k
  str    s0, [x0]
  add    x0, x0, x4
  subs   x3, x3, #1
  b.ne   1b
  ret
2: ldr   d0, [x1]
  add    x1, x1, x5
  P2_\k
  str    d0, [x0]
  add    x0, x0, x4
  subs   x3, x3, #1
  b.ne   2b
  ret
.endm

_premul:
  cbz    x2, Lret
  cbz    x3, Lret
  lsl    x6, x2, #2
  cmp    x4, x6
  ccmp   x5, x6, #0, eq
  b.ne   Lgo
  mul    x2, x2, x3                     // no padding: one long row
  mov    x3, #1
  lsl    x6, x2, #2
Lgo:
  fmov   s1, #1.0
  fcmp   s0, s1
  b.eq   Lone
  dup    v31.4s, v0.s[0]
  mov    w8, #0x0080                    // 1/65535 = 37800080
  movk   w8, #0x3780, lsl #16
  dup    v30.4s, w8
  ROWS g, 1, 24, 25
Lone:
  ROWS 1, 2, 24, 26
Lret:
  ret
.p2align 4
L8: .byte 0,99,4,99,8,99,12,99,16,99,20,99,24,99,28,99
  .byte 1,99,5,99,9,99,13,99,17,99,21,99,25,99,29,99
  .byte 2,99,6,99,10,99,14,99,18,99,22,99,26,99,30,99
  .byte 3,3,7,7,11,11,15,15,19,19,23,23,27,27,31,31
  .byte 0,8,24,16,1,9,25,17,2,10,26,18,3,11,27,19
  .byte 4,12,28,20,5,13,29,21,6,14,30,22,7,15,31,23
L4: .byte 0,99,4,99,8,99,12,99,1,99,5,99,9,99,13,99
  .byte 2,99,6,99,10,99,14,99,99,99,99,99,99,99,99,99
  .byte 3,3,7,7,11,11,15,15,3,3,7,7,11,11,15,15
  .byte 0,4,8,99,1,5,9,99,2,6,10,99,3,7,11,99
L2: .byte 3,99,3,99,3,99,16,99,7,99,7,99,7,99,16,99
L1: .byte 3,3,3,16,7,7,7,16,11,11,11,16,15,15,15,16
