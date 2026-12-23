// size_t json_scan(const uint8_t *p, size_t n)
// Index of the first byte that is '"', '\\' or < 0x20; n if none. Never reads outside [p, p+n).
// Lever: 64-byte movemask without pmovmskb. Verdict per 64 B: orr tree + umaxv. Index: and(bit) + 3 addp + ctz.
// Trick: (b ^ 2) < 33 is true for b < 0x20 and for '"' (0x22), so two classes cost one compare.
.section __TEXT,__text,regular,pure_instructions
.globl _json_scan
.p2align 6
_json_scan:
    mov     x3, x0                  // x3 = base
    movi    v28.16b, #2
    movi    v29.16b, #33
    movi    v30.16b, #0x5c
    adrp    x9, Lbits@PAGE
    ldr     q31, [x9, Lbits@PAGEOFF]
    subs    x4, x1, #64             // x4 = bytes left after this block
    b.lo    Lsmall
Lloop:
    ldp     q0, q1, [x0]
    ldp     q2, q3, [x0, #32]
Lblock:
    eor     v4.16b, v0.16b, v28.16b
    eor     v5.16b, v1.16b, v28.16b
    eor     v6.16b, v2.16b, v28.16b
    eor     v7.16b, v3.16b, v28.16b
    cmeq    v0.16b, v0.16b, v30.16b
    cmeq    v1.16b, v1.16b, v30.16b
    cmeq    v2.16b, v2.16b, v30.16b
    cmeq    v3.16b, v3.16b, v30.16b
    cmhi    v4.16b, v29.16b, v4.16b
    cmhi    v5.16b, v29.16b, v5.16b
    cmhi    v6.16b, v29.16b, v6.16b
    cmhi    v7.16b, v29.16b, v7.16b
    orr     v0.16b, v0.16b, v4.16b
    orr     v1.16b, v1.16b, v5.16b
    orr     v2.16b, v2.16b, v6.16b
    orr     v3.16b, v3.16b, v7.16b
    orr     v4.16b, v0.16b, v1.16b
    orr     v5.16b, v2.16b, v3.16b
    orr     v4.16b, v4.16b, v5.16b
    umaxv   b4, v4.16b
    fmov    w5, s4
    cbnz    w5, Lhit
    add     x0, x0, #64
    subs    x4, x4, #64
    b.hs    Lloop
Ltail:                              // x4 = left - 64, left in 0..63, n >= 64
    cmn     x4, #64
    b.eq    Lnone
    add     x0, x0, x4              // re-read the last 64 bytes; the overlap is known clean
    mov     x4, #0
    b       Lloop
Lhit:                               // 4 x 0xff masks -> one 64-bit mask
    and     v0.16b, v0.16b, v31.16b
    and     v1.16b, v1.16b, v31.16b
    and     v2.16b, v2.16b, v31.16b
    and     v3.16b, v3.16b, v31.16b
    addp    v0.16b, v0.16b, v1.16b
    addp    v2.16b, v2.16b, v3.16b
    addp    v0.16b, v0.16b, v2.16b
    addp    v0.16b, v0.16b, v0.16b
    fmov    x5, d0
    rbit    x5, x5
    clz     x5, x5
    sub     x0, x0, x3
    add     x0, x0, x5
    ret
Lnone:
    mov     x0, x1
    ret
Lsmall:                             // n < 64
    subs    x4, x1, #16
    b.lo    Lbytes
L16:
    ldr     q0, [x0]
    eor     v4.16b, v0.16b, v28.16b
    cmeq    v0.16b, v0.16b, v30.16b
    cmhi    v4.16b, v29.16b, v4.16b
    orr     v0.16b, v0.16b, v4.16b
    shrn    v0.8b, v0.8h, #4        // 4 bits per byte: the 16-byte movemask
    fmov    x5, d0
    cbnz    x5, Lhit16
    add     x0, x0, #16
    subs    x4, x4, #16
    b.hs    L16
    cmn     x4, #16
    b.eq    Lnone
    add     x0, x0, x4
    mov     x4, #0
    b       L16
Lhit16:
    rbit    x5, x5
    clz     x5, x5
    sub     x0, x0, x3
    add     x0, x0, x5, lsr #2
    ret
Lbytes:                             // n < 16
    add     x6, x0, x1
    mov     w8, #0x5c
Lb1:
    cmp     x0, x6
    b.eq    Lnone
    ldrb    w5, [x0]
    eor     w7, w5, #2
    cmp     w7, #33
    ccmp    w5, w8, #4, hs          // if already < 33 force Z=1
    b.eq    Lb2
    add     x0, x0, #1
    b       Lb1
Lb2:
    sub     x0, x0, x3
    ret
.section __TEXT,__literal16,16byte_literals
.p2align 4
Lbits:
    .byte 1,2,4,8,16,32,64,128,1,2,4,8,16,32,64,128
.subsections_via_symbols
