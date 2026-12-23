// int line_clear(uint16_t dst[24], const uint16_t src[24])
// Bitboard: row 0 is the top, a full row is 0x3ff. Removes full rows, the others move down, zeros enter on top.
// Returns rows cleared. No branches. dst must not overlap src.
// Lever: tbl as "compress". x86 AVX-512 has vpcompressw; here an 8-lane mask indexes a 256 x 16 B shuffle table.
// One addv yields both mask and count: lane weight i is 256 + (1 << i), so sum = count << 8 | mask.
.section __TEXT,__text,regular,pure_instructions
.globl _line_clear
.p2align 6
_line_clear:
    ldp     q0, q1, [x1]
    ldr     q2, [x1, #32]
    adrp    x9, Lshuf@PAGE
    add     x9, x9, Lshuf@PAGEOFF
    ldr     q7, [x9, #-16]
    mvni    v6.8h, #0xfc, lsl #8    // 0x03ff
    cmeq    v3.8h, v0.8h, v6.8h
    cmeq    v4.8h, v1.8h, v6.8h
    cmeq    v5.8h, v2.8h, v6.8h
    and     v3.16b, v3.16b, v7.16b
    and     v4.16b, v4.16b, v7.16b
    and     v5.16b, v5.16b, v7.16b
    addv    h3, v3.8h
    addv    h4, v4.8h
    addv    h5, v5.8h
    fmov    w3, s3
    fmov    w4, s4
    fmov    w5, s5
    ubfiz   x6, x3, #4, #8
    ubfiz   x7, x4, #4, #8
    ubfiz   x8, x5, #4, #8
    ldr     q16, [x9, x6]
    ldr     q17, [x9, x7]
    ldr     q18, [x9, x8]
    lsr     w5, w5, #8              // cleared in rows 16..23
    add     w4, w5, w4, lsr #8      // + rows 8..15
    tbl     v0.16b, {v0.16b}, v16.16b
    tbl     v1.16b, {v1.16b}, v17.16b
    tbl     v2.16b, {v2.16b}, v18.16b
    movi    v3.2d, #0
    stp     q3, q3, [x0]
    str     q2, [x0, #32]           // each vector is bottom-justified, zeros above
    add     x10, x0, x5, lsl #1
    add     x11, x0, x4, lsl #1
    str     q1, [x10, #16]          // overlaps only zeros of the block below
    str     q0, [x11]
    add     w0, w4, w3, lsr #8
    ret
.section __TEXT,__const
.p2align 6
    .space 48
    .hword 257,258,260,264,272,288,320,384
Lshuf:                              // entry m: bit i set = row i is full and is dropped
.set M, 0
.rept 256
    .rept ((M)&1)+((M>>1)&1)+((M>>2)&1)+((M>>3)&1)+((M>>4)&1)+((M>>5)&1)+((M>>6)&1)+((M>>7)&1)
    .hword 0xffff
    .endr
    .set I, 0
    .rept 8
    .if ((M>>I)&1)==0
    .byte 2*I, 2*I+1
    .endif
    .set I, I+1
    .endr
    .set M, M+1
.endr
.subsections_via_symbols
