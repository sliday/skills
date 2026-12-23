// The pixel maths. Three leaf kernels, no calls, no stack, NEON only (runs on any Apple Silicon Mac).
//
// Phases are 16-bit: 65536 = one full turn, so wrap-around is the integer overflow and costs nothing.
// sin(p) is a parabola: q = |p| ^ 0x7fff, sin = (2*p*q) >> 16, range -8192..8192. Three instructions, 8 lanes.
//
// colour phase of a pixel = X[x] + Y[y] + D[x+y] + 2*sin(dist(pixel, moving centre) - t)
// X, Y, D are one-dimensional waves, so a frame computes them once (wave) and a pixel only adds them.

.text
// wave(x0 i16 *out, w1 phase, w2 step, x3 n)   n is a multiple of 8, n >= 8
// out[i] = 2*sin(phase + i*step); phase and step are 32-bit turns (2^32 = one turn)
.globl _wave
.p2align 6
_wave:
  adrp x9, iota@PAGE
  add  x9, x9, iota@PAGEOFF
  ldp  q0, q1, [x9]               // 0 1 2 3 | 4 5 6 7
  dup  v2.4s, w1
  dup  v3.4s, w2
  mla  v2.4s, v0.4s, v3.4s        // phases of lanes 0-3
  dup  v4.4s, w1
  mla  v4.4s, v1.4s, v3.4s        // lanes 4-7
  shl  v3.4s, v3.4s, #3           // step of 8 elements
  mvni v5.8h, #0x80, lsl #8       // 0x7fff
1: uzp2 v6.8h, v2.8h, v4.8h       // top 16 bits of each phase
  add  v2.4s, v2.4s, v3.4s
  add  v4.4s, v4.4s, v3.4s
  abs  v7.8h, v6.8h
  eor  v7.16b, v7.16b, v5.16b
  sqdmulh v6.8h, v6.8h, v7.8h
  add  v6.8h, v6.8h, v6.8h
  str  q6, [x0], #16
  subs x3, x3, #8
  b.gt 1b
  ret

// dist2(x0 f32 *out, s0 centre, s1 scale, x1 n)   n is a multiple of 8, n >= 8
// out[i] = (i*scale - centre)^2
.globl _dist2
.p2align 6
_dist2:
  adrp x9, iota@PAGE
  add  x9, x9, iota@PAGEOFF
  ldp  q2, q3, [x9]
  movi v4.4s, #8
  dup  v0.4s, v0.s[0]
1: scvtf v5.4s, v2.4s
  scvtf v6.4s, v3.4s
  add  v2.4s, v2.4s, v4.4s
  add  v3.4s, v3.4s, v4.4s
  fmul v5.4s, v5.4s, v1.s[0]
  fmul v6.4s, v6.4s, v1.s[0]
  fsub v5.4s, v5.4s, v0.4s
  fsub v6.4s, v6.4s, v0.4s
  fmul v5.4s, v5.4s, v5.4s
  fmul v6.4s, v6.4s, v6.4s
  stp  q5, q6, [x0], #32
  subs x1, x1, #8
  b.gt 1b
  ret

// row(x0 u32 *px, x1 i16 *X, x2 i16 *D, x3 f32 *dx2, s0 dy2, w4 ybase, w5 t, x6 n)   n is a multiple of 16, n >= 16
// 16 BGRA pixels per turn.
//   v0 dy2   v1 ybase   v2 t   v3 0x7fff   v4 green offset   v5 red offset   v6 0x80   v7 alpha ff
//   v16-v19 radius, then v16,v17 phase   v20-v23 scratch   v24,v25,v26,v27 = B G R A
.equ OFF_G, 0x1600                // how far green and red trail blue, in 1/65536 turn
.equ OFF_R, 0x4a00
.globl _row
.p2align 6
_row:
  dup  v0.4s, v0.s[0]
  dup  v1.8h, w4
  dup  v2.8h, w5
  mvni v3.8h, #0x80, lsl #8
  movi v4.8h, #OFF_G >> 8, lsl #8
  movi v5.8h, #OFF_R >> 8, lsl #8
  movi v6.16b, #0x80
  movi v27.16b, #0xff
