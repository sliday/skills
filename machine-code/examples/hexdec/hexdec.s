// u64 hexdec(u8 *dst, const u8 *src, size_t n)
//   x0 dst[n], x1 src[2n], x2 n -> x0 = n, or the index of the first pair with a bad digit
//   Leaf. Uses the 128-byte red zone under sp (Apple arm64). Clobbers x0-x15, v0-v7, v16-v31, flags.
//   Reads past src+2n only inside the 16 KB page of the last digits. Writes dst[0..n) only.
//
// State: one byte t per digit c, t = T[c & 31]. Low nibble of t = value. The high nibble is chosen so that
//   r = (c - t) >> 1 (uhsub) is >= 0xe8 exactly if c is a hex digit: value and check from one 2-register tbl.
// Pack: in a halfword (first digit low byte) sli #12 puts value nibbles side by side in the high byte; uzp2 gathers them.
// Registers: v28 = 0x1f, v29 = 0xe8, v30:v31 = T, v27 = bit of each lane
//   v0-v3 digits, v4-v7 t, v16-v19 r
// Loop floor: 4*(and tbl uhsub sli) + 2 uzp2 + 3 umin + uminv = 22 SIMD / 4 = 5.5 cycles per 64 digits.

.macro DECODE                   // v0-v3 -> v4,v5 = 32 bytes, v16-v19 = r
    and     v4.16b, v0.16b, v28.16b
    and     v5.16b, v1.16b, v28.16b
    and     v6.16b, v2.16b, v28.16b
    and     v7.16b, v3.16b, v28.16b
    tbl     v4.16b, {v30.16b, v31.16b}, v4.16b
    tbl     v5.16b, {v30.16b, v31.16b}, v5.16b
    tbl     v6.16b, {v30.16b, v31.16b}, v6.16b
    tbl     v7.16b, {v30.16b, v31.16b}, v7.16b
    uhsub   v16.16b, v0.16b, v4.16b
    uhsub   v17.16b, v1.16b, v5.16b
    uhsub   v18.16b, v2.16b, v6.16b
    uhsub   v19.16b, v3.16b, v7.16b
    sli     v4.8h, v4.8h, #12
    sli     v5.8h, v5.8h, #12
    sli     v6.8h, v6.8h, #12
    sli     v7.8h, v7.8h, #12
    uzp2    v4.16b, v4.16b, v5.16b
    uzp2    v5.16b, v6.16b, v7.16b
.endm
.macro FIRSTBAD                 // v16-v19 -> x5 = first bad pair of 32, 32 if none
    uminp   v16.16b, v16.16b, v17.16b
    uminp   v18.16b, v18.16b, v19.16b
    cmhi    v16.16b, v29.16b, v16.16b
    cmhi    v18.16b, v29.16b, v18.16b
    and     v16.16b, v16.16b, v27.16b
    and     v18.16b, v18.16b, v27.16b
    addp    v16.16b, v16.16b, v18.16b
    addp    v16.16b, v16.16b, v16.16b
    addp    v16.16b, v16.16b, v16.16b
    fmov    w5, s16
    rbit    w5, w5
    clz     w5, w5
.endm

.macro DECODE_B                 // v20-v23 -> v20,v21 = 32 bytes, v0-v3 = r
    and     v24.16b, v20.16b, v28.16b
    and     v25.16b, v21.16b, v28.16b
    and     v26.16b, v22.16b, v28.16b
    and     v6.16b, v23.16b, v28.16b
    tbl     v24.16b, {v30.16b, v31.16b}, v24.16b
    tbl     v25.16b, {v30.16b, v31.16b}, v25.16b
    tbl     v26.16b, {v30.16b, v31.16b}, v26.16b
    tbl     v6.16b, {v30.16b, v31.16b}, v6.16b
    uhsub   v0.16b, v20.16b, v24.16b
    uhsub   v1.16b, v21.16b, v25.16b
    uhsub   v2.16b, v22.16b, v26.16b
    uhsub   v3.16b, v23.16b, v6.16b
    sli     v24.8h, v24.8h, #12
    sli     v25.8h, v25.8h, #12
    sli     v26.8h, v26.8h, #12
    sli     v6.8h, v6.8h, #12
    uzp2    v20.16b, v24.16b, v25.16b
    uzp2    v21.16b, v26.16b, v6.16b
.endm

