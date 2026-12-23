// u64 argmin(const f32 *a, u64 n): first index of the smallest value. NaN never wins; 0 when nothing is below +inf. n < 2^32
//   x0 a, x1 n -> x0
// state: smallest value so far + the 1 KB block it came from. The index is looked up once, at the end, in that block
// the one instruction: fmin, 8 lanes sets deep (latency 2 x 4 per cycle). fmin hands a NaN on, so one test per block finds it
// x2 cursor, x3 best block, x4 end, x9 128-byte chunks left, x10 chunks in this block, x11 block start, s30 smallest
// floor: 8 loads per 32 floats at 3 per cycle = 2.67 cycles
.text
.globl _argmin
.p2align 6
_argmin:
 cmp x1, #4
 b.lo 7f
 add x4, x0, x1, lsl #2
 movi v30.4s, #0xff
 shl v30.4s, v30.4s, #23         // +inf without a trip through w5
 cmp x1, #32
 b.lo 10f
 cmp x1, #64
 b.ls 13f
 mov x3, x0
 mov x2, x0
 lsr x9, x1, #5
 and x1, x1, #31
1: mov w10, #8                     // 1 KB: a short block makes the last lookup short
 cmp x9, #8
 csel x10, x9, x10, lo
 sub x9, x9, x10
 mov x11, x2
 ldp q0, q1, [x2]
 ldp q2, q3, [x2, #32]
 ldp q4, q5, [x2, #64]
 ldp q6, q7, [x2, #96]
 add x2, x2, #128
 subs x10, x10, #1
 b.eq 3f
2: ldp q16, q17, [x2]
 ldp q18, q19, [x2, #32]
 ldp q20, q21, [x2, #64]
 ldp q22, q23, [x2, #96]
 add x2, x2, #128
 fmin v0.4s, v0.4s, v16.4s
 fmin v1.4s, v1.4s, v17.4s
 fmin v2.4s, v2.4s, v18.4s
 fmin v3.4s, v3.4s, v19.4s
 fmin v4.4s, v4.4s, v20.4s
 fmin v5.4s, v5.4s, v21.4s
 fmin v6.4s, v6.4s, v22.4s
 fmin v7.4s, v7.4s, v23.4s
 subs x10, x10, #1
 b.ne 2b
3: fmin v0.4s, v0.4s, v1.4s
 fmin v2.4s, v2.4s, v3.4s
 fmin v4.4s, v4.4s, v5.4s
 fmin v6.4s, v6.4s, v7.4s
 fmin v0.4s, v0.4s, v2.4s
 fmin v4.4s, v4.4s, v6.4s
 fmin v0.4s, v0.4s, v4.4s
 fminv s0, v0.4s
 fcmp s0, s30
 fcsel s30, s0, s30, mi          // runs as one op with the fcmp
 csel x3, x11, x3, mi
 b.vs 8f                         // a NaN in this block
 cbnz x9, 1b
 sub x2, x4, #128                // rest: the last 32 again. Values seen before cannot be strictly smaller
 mov x9, #1
 cmp x1, #0
 mov x1, #0
 b.ne 1b
 dup v30.4s, v30.s[0]
4: ldp q0, q1, [x3]
 ldp q2, q3, [x3, #32]
 add x3, x3, #64
 fcmeq v0.4s, v0.4s, v30.4s
 fcmeq v1.4s, v1.4s, v30.4s
 fcmeq v2.4s, v2.4s, v30.4s
 fcmeq v3.4s, v3.4s, v30.4s
 uzp1 v0.8h, v0.8h, v1.8h
 uzp1 v2.8h, v2.8h, v3.8h
 uzp1 v0.16b, v0.16b, v2.16b
 shrn v0.8b, v0.8h, #4           // 4 bits per float
 fmov x5, d0
 cbz x5, 4b
 rbit x5, x5
 clz x5, x5
 sub x3, x3, x0
 lsr x0, x3, #2
 sub x0, x0, #16
 add x0, x0, x5, lsr #2
 ret
8: sub x1, x4, x0                // NaN somewhere: the careful loop over all of it
 lsr x1, x1, #2
// careful loop: value and index side by side, NaN compares false
5: subs x5, x1, #4
 adr x6, L_idx
 ldr q2, [x6]
 movi v3.4s, #4
 movi v0.4s, #0xff
 shl v0.4s, v0.4s, #23
 movi v1.2d, #0
 dup v6.4s, w5
 add v6.4s, v6.4s, v2.4s
 b.eq 9f
6: ldr q4, [x0], #16
 fcmgt v5.4s, v0.4s, v4.4s
 bit v0.16b, v4.16b, v5.16b
 bit v1.16b, v2.16b, v5.16b
 add v2.4s, v2.4s, v3.4s
 subs x5, x5, #4
 b.hi 6b
9: ldur q4, [x4, #-16]           // the last 4, overlapping
 fcmgt v5.4s, v0.4s, v4.4s
 bit v0.16b, v4.16b, v5.16b
 bit v1.16b, v6.16b, v5.16b
 fminv s4, v0.4s
 dup v4.4s, v4.s[0]
 fcmeq v0.4s, v0.4s, v4.4s
 orn v1.16b, v1.16b, v0.16b      // lanes that lost: all ones
 uminv s0, v1.4s
 fmov w0, s0
 ret
// 4 to 64 floats: the first half and the last half overlap, so four straight classes and no loop
// fminnm against +inf first: every NaN, signalling ones too, becomes +inf. Then the place of the first equal lane
10: cmp x1, #16
 b.hi 12f
 cmp x1, #8
 b.lo 11f
 ldp q0, q1, [x0]                // 8 to 16: lanes 0 to 7 are values 0 to 7, lanes 8 to 15 the last 8
 ldp q2, q3, [x4, #-32]
 fminnm v0.4s, v0.4s, v30.4s
 fminnm v1.4s, v1.4s, v30.4s
 fminnm v2.4s, v2.4s, v30.4s
 fminnm v3.4s, v3.4s, v30.4s
 fminnm v4.4s, v0.4s, v1.4s
 fminnm v5.4s, v2.4s, v3.4s
 fminnm v4.4s, v4.4s, v5.4s
 fminnmv s4, v4.4s
 dup v5.4s, v4.s[0]
 fcmeq v0.4s, v0.4s, v5.4s
 fcmeq v1.4s, v1.4s, v5.4s
 fcmeq v2.4s, v2.4s, v5.4s
 fcmeq v3.4s, v3.4s, v5.4s
 uzp1 v0.8h, v0.8h, v1.8h
 uzp1 v2.8h, v2.8h, v3.8h
 uzp1 v0.16b, v0.16b, v2.16b
 shrn v0.8b, v0.8h, #4           // 4 bits per float
 fmov x5, d0
 rbit x5, x5
 clz x5, x5
 lsr x5, x5, #2
 sub x6, x1, #16
 add x6, x6, x5
 cmp x5, #8
 csel x0, x5, x6, lo
 fcmp s4, s30
 csel x0, x0, xzr, mi            // nothing below +inf: 0
 ret
11: ldr q0, [x0]                 // 4 to 7
 ldur q1, [x4, #-16]
 fminnm v0.4s, v0.4s, v30.4s
 fminnm v1.4s, v1.4s, v30.4s
 fminnm v4.4s, v0.4s, v1.4s
 fminnmv s4, v4.4s
 dup v5.4s, v4.s[0]
 fcmeq v0.4s, v0.4s, v5.4s
 fcmeq v1.4s, v1.4s, v5.4s
 uzp1 v0.8h, v0.8h, v1.8h
 xtn v0.8b, v0.8h                // 8 bits per float
 fmov x5, d0
 rbit x5, x5
 clz x5, x5
 lsr x5, x5, #3
 sub x6, x1, #8
 add x6, x6, x5
 cmp x5, #4
 csel x0, x5, x6, lo
 fcmp s4, s30
 csel x0, x0, xzr, mi
 ret
12: ldp q0, q1, [x0]             // 17 to 31
 ldp q2, q3, [x0, #32]
 ldp q16, q17, [x4, #-64]
 ldp q18, q19, [x4, #-32]
 fminnm v0.4s, v0.4s, v30.4s
 fminnm v1.4s, v1.4s, v30.4s
 fminnm v2.4s, v2.4s, v30.4s
 fminnm v3.4s, v3.4s, v30.4s
 fminnm v16.4s, v16.4s, v30.4s
 fminnm v17.4s, v17.4s, v30.4s
 fminnm v18.4s, v18.4s, v30.4s
 fminnm v19.4s, v19.4s, v30.4s
 fminnm v4.4s, v0.4s, v1.4s
 fminnm v5.4s, v2.4s, v3.4s
 fminnm v6.4s, v16.4s, v17.4s
 fminnm v7.4s, v18.4s, v19.4s
 fminnm v4.4s, v4.4s, v5.4s
 fminnm v6.4s, v6.4s, v7.4s
 fminnm v4.4s, v4.4s, v6.4s
 fminnmv s4, v4.4s
 dup v5.4s, v4.s[0]
 fcmeq v0.4s, v0.4s, v5.4s
 fcmeq v1.4s, v1.4s, v5.4s
 fcmeq v2.4s, v2.4s, v5.4s
 fcmeq v3.4s, v3.4s, v5.4s
 fcmeq v16.4s, v16.4s, v5.4s
 fcmeq v17.4s, v17.4s, v5.4s
 fcmeq v18.4s, v18.4s, v5.4s
 fcmeq v19.4s, v19.4s, v5.4s
 uzp1 v0.8h, v0.8h, v1.8h
 uzp1 v2.8h, v2.8h, v3.8h
 uzp1 v16.8h, v16.8h, v17.8h
 uzp1 v18.8h, v18.8h, v19.8h
 uzp1 v0.16b, v0.16b, v2.16b
 uzp1 v16.16b, v16.16b, v18.16b
 shrn v0.8b, v0.8h, #4
 shrn v16.8b, v16.8h, #4
 fmov x5, d0
 fmov x6, d16
 rbit x7, x5
 rbit x6, x6
 clz x7, x7
 clz x6, x6
 sub x1, x1, #16
 lsr x7, x7, #2
 add x6, x1, x6, lsr #2
 cmp x5, #0
 csel x0, x7, x6, ne
 fcmp s4, s30
 csel x0, x0, xzr, mi
 ret
13: ldp q0, q1, [x0]             // 32 to 64: one bit per float, first 32 and last 32 side by side
 ldp q2, q3, [x0, #32]
 ldp q16, q17, [x0, #64]
 ldp q18, q19, [x0, #96]
 ldp q20, q21, [x4, #-128]
 ldp q22, q23, [x4, #-96]
 ldp q24, q25, [x4, #-64]
 ldp q26, q27, [x4, #-32]
 .irp r, 0, 1, 2, 3, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27
 fminnm v\r\().4s, v\r\().4s, v30.4s
 .endr
 fminnm v4.4s, v0.4s, v1.4s
 fminnm v5.4s, v2.4s, v3.4s
 fminnm v6.4s, v16.4s, v17.4s
 fminnm v7.4s, v18.4s, v19.4s
 fminnm v28.4s, v20.4s, v21.4s
 fminnm v29.4s, v22.4s, v23.4s
 fminnm v31.4s, v24.4s, v25.4s
 fminnm v4.4s, v4.4s, v26.4s
 fminnm v5.4s, v5.4s, v27.4s
 fminnm v4.4s, v4.4s, v5.4s
 fminnm v6.4s, v6.4s, v7.4s
 fminnm v28.4s, v28.4s, v29.4s
 fminnm v4.4s, v4.4s, v31.4s
 fminnm v6.4s, v6.4s, v28.4s
 fminnm v4.4s, v4.4s, v6.4s
 fminnmv s4, v4.4s
 dup v5.4s, v4.s[0]
 adr x6, L_bit
 ldr q6, [x6]
 .irp r, 0, 1, 2, 3, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27
 fcmeq v\r\().4s, v\r\().4s, v5.4s
 .endr
 uzp1 v0.8h, v0.8h, v1.8h
 uzp1 v2.8h, v2.8h, v3.8h
 uzp1 v16.8h, v16.8h, v17.8h
 uzp1 v18.8h, v18.8h, v19.8h
 uzp1 v20.8h, v20.8h, v21.8h
 uzp1 v22.8h, v22.8h, v23.8h
 uzp1 v24.8h, v24.8h, v25.8h
 uzp1 v26.8h, v26.8h, v27.8h
 uzp1 v0.16b, v0.16b, v2.16b
 uzp1 v16.16b, v16.16b, v18.16b
 uzp1 v20.16b, v20.16b, v22.16b
 uzp1 v24.16b, v24.16b, v26.16b
 .irp r, 0, 16, 20, 24
 and v\r\().16b, v\r\().16b, v6.16b
 .endr
 addp v0.16b, v0.16b, v16.16b
 addp v20.16b, v20.16b, v24.16b
 addp v0.16b, v0.16b, v20.16b
 addp v0.16b, v0.16b, v0.16b
 fmov x5, d0
 rbit x5, x5
 clz x5, x5
 sub x6, x1, #64
 add x6, x6, x5
 cmp x5, #32
 csel x0, x5, x6, lo
 fcmp s4, s30
 csel x0, x0, xzr, mi
 ret
7: cmp x1, #2                      // 0 to 3 floats: no loop. One value alone is always index 0
 b.hs 1f
 mov x0, #0
 ret
1: movi v30.4s, #0xff
 shl v30.4s, v30.4s, #23
 ldr s0, [x0]
 sub x1, x1, #1
 ldr s1, [x0, #4]
 ldr s2, [x0, x1, lsl #2]        // n = 2 reads value 1 twice, the second can not be smaller
 fcmp s0, s30
 fcsel s30, s0, s30, mi          // NaN becomes +inf
 fcmp s1, s30
 fcsel s30, s1, s30, mi
 cset x3, mi
 fcmp s2, s30
 csel x0, x1, x3, mi
 ret
.p2align 4
L_idx: .long 0, 1, 2, 3
L_bit: .quad 0x8040201008040201, 0x8040201008040201
