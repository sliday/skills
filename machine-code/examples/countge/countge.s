// u64 countge(const u8 *s, u64 n, u32 k): how many bytes are >= k
//   x0 s, x1 n, w2 k -> x0.   x10 total, x11 64-byte blocks left, x12 blocks until flush
//   v1 = k in 16 lanes, v4-v7 byte counters (a compare mask is -1, so sub counts up)
// floor: 8 SIMD ops per 64 bytes / 4 pipes = 2 cycles. Log: references/worked-log.md
.text
.globl _countge
.p2align 6
_countge:
 mov x10, #0
 dup v1.16b, w2
 lsr x11, x1, #6
 and x1, x1, #63
 cbz x11, 6f
1: mov w12, #255
 cmp x11, x12
 csel x12, x11, x12, lo
 sub x11, x11, x12
 movi v4.2d, #0
 movi v5.2d, #0
 movi v6.2d, #0
 movi v7.2d, #0
2: ldp q16, q17, [x0]
 ldp q18, q19, [x0, #32]
 add x0, x0, #64
 cmhs v16.16b, v16.16b, v1.16b
 cmhs v17.16b, v17.16b, v1.16b
 cmhs v18.16b, v18.16b, v1.16b
 cmhs v19.16b, v19.16b, v1.16b
 sub v4.16b, v4.16b, v16.16b
 sub v5.16b, v5.16b, v17.16b
 sub v6.16b, v6.16b, v18.16b
 sub v7.16b, v7.16b, v19.16b
 subs x12, x12, #1
 b.ne 2b
 uaddlp v4.8h, v4.16b
 uadalp v4.8h, v5.16b
 uadalp v4.8h, v6.16b
 uadalp v4.8h, v7.16b
 uaddlv s4, v4.8h
 fmov w9, s4
 add x10, x10, x9
 cbnz x11, 1b
6: cbz x1, 9f
// 1 to 63 bytes left: one 64-byte load, lanes past the end masked. No branch on the size, so a mix costs no miss
 adr x14, L_mask
 and x13, x0, #0xfff
 cmp x13, #0xfc0
 b.hi 5f
 add x14, x14, #64
 sub x14, x14, x1            // first x1 lanes on
7: ldp q16, q17, [x0]
 ldp q18, q19, [x0, #32]
 ldp q20, q21, [x14]
 ldp q22, q23, [x14, #32]
 cmhs v16.16b, v16.16b, v1.16b
 cmhs v17.16b, v17.16b, v1.16b
 cmhs v18.16b, v18.16b, v1.16b
 cmhs v19.16b, v19.16b, v1.16b
 and v16.16b, v16.16b, v20.16b
 and v17.16b, v17.16b, v21.16b
 and v18.16b, v18.16b, v22.16b
 and v19.16b, v19.16b, v23.16b
 add v16.16b, v16.16b, v17.16b
 add v18.16b, v18.16b, v19.16b
 add v16.16b, v16.16b, v18.16b
 addv b16, v16.16b           // 0 to -63 fits a signed byte
 smov x9, v16.b[0]
 sub x10, x10, x9
9: mov x0, x10
 ret
5: add x0, x0, x1            // near the page end: read backward from the last byte, that page is ours
 sub x0, x0, #64
 add x14, x14, x1            // last x1 lanes on
 add x14, x14, #64
 b 7b
.p2align 6
L_mask: .quad -1, -1, -1, -1, -1, -1, -1, -1     // not .fill: it keeps 4 bytes of the value
 .quad 0, 0, 0, 0, 0, 0, 0, 0
 .quad -1, -1, -1, -1, -1, -1, -1, -1