1: ldp  q16, q17, [x3], #32
  ldp  q18, q19, [x3], #32
  fadd v16.4s, v16.4s, v0.4s
  fadd v17.4s, v17.4s, v0.4s
  fadd v18.4s, v18.4s, v0.4s
  fadd v19.4s, v19.4s, v0.4s
  fsqrt v16.4s, v16.4s
  fsqrt v17.4s, v17.4s
  fsqrt v18.4s, v18.4s
  fsqrt v19.4s, v19.4s
  fcvtzs v16.4s, v16.4s
  fcvtzs v17.4s, v17.4s
  fcvtzs v18.4s, v18.4s
  fcvtzs v19.4s, v19.4s
  uzp1 v16.8h, v16.8h, v17.8h     // low halves = radius modulo one turn
  uzp1 v17.8h, v18.8h, v19.8h
  ldp  q18, q19, [x1], #32
  ldp  q20, q21, [x2], #32
  sub  v16.8h, v16.8h, v2.8h
  sub  v17.8h, v17.8h, v2.8h
  add  v18.8h, v18.8h, v20.8h     // X + D
  add  v19.8h, v19.8h, v21.8h
  abs  v22.8h, v16.8h
  abs  v23.8h, v17.8h
  add  v18.8h, v18.8h, v1.8h      // + Y
  add  v19.8h, v19.8h, v1.8h
  eor  v22.16b, v22.16b, v3.16b
  eor  v23.16b, v23.16b, v3.16b
  sqdmulh v16.8h, v16.8h, v22.8h  // ring wave
  sqdmulh v17.8h, v17.8h, v23.8h
  add  v16.8h, v16.8h, v16.8h
  add  v17.8h, v17.8h, v17.8h
  add  v16.8h, v16.8h, v18.8h     // colour phase, 16 lanes in v16 v17
  add  v17.8h, v17.8h, v19.8h

  abs  v22.8h, v16.8h             // blue
  abs  v23.8h, v17.8h
  eor  v22.16b, v22.16b, v3.16b
  eor  v23.16b, v23.16b, v3.16b
  sqdmulh v22.8h, v16.8h, v22.8h
  sqdmulh v23.8h, v17.8h, v23.8h
  add  v18.8h, v16.8h, v4.8h      // green phase
  add  v19.8h, v17.8h, v4.8h
  sqrshrn  v24.8b, v22.8h, #6
  sqrshrn2 v24.16b, v23.8h, #6
  add  v16.8h, v16.8h, v5.8h      // red phase
  add  v17.8h, v17.8h, v5.8h

  abs  v20.8h, v18.8h             // green and red side by side
  abs  v21.8h, v19.8h
  abs  v22.8h, v16.8h
  abs  v23.8h, v17.8h
  eor  v20.16b, v20.16b, v3.16b
  eor  v21.16b, v21.16b, v3.16b
  eor  v22.16b, v22.16b, v3.16b
  eor  v23.16b, v23.16b, v3.16b
  sqdmulh v20.8h, v18.8h, v20.8h
  sqdmulh v21.8h, v19.8h, v21.8h
  sqdmulh v22.8h, v16.8h, v22.8h
  sqdmulh v23.8h, v17.8h, v23.8h
  sqrshrn  v25.8b, v20.8h, #6
  sqrshrn  v26.8b, v22.8h, #6
  sqrshrn2 v25.16b, v21.8h, #6
  sqrshrn2 v26.16b, v23.8h, #6
  eor  v24.16b, v24.16b, v6.16b   // signed -128..127 to 0..255
  eor  v25.16b, v25.16b, v6.16b
  eor  v26.16b, v26.16b, v6.16b
  st4  {v24.16b-v27.16b}, [x0], #64
  subs x6, x6, #16
  b.gt 1b
  ret

.const
.p2align 5
iota: .long 0, 1, 2, 3, 4, 5, 6, 7
