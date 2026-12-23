// void sgemm_sq(float *c, const float *a, const float *b, size_t n)
// c = a * b, n x n row-major f32, any n. No overlap. SME, SVL-agnostic.
// Lever: fmopa, an outer product of two z registers into a ZA tile: VL x VL fused multiply-adds per instruction.
// Plan: per strip of VL rows, transpose A through za0 into a stack buffer (fmopa wants A by column),
// then per 4*VL columns of B run k = 0..n-1 with one fmopa on each of 4 tiles (4 tiles = fmopa latency 4).
// Stack: about 64 * n bytes. n = 9000 overflows a default 512 KB pthread stack.
// Enters streaming mode itself. Needs ZA not live in a caller.
.arch_extension sme2
.section __TEXT,__text,regular,pure_instructions
.globl _sgemm_sq
.p2align 6
_sgemm_sq:
    cbz     x3, Lret0
    stp     x29, x30, [sp, #-128]!
    mov     x29, sp
    stp     x19, x20, [sp, #16]
    stp     x21, x22, [sp, #32]
    stp     x23, x24, [sp, #48]
    stp     d8, d9, [sp, #64]
    stp     d10, d11, [sp, #80]
    stp     d12, d13, [sp, #96]
    stp     d14, d15, [sp, #112]
    smstart
    cntw    x4                      // x4 = VL in floats
    cntb    x5                      // x5 = VL in bytes
    add     x6, x3, x4
    mul     x6, x6, x5              // transposed strip: (n rounded up to VL) x VL floats
    lsr     x7, x6, #14             // touch each 16K page on the way down (stack guard)
1:  cbz     x7, 2f
    sub     sp, sp, #4, lsl #12
    str     xzr, [sp]
    sub     x7, x7, #1
    b       1b
2:  and     x6, x6, #0x3fff
    sub     x7, sp, x6
    and     sp, x7, #0xffffffffffffff80
    mov     x19, sp                 // x19 = strip buffer
    lsl     x20, x3, #2             // row stride in bytes
    ptrue   p0.s
    mov     x8, #0                  // i
Li:
    whilelo p1.s, x8, x3            // live rows of this strip
    sub     x9, x3, x8
    cmp     x9, x4
    csel    x9, x9, x4, lo          // x9 = rows in strip
    // transpose A[i..i+VL][0..n) -> strip[k][row]
    mov     x10, #0                 // k
    mov     x11, x19
Ltr:
    whilelo p2.s, x10, x3
    add     x13, x1, x10, lsl #2
    mov     w12, #0
1:  ld1w    {za0h.s[w12, 0]}, p2/z, [x13]
    add     x13, x13, x20
    add     w12, w12, #1
    cmp     w12, w9
    b.ne    1b
    mov     w12, #0
1:  mova    {z0.s-z3.s}, za0v.s[w12, 0:3]
    st1w    {z0.s}, p1, [x11]
    st1w    {z1.s}, p1, [x11, #1, mul vl]
    st1w    {z2.s}, p1, [x11, #2, mul vl]
    st1w    {z3.s}, p1, [x11, #3, mul vl]
    addvl   x11, x11, #4
    add     w12, w12, #4
    cmp     w12, w4
    b.ne    1b
    add     x10, x10, x4
    cmp     x10, x3
    b.lo    Ltr
    // columns
    mov     x14, #0                 // j
Lj:
    whilelo pn8.s, x14, x3, vlx4
    pext    {p4.s, p5.s}, pn8[0]
    pext    {p6.s, p7.s}, pn8[1]
    zero    {za}
    add     x15, x2, x14, lsl #2    // B[0][j]
    mov     x11, x19
    mov     x10, x3
Lk:
    ld1w    {z4.s-z7.s}, pn8/z, [x15]
    ld1w    {z0.s}, p1/z, [x11]
    add     x15, x15, x20
    fmopa   za0.s, p1/m, p4/m, z0.s, z4.s
    fmopa   za1.s, p1/m, p5/m, z0.s, z5.s
    fmopa   za2.s, p1/m, p6/m, z0.s, z6.s
    fmopa   za3.s, p1/m, p7/m, z0.s, z7.s
    add     x11, x11, x5
    subs    x10, x10, #1
    b.ne    Lk
    add     x15, x0, x14, lsl #2    // C[i][j]
    mov     w12, #0
1:  mova    z0.s, p0/m, za0h.s[w12, 0]
    mova    z1.s, p0/m, za1h.s[w12, 0]
    mova    z2.s, p0/m, za2h.s[w12, 0]
    mova    z3.s, p0/m, za3h.s[w12, 0]
    st1w    {z0.s-z3.s}, pn8, [x15]
    add     x15, x15, x20
    add     w12, w12, #1
    cmp     w12, w9
    b.ne    1b
    add     x14, x14, x4, lsl #2
    cmp     x14, x3
    b.lo    Lj
    madd    x0, x20, x4, x0
    madd    x1, x20, x4, x1
    add     x8, x8, x4
    cmp     x8, x3
    b.lo    Li
    smstop
    mov     sp, x29
    ldp     x19, x20, [sp, #16]
    ldp     x21, x22, [sp, #32]
    ldp     x23, x24, [sp, #48]
    ldp     d8, d9, [sp, #64]
    ldp     d10, d11, [sp, #80]
    ldp     d12, d13, [sp, #96]
    ldp     d14, d15, [sp, #112]
    ldp     x29, x30, [sp], #128
Lret0:
    ret
.subsections_via_symbols
