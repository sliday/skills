// u64 utf8(const u8 *s, size_t n): 1 if the bytes are valid UTF-8, else 0. AArch64 NEON + FEAT_SHA3 (bcax).
// Method: Keiser and Lemire, three nibble tables whose AND names the error of each byte pair.
// Plan: 16 SIMD instructions per 16 bytes / 4 pipes = 4.0 cycles, 16.0 per 64 B. ASCII runs take the short loop.
//   x0 s   x1 bytes left   x8 the last 16 bytes of the input (n >= 16)   x9 tables
//   v16-v18 tables  v19 0x0f  v20 0x60  v21 0x70  v22 0x7f  v23 errors so far  v24 the 16 bytes before
.macro CHECK in, prv
    ext   v4.16b, \prv\().16b, \in\().16b, #15      // byte before
    ext   v7.16b, \prv\().16b, \in\().16b, #14      // two before
    ext   v25.16b, \prv\().16b, \in\().16b, #13     // three before
    ushr  v5.16b, v4.16b, #4
    and   v4.16b, v4.16b, v19.16b
    ushr  v6.16b, \in\().16b, #4
    tbl   v5.16b, {v16.16b}, v5.16b
    tbl   v4.16b, {v17.16b}, v4.16b
    tbl   v6.16b, {v18.16b}, v6.16b
    uqsub v7.16b, v7.16b, v20.16b                   // bit 7 set: a 3 or 4 byte lead sits two before
    uqsub v25.16b, v25.16b, v21.16b                 // bit 7 set: a 4 byte lead sits three before
    and   v5.16b, v5.16b, v4.16b
    orr   v7.16b, v7.16b, v25.16b
    and   v5.16b, v5.16b, v6.16b
    bcax  v5.16b, v5.16b, v7.16b, v22.16b           // v5 ^ (v7 & 0x80): must-continue == does-continue
    orr   v23.16b, v23.16b, v5.16b
.endm
.globl _utf8, utf8
.p2align 6
_utf8:
utf8:
    adr   x9, tables
    ldp   q16, q17, [x9]
    ldp   q18, q26, [x9, #32]                       // q26 = 0..15
    movi  v19.16b, #0x0f
    movi  v20.16b, #0x60
    movi  v21.16b, #0x70
    movi  v22.16b, #0x7f
    movi  v23.2d, #0
    movi  v24.2d, #0
    subs  x1, x1, #16
    b.lo  short
    add   x8, x0, x1                                // s + n - 16
    subs  x1, x1, #48
    b.lo  sixteens
ascii:                                              // the block before was ASCII (or there was none)
    ldp   q0, q1, [x0], #64
    ldp   q2, q3, [x0, #-32]
    orr   v4.16b, v0.16b, v1.16b
    orr   v5.16b, v2.16b, v3.16b
    orr   v4.16b, v4.16b, v5.16b
    umaxv b4, v4.16b
    fmov  w10, s4
    tbnz  w10, #7, full
    subs  x1, x1, #64
    b.hs  ascii
    movi  v24.2d, #0                                // any ASCII block is as good as zeros
    b     sixteens
full:
    CHECK v0, v24
    CHECK v1, v0
    CHECK v2, v1
    CHECK v3, v2
    mov   v24.16b, v3.16b
    subs  x1, x1, #64
    b.lo  sixteens
    ldp   q0, q1, [x0], #64
    ldp   q2, q3, [x0, #-32]
    orr   v4.16b, v0.16b, v1.16b
    orr   v5.16b, v2.16b, v3.16b
    orr   v4.16b, v4.16b, v5.16b
    umaxv b4, v4.16b
    fmov  w10, s4
    tbnz  w10, #7, full
    CHECK v0, v24                                   // ASCII after text: a cut sequence shows in the first 16
    movi  v24.2d, #0
    subs  x1, x1, #64
    b.hs  ascii
sixteens:                                           // x1 = left - 64
    adds  x1, x1, #48
    b.mi  last
1:  ldr   q0, [x0], #16
    CHECK v0, v24
    mov   v24.16b, v0.16b
    subs  x1, x1, #16
    b.pl  1b
last:                                               // x1 = left - 16, left = 0..15: slide the last 16 bytes down, zeros above
    ldr   q0, [x8]
    add   x9, x9, #48
    sub   x9, x9, x1                                // index table + (16 - left)
    ldr   q1, [x9]
    tbl   v0.16b, {v0.16b}, v1.16b
finish:                                             // at least one zero at the end, so a cut sequence is an error here
    CHECK v0, v24
    umaxv b0, v23.16b
    fmov  w0, s0
    cmp   w0, #0
    cset  w0, eq
    ret
short:                                              // n = 0..15, x1 = n - 16
    add   w11, w1, #16
    cbz   w11, empty                                // s may point at a page that is not there
    and   x10, x0, #0xfff
    cmp   x10, #0xff0
    b.hi  1f
    ldr   q0, [x0]                                  // 16 bytes at s stay in the page: load, then clear from n up
    dup   v1.16b, w11
    cmhi  v1.16b, v1.16b, v26.16b
    and   v0.16b, v0.16b, v1.16b
    b     finish
1:  add   x8, x0, x1                                // else the 16 bytes that end at s + n do
    b     last
empty:
    mov   w0, #1
    ret
.p2align 4
tables:
    .byte 0x02,0x02,0x02,0x02,0x02,0x02,0x02,0x02,0x80,0x80,0x80,0x80,0x21,0x01,0x15,0x49
    .byte 0xe7,0xa3,0x83,0x83,0x8b,0xcb,0xcb,0xcb,0xcb,0xcb,0xcb,0xcb,0xcb,0xdb,0xcb,0xcb
    .byte 0x01,0x01,0x01,0x01,0x01,0x01,0x01,0x01,0xe6,0xae,0xba,0xba,0x01,0x01,0x01,0x01
    .byte 0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15
    .byte 255,255,255,255,255,255,255,255,255,255,255,255,255,255,255,255
