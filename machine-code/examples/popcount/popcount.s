// uint64_t popcount(const uint64_t *p, size_t n)      set bits in n 64-bit words
//   x0 p, x1 n -> x0. Leaf, no stack. Clobbers x0-x5, x9-x12, v0-v7, v16-v23, v31, flags.
//   May read up to 120 bytes outside the words, always inside a 16 KB page that holds one of them.
//
// Floor: 16 bytes need cnt + udot = 2 of the 4 NEON slots: 4 cycles per 128 bytes. clang -O3 needs 4 ops per 16 bytes
// (a fresh zero and a uadalp for each udot), because it does not see that 32-bit sums are wide enough for 1 GB.
// A lane of udot grows by at most 32 per turn. 2^23 turns: lane < 2^28, the sum of 8 lanes < 2^31. Then move on to x12.
// Carry-save adders (Harley-Seal) lose here: 3 ops per vector against 2.
// Tail: 0 to 15 words, one 128-byte load under a mask that slides over L_mask. No branch on the size.
// Price: 1 to 8 words cost the same 8 cycles as 16, where clang takes 4 to 7.
//   x2 turns left, x3 turns now, x10 end, x9 mask, x12 total
.section __TEXT,__text,regular,pure_instructions
.globl _popcount
.p2align 7
_popcount:
    cbz     x1, L_zero              // p may be NULL
    adr     x9, L_mask
    add     x10, x0, x1, lsl #3
    mov     x12, #0
    lsr     x2, x1, #4
    cmp     x1, #16
    b.ls    L_small
    movi    v31.16b, #1
L_outer:
    mov     w3, #0x800000
    cmp     x2, x3
    csel    x3, x2, x3, lo
    sub     x2, x2, x3
    .irp r, 0, 1, 2, 3, 4, 5, 6, 7
    movi    v\r\().2d, #0
    .endr
L_loop:
    ldp     q16, q17, [x0]
    ldp     q18, q19, [x0, #32]
    ldp     q20, q21, [x0, #64]
    ldp     q22, q23, [x0, #96]
    .irp r, 16, 17, 18, 19, 20, 21, 22, 23
    cnt     v\r\().16b, v\r\().16b
    .endr
    udot    v0.4s, v16.16b, v31.16b
    udot    v1.4s, v17.16b, v31.16b
    udot    v2.4s, v18.16b, v31.16b
    udot    v3.4s, v19.16b, v31.16b
    udot    v4.4s, v20.16b, v31.16b
    udot    v5.4s, v21.16b, v31.16b
    udot    v6.4s, v22.16b, v31.16b
    udot    v7.4s, v23.16b, v31.16b
    add     x0, x0, #128
    subs    x3, x3, #1
    b.ne    L_loop
    add     v0.4s, v0.4s, v1.4s
    add     v2.4s, v2.4s, v3.4s
    add     v4.4s, v4.4s, v5.4s
    add     v6.4s, v6.4s, v7.4s
    add     v0.4s, v0.4s, v2.4s
    add     v4.4s, v4.4s, v6.4s
    add     v0.4s, v0.4s, v4.4s
    uaddlv  d0, v0.4s
    fmov    x4, d0
    add     x12, x12, x4
    cbnz    x2, L_outer
    and     x5, x1, #15             // the last 128 bytes, of which the last x5 words are new
    sub     x0, x10, #128
    add     x9, x9, x5, lsl #3
L_tail:
    ldp     q16, q17, [x0]
    ldp     q18, q19, [x0, #32]
    ldp     q20, q21, [x0, #64]
    ldp     q22, q23, [x0, #96]
    ldp     q0, q1, [x9]
    ldp     q2, q3, [x9, #32]
    ldp     q4, q5, [x9, #64]
    ldp     q6, q7, [x9, #96]
    and     v0.16b, v0.16b, v16.16b
    and     v1.16b, v1.16b, v17.16b
    and     v2.16b, v2.16b, v18.16b
    and     v3.16b, v3.16b, v19.16b
    and     v4.16b, v4.16b, v20.16b
    and     v5.16b, v5.16b, v21.16b
    and     v6.16b, v6.16b, v22.16b
    and     v7.16b, v7.16b, v23.16b
    .irp r, 0, 1, 2, 3, 4, 5, 6, 7
    cnt     v\r\().16b, v\r\().16b
    .endr
    add     v0.16b, v0.16b, v1.16b  // bytes: at most 8 x 8 = 64
    add     v2.16b, v2.16b, v3.16b
    add     v4.16b, v4.16b, v5.16b
    add     v6.16b, v6.16b, v7.16b
    add     v0.16b, v0.16b, v2.16b
    add     v4.16b, v4.16b, v6.16b
    add     v0.16b, v0.16b, v4.16b
    uaddlv  h0, v0.16b
    fmov    w0, s0
    add     x0, x0, x12
    ret
L_small:                            // 1 to 16 words
    add     x3, x0, #127
    eor     x3, x3, x0
    tbnz    x3, #14, L_page         // 128 bytes from p would enter the next 16 KB page
    add     x9, x9, #256
    sub     x9, x9, x1, lsl #3      // keep the first n words
    b       L_tail
L_page:                             // the 128 bytes that end at the last word
    sub     x0, x10, #128
    add     x9, x9, x1, lsl #3      // keep the last n
    b       L_tail
L_zero:
    mov     x0, #0
    ret
.p2align 4
L_mask:                             // 16 words of 0, 16 of ones, 16 of 0
    .fill 16, 8, 0
    .rept 16
    .quad -1
    .endr
    .fill 16, 8, 0
