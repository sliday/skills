// u32 prefix(u32 *d, const u32 *s, u64 n): d[i] = s[0] + ... + s[i], returns the total. d == s is allowed
//   x0 d, x1 s, x2 n -> w0
// state: one 32-bit carry in 4 lanes (v30). Sums inside 16 values need no carry, so the chain is add + dup = 4 cycles per 16
// floor: 26 NEON ops per 16 values / 4 = 6.5 cycles
// tail: the last 16 values again, overlapping. Their sums start at a wrong place by one constant: carry - (own sum where the
//   loop stopped). One tbl reads that own sum, so the tail has no branch on its length. Loaded before the loop: d may be s
//   x5 end of s, x6 end of d, x7 n & 15, x9 table, v29 tbl index 0 0 1 1 over pairs
.macro SUM8 a, b, t, u           // running sums inside each vector, then b gets the last of a
 shl v\t\().2d, v\a\().2d, #32
 shl v\u\().2d, v\b\().2d, #32
 add v\a\().4s, v\a\().4s, v\t\().4s   // a ab c cd
 add v\b\().4s, v\b\().4s, v\u\().4s
 tbl v\t\().16b, {v\a\().16b}, v29.16b // 0 0 ab ab
 tbl v\u\().16b, {v\b\().16b}, v29.16b
 add v\a\().4s, v\a\().4s, v\t\().4s   // a ab abc abcd
 add v\b\().4s, v\b\().4s, v\u\().4s
 dup v\t\().4s, v\a\().s[3]
 add v\b\().4s, v\b\().4s, v\t\().4s
.endm
.text
.globl _prefix
.p2align 6
_prefix:
 adr x9, L_lo
 add x5, x1, x2, lsl #2
 add x6, x0, x2, lsl #2
 ldr q29, [x9], #16
 cmp x2, #16
 b.hs 5f                         // small sizes fall through: each taken branch costs them a cycle
 add x9, x9, x2, lsl #2
 tbz x2, #3, 6f
 ldp q0, q1, [x1]                // 8 to 15: the first 8 and the last 8
 ldp q2, q3, [x5, #-32]
 SUM8 0, 1, 4, 5
 SUM8 2, 3, 6, 7
 ld1r {v4.4s}, [x9]
 dup v5.4s, v1.s[3]
 tbl v4.16b, {v2.16b, v3.16b}, v4.16b
 sub v5.4s, v5.4s, v4.4s
 add v2.4s, v2.4s, v5.4s
 add v3.4s, v3.4s, v5.4s
 stp q0, q1, [x0]
 stp q2, q3, [x6, #-32]
 mov w0, v3.s[3]
 ret
6: tbz x2, #2, 7f
 ldr q0, [x1]                    // 4 to 7
 ldr q2, [x5, #-16]
 add x9, x9, #32
 shl v4.2d, v0.2d, #32
 shl v6.2d, v2.2d, #32
 add v0.4s, v0.4s, v4.4s
 add v2.4s, v2.4s, v6.4s
 tbl v4.16b, {v0.16b}, v29.16b
 tbl v6.16b, {v2.16b}, v29.16b
 add v0.4s, v0.4s, v4.4s
 add v2.4s, v2.4s, v6.4s
 ld1r {v4.4s}, [x9]
 dup v5.4s, v0.s[3]
 tbl v4.16b, {v2.16b}, v4.16b
 sub v5.4s, v5.4s, v4.4s
 add v2.4s, v2.4s, v5.4s
 str q0, [x0]
 str q2, [x6, #-16]
 mov w0, v2.s[3]
 ret
7: cbz x2, 8f
 lsr x7, x2, #1                  // 1 to 3: values 0, n/2, n-1. Equal places get equal sums
 ldr w3, [x1]
 ldr w4, [x1, x7, lsl #2]
 ldr w5, [x5, #-4]
 cmp x2, #2
 csel w4, w4, wzr, hs
 csel w5, w5, wzr, hi
 add w4, w3, w4
 add w5, w4, w5
 str w3, [x0]
 str w4, [x0, x7, lsl #2]
 str w5, [x6, #-4]
 mov w0, w5
 ret
8: mov w0, #0
 ret
5: and x7, x2, #15
 ldp q16, q17, [x5, #-64]
 ldp q18, q19, [x5, #-32]
 movi v30.2d, #0
 lsr x2, x2, #4
1: ldp q0, q1, [x1]
 ldp q2, q3, [x1, #32]
 add x1, x1, #64
 SUM8 0, 1, 4, 5
 SUM8 2, 3, 6, 7
 dup v5.4s, v1.s[3]              // sum of the first 8
 add v0.4s, v0.4s, v30.4s
 add v1.4s, v1.4s, v30.4s
 add v5.4s, v5.4s, v30.4s
 add v2.4s, v2.4s, v5.4s
 add v3.4s, v3.4s, v5.4s
 stp q0, q1, [x0]
 stp q2, q3, [x0, #32]
 add x0, x0, #64
 dup v30.4s, v3.s[3]
 subs x2, x2, #1
 b.ne 1b
 cbz x7, 4f
 SUM8 16, 17, 4, 5
 SUM8 18, 19, 6, 7
 add x9, x9, x7, lsl #2
 dup v5.4s, v17.s[3]
 add v18.4s, v18.4s, v5.4s
 add v19.4s, v19.4s, v5.4s
 ld1r {v4.4s}, [x9]
 tbl v4.16b, {v16.16b, v17.16b, v18.16b, v19.16b}, v4.16b
 sub v30.4s, v30.4s, v4.4s
 add v16.4s, v16.4s, v30.4s
 add v17.4s, v17.4s, v30.4s
 add v18.4s, v18.4s, v30.4s
 add v19.4s, v19.4s, v30.4s
 stp q16, q17, [x6, #-64]
 stp q18, q19, [x6, #-32]
 mov w0, v19.s[3]
 ret
4: fmov w0, s30
 ret
.p2align 4
L_lo: .quad -1, 0x0706050407060504
 .irp k, 15, 14, 13, 12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0
 .long 0x03020100 + \k * 0x04040404
 .endr