.text
.globl _hexdec
.p2align 7
_hexdec:
    adr     x7, L_const
    ldp     q30, q31, [x7]
    movi    v28.16b, #0x1f
    movi    v29.16b, #0xe8
    cmp     x2, #3
    b.lo    L_tiny
    ldr     q27, [x7, #32]
    cmp     x2, #64
    b.hs    L_long
    add     x6, x1, #63
    eor     x6, x6, x1
    tbnz    x6, #14, L_page
// 3 to 63 pairs, no branch on n. Block A: 32 pairs at src. Block B: the last 32 pairs if n >= 32, else A again.
L_small:
    sub     x8, sp, #32             // block A decoded
    sub     x9, sp, #64             // scratch
    add     x4, x1, x2, lsl #1
    sub     x4, x4, #64
    add     x15, x0, x2
    sub     x15, x15, #32
    mov     w7, #31
    mov     w14, #64
    cmp     x2, #32
    csel    x4, x4, x1, hs          // B source
    csel    x15, x15, x9, hs        // B target
    csel    x10, x0, x9, hs         // A target, all 32 bytes
    csel    x3, x7, x2, hs          // pairs the bit stores cover: n, or 31 (harmless)
    csel    x14, x14, x2, hs        // mask bits that count
    ldp     q0, q1, [x1]
    ldp     q2, q3, [x1, #32]
    ldp     q20, q21, [x4]
    ldp     q22, q23, [x4, #32]
    DECODE
    DECODE_B
    stp     q4, q5, [sp, #-32]
    stp     q4, q5, [x10]
    stp     q20, q21, [x15]
    uminp   v16.16b, v16.16b, v17.16b
    uminp   v18.16b, v18.16b, v19.16b
    uminp   v0.16b, v0.16b, v1.16b
    uminp   v2.16b, v2.16b, v3.16b
    cmhi    v16.16b, v29.16b, v16.16b
    cmhi    v18.16b, v29.16b, v18.16b
    cmhi    v0.16b, v29.16b, v0.16b
    cmhi    v2.16b, v29.16b, v2.16b
    and     v16.16b, v16.16b, v27.16b
    and     v18.16b, v18.16b, v27.16b
    and     v0.16b, v0.16b, v27.16b
    and     v2.16b, v2.16b, v27.16b
    addp    v16.16b, v16.16b, v18.16b
    addp    v0.16b, v0.16b, v2.16b
    addp    v16.16b, v16.16b, v0.16b
    addp    v16.16b, v16.16b, v16.16b
    fmov    x5, d16
    rbit    x5, x5
    clz     x5, x5                  // first bad pair: 0-31 in A, 32-63 in B
    // one store for each bit of x3: to dst if the bit is set, else to scratch
    tst     x3, #16
    csel    x10, x0, x9, ne
    str     q4, [x10]
    and     x11, x3, #16
    ldr     x12, [x8, x11]
    add     x13, x0, x11
    tst     x3, #8
    csel    x13, x13, x9, ne
    str     x12, [x13]
    and     x11, x3, #24
    ldr     w12, [x8, x11]
    add     x13, x0, x11
    tst     x3, #4
    csel    x13, x13, x9, ne
    str     w12, [x13]
    and     x11, x3, #28
    ldrh    w12, [x8, x11]
    add     x13, x0, x11
    tst     x3, #2
    csel    x13, x13, x9, ne
    strh    w12, [x13]
    sub     x11, x3, #1             // the last byte always exists
    ldrb    w12, [x8, x11]
    strb    w12, [x0, x11]
    cmp     x5, x14
    b.lo    L_smallbad              // rare, so predicted: the caller gets n at once
    mov     x0, x2
    ret
L_smallbad:
    add     x6, x5, x2              // a hit in B: its block starts at pair n-32
    sub     x6, x6, #64
    cmp     x5, #32
    csel    x0, x6, x5, hs
    ret
L_page:                             // 64 bytes at src touch the next 16 KB page
    cmp     x2, #32
    b.hs    L_small                 // the digits go there themselves
    add     x6, x1, x2, lsl #1      // take the 64 bytes that end at the last digit
    ldp     q0, q1, [x6, #-64]
    ldp     q2, q3, [x6, #-32]
    stp     q0, q1, [sp, #-128]
    stp     q2, q3, [sp, #-96]
    sub     x1, sp, #64
    sub     x1, x1, x2, lsl #1
    b       L_small
.p2align 5
L_tiny:                             // 0, 1, 2 pairs: the first and the last
    cbz     x2, L_zero              // src may be NULL
    sub     x3, x2, #1
    add     x4, x1, x3, lsl #1
    ldr     h0, [x1]
    ld1     {v0.h}[1], [x4]
    and     v4.8b, v0.8b, v28.8b
    tbl     v4.8b, {v30.16b, v31.16b}, v4.8b
    uhsub   v5.8b, v0.8b, v4.8b
    sli     v4.4h, v4.4h, #12
    cmhi    v5.8b, v29.8b, v5.8b
    add     x5, x0, x3
    st1     {v4.b}[1], [x0]
    st1     {v4.b}[3], [x5]
    fmov    w6, s5
    cbnz    w6, L_tinybad
L_zero:
    mov     x0, x2
    ret
L_tinybad:
    tst     w6, #0xffff
    csel    x0, x3, xzr, eq
    ret

L_long:                             // n >= 64: blocks of 32 pairs, the last one overlaps
    mov     x3, x1                  // src start
    add     x4, x1, x2, lsl #1
    sub     x4, x4, #64             // last block
    add     x15, x0, x2
    sub     x15, x15, #32
.p2align 6
L_loop:
    ldp     q0, q1, [x1]
    ldp     q2, q3, [x1, #32]
    DECODE
    umin    v20.16b, v16.16b, v17.16b
    umin    v21.16b, v18.16b, v19.16b
    stp     q4, q5, [x0], #32
    umin    v20.16b, v20.16b, v21.16b
    uminv   b20, v20.16b
    fmov    w6, s20
    cmp     w6, #0xe8
    b.lo    L_longbad
    add     x1, x1, #64
    cmp     x1, x4
    b.lo    L_loop
L_last:
    mov     x1, x4
    ldp     q0, q1, [x1]
    ldp     q2, q3, [x1, #32]
    DECODE
    umin    v20.16b, v16.16b, v17.16b
    umin    v21.16b, v18.16b, v19.16b
    stp     q4, q5, [x15]
    umin    v20.16b, v20.16b, v21.16b
    uminv   b20, v20.16b
    fmov    w6, s20
    cmp     w6, #0xe8
    b.lo    L_longbad
    mov     x0, x2
    ret
L_longbad:
    FIRSTBAD
    sub     x0, x1, x3
    add     x0, x5, x0, lsr #1
    ret
.p2align 6
L_const:
    .byte 0x00,0x6a,0x6b,0x6c,0x6d,0x6e,0x6f,0,0,0,0,0,0,0,0,0
    .byte 0x50,0x51,0x52,0x53,0x54,0x55,0x56,0x57,0x58,0x59,0,0,0,0,0,0
    .quad 0x8040201008040201, 0x8040201008040201
