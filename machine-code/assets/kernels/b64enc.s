// size_t b64enc(char *dst, const uint8_t *src, size_t n)   RFC 4648 with padding; returns bytes written.
// Lever: table lookup. tbl with four table registers is a 64-entry byte LUT, 16 lookups per instruction.
// ld3/st4 do the 3-way and 4-way (de)interleave that x86 needs shuffles for.
.section __TEXT,__text,regular,pure_instructions
.globl _b64enc
.p2align 6
_b64enc:
    mov     x3, x0
    adrp    x9, Lalpha@PAGE
    add     x9, x9, Lalpha@PAGEOFF
    subs    x2, x2, #48
    b.lo    Lrest
    ld1     {v24.16b-v27.16b}, [x9]
    movi    v28.16b, #0x3f
Lloop:
    ld3     {v0.16b, v1.16b, v2.16b}, [x1], #48
    ushr    v4.16b, v0.16b, #2      // i0 = a >> 2
    ushr    v5.16b, v1.16b, #4
    ushr    v6.16b, v2.16b, #6
    sli     v5.16b, v0.16b, #4      // i1 = a << 4 | b >> 4
    sli     v6.16b, v1.16b, #2      // i2 = b << 2 | c >> 6
    and     v7.16b, v2.16b, v28.16b // i3 = c & 63
    and     v5.16b, v5.16b, v28.16b
    and     v6.16b, v6.16b, v28.16b
    tbl     v4.16b, {v24.16b-v27.16b}, v4.16b
    tbl     v5.16b, {v24.16b-v27.16b}, v5.16b
    tbl     v6.16b, {v24.16b-v27.16b}, v6.16b
    tbl     v7.16b, {v24.16b-v27.16b}, v7.16b
    subs    x2, x2, #48
    st4     {v4.16b-v7.16b}, [x0], #64
    b.hs    Lloop
Lrest:
    adds    x2, x2, #48
    b.eq    Ldone
L3:
    subs    x2, x2, #3
    b.lo    Lpad
    ldrb    w4, [x1]
    ldrb    w5, [x1, #1]
    ldrb    w6, [x1, #2]
    add     x1, x1, #3
    orr     w5, w5, w4, lsl #8
    orr     w6, w6, w5, lsl #8      // w6 = 24 bits
    lsr     w4, w6, #18
    ubfx    w5, w6, #12, #6
    ubfx    w7, w6, #6, #6
    and     w6, w6, #63
    ldrb    w4, [x9, x4]
    ldrb    w5, [x9, x5]
    ldrb    w7, [x9, x7]
    ldrb    w6, [x9, x6]
    strb    w4, [x0]
    strb    w5, [x0, #1]
    strb    w7, [x0, #2]
    strb    w6, [x0, #3]
    add     x0, x0, #4
    b.ne    L3
    b       Ldone
Lpad:                               // x2 = -2 (1 byte left) or -1 (2 left)
    ldrb    w4, [x1]
    mov     w5, #0
    cmn     x2, #2
    b.eq    1f
    ldrb    w5, [x1, #1]
1:  lsr     w6, w4, #2
    bfi     w5, w4, #8, #2          // w5 = low2(a):b
    lsr     w7, w5, #4
    ubfiz   w8, w5, #2, #4
    ldrb    w6, [x9, x6]
    ldrb    w7, [x9, x7]
    ldrb    w8, [x9, x8]
    mov     w10, #'='
    csel    w8, w10, w8, eq
    strb    w6, [x0]
    strb    w7, [x0, #1]
    strb    w8, [x0, #2]
    strb    w10, [x0, #3]
    add     x0, x0, #4
Ldone:
    sub     x0, x0, x3
    ret
.section __TEXT,__const
.p2align 6
Lalpha:
    .ascii "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
.subsections_via_symbols
