// The NEON rival: udot against ones adds 4 bytes per lane and never widens. 128 bytes a turn, 8 sums.
// Its byte tail is plain, this file is about large sizes. Short ones: the masked tail in references/idioms.md
.text
.globl _sum8
.p2align 6
_sum8:
 movi v31.16b, #1
.irp r, 0, 1, 2, 3, 4, 5, 6, 7
 movi v\r\().2d, #0
.endr
 mov x3, #0
 subs x2, x1, #128
 b.lo 2f
1: ldp q16, q17, [x0]
 ldp q18, q19, [x0, #32]
 ldp q20, q21, [x0, #64]
 ldp q22, q23, [x0, #96]
 add x0, x0, #128
 udot v0.4s, v16.16b, v31.16b
 udot v1.4s, v17.16b, v31.16b
 udot v2.4s, v18.16b, v31.16b
 udot v3.4s, v19.16b, v31.16b
 udot v4.4s, v20.16b, v31.16b
 udot v5.4s, v21.16b, v31.16b
 udot v6.4s, v22.16b, v31.16b
 udot v7.4s, v23.16b, v31.16b
 subs x2, x2, #128
 b.hs 1b
2: add x2, x2, #128
 cbz x2, 4f
3: ldrb w4, [x0], #1
 add x3, x3, x4
 subs x2, x2, #1
 b.ne 3b
4: uaddlp v0.2d, v0.4s
.irp r, 1, 2, 3, 4, 5, 6, 7
 uadalp v0.2d, v\r\().4s
.endr
 addp d0, v0.2d
 fmov x0, d0
 add x0, x0, x3
 ret
