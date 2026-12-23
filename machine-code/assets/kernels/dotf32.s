// float dot_f32(const float *a, const float *b, size_t n)       NEON
// float dot_f32_sme(const float *a, const float *b, size_t n)   SME2, SVL-agnostic; wins once data leaves L1
// Lever: accumulators = latency x throughput. Here loads cap it: 3 q loads/cycle = 1.5 fmla/cycle,
// so 8 accumulators are enough. 16 are only needed when the operands are already in registers.
.section __TEXT,__text,regular,pure_instructions
.globl _dot_f32
.p2align 6
_dot_f32:
    movi    v0.2d, #0
    movi    v1.2d, #0
    movi    v2.2d, #0
    movi    v3.2d, #0
    subs    x2, x2, #32
    b.lo    L4
    movi    v4.2d, #0
    movi    v5.2d, #0
    movi    v6.2d, #0
    movi    v7.2d, #0
Lloop:
    ldp     q16, q17, [x0]
    ldp     q18, q19, [x0, #32]
    ldp     q20, q21, [x0, #64]
    ldp     q22, q23, [x0, #96]
    ldp     q24, q25, [x1]
    ldp     q26, q27, [x1, #32]
    ldp     q28, q29, [x1, #64]
    ldp     q30, q31, [x1, #96]
    fmla    v0.4s, v16.4s, v24.4s
    fmla    v1.4s, v17.4s, v25.4s
    fmla    v2.4s, v18.4s, v26.4s
    fmla    v3.4s, v19.4s, v27.4s
    fmla    v4.4s, v20.4s, v28.4s
    fmla    v5.4s, v21.4s, v29.4s
    fmla    v6.4s, v22.4s, v30.4s
    fmla    v7.4s, v23.4s, v31.4s
    add     x0, x0, #128
    add     x1, x1, #128
    subs    x2, x2, #32
    b.hs    Lloop
    fadd    v0.4s, v0.4s, v4.4s
    fadd    v1.4s, v1.4s, v5.4s
    fadd    v2.4s, v2.4s, v6.4s
    fadd    v3.4s, v3.4s, v7.4s
L4:
    adds    x2, x2, #28             // left - 4
    b.mi    L4d
1:  ldr     q16, [x0], #16
    ldr     q24, [x1], #16
    fmla    v0.4s, v16.4s, v24.4s
    subs    x2, x2, #4
    b.pl    1b
L4d:
    fadd    v0.4s, v0.4s, v1.4s
    fadd    v2.4s, v2.4s, v3.4s
    fadd    v0.4s, v0.4s, v2.4s
    faddp   v0.4s, v0.4s, v0.4s
    faddp   s0, v0.2s
    adds    x2, x2, #4
    b.eq    2f
1:  ldr     s16, [x0], #4
    ldr     s24, [x1], #4
    fmadd   s0, s16, s24, s0
    subs    x2, x2, #1
    b.ne    1b
2:  ret

.arch_extension sme2
// Enters streaming mode itself. Needs ZA not live in a caller (no lazy save is done here).
.globl _dot_f32_sme
.p2align 6
_dot_f32_sme:
    stp     d8, d9, [sp, #-64]!
    stp     d10, d11, [sp, #16]
    stp     d12, d13, [sp, #32]
    stp     d14, d15, [sp, #48]
    smstart
    zero    {za}
    mov     w8, #0
    cntw    x9, all, mul #16        // floats per loop pass
    subs    x2, x2, x9
    ptrue   pn8.s
    b.lo    Lstail
Lsloop:
    ld1w    {z0.s-z3.s}, pn8/z, [x0]
    ld1w    {z16.s-z19.s}, pn8/z, [x1]
    ld1w    {z4.s-z7.s}, pn8/z, [x0, #4, mul vl]
    ld1w    {z20.s-z23.s}, pn8/z, [x1, #4, mul vl]
    ld1w    {z8.s-z11.s}, pn8/z, [x0, #8, mul vl]
    ld1w    {z24.s-z27.s}, pn8/z, [x1, #8, mul vl]
    ld1w    {z12.s-z15.s}, pn8/z, [x0, #12, mul vl]
    ld1w    {z28.s-z31.s}, pn8/z, [x1, #12, mul vl]
    fmla    za.s[w8, 0, vgx4], {z0.s-z3.s}, {z16.s-z19.s}
    fmla    za.s[w8, 1, vgx4], {z4.s-z7.s}, {z20.s-z23.s}
    fmla    za.s[w8, 2, vgx4], {z8.s-z11.s}, {z24.s-z27.s}
    fmla    za.s[w8, 3, vgx4], {z12.s-z15.s}, {z28.s-z31.s}
    addvl   x0, x0, #16
    addvl   x1, x1, #16
    subs    x2, x2, x9
    b.hs    Lsloop
Lstail:                             // left = x2 + x9, predicated: inactive lanes load as 0
    adds    x2, x2, x9
    b.eq    Lsred
    cntw    x10, all, mul #4
    mov     x11, #0
1:  whilelo pn9.s, x11, x2, vlx4
    ld1w    {z0.s-z3.s}, pn9/z, [x0, x11, lsl #2]
    ld1w    {z16.s-z19.s}, pn9/z, [x1, x11, lsl #2]
    fmla    za.s[w8, 0, vgx4], {z0.s-z3.s}, {z16.s-z19.s}
    add     x11, x11, x10
    cmp     x11, x2
    b.lo    1b
Lsred:
    mova    {z0.d-z3.d}, za.d[w8, 0, vgx4]
    mova    {z4.d-z7.d}, za.d[w8, 1, vgx4]
    mova    {z16.d-z19.d}, za.d[w8, 2, vgx4]
    mova    {z20.d-z23.d}, za.d[w8, 3, vgx4]
    ptrue   p0.s
    fadd    z0.s, z0.s, z4.s
    fadd    z1.s, z1.s, z5.s
    fadd    z2.s, z2.s, z6.s
    fadd    z3.s, z3.s, z7.s
    fadd    z16.s, z16.s, z20.s
    fadd    z17.s, z17.s, z21.s
    fadd    z18.s, z18.s, z22.s
    fadd    z19.s, z19.s, z23.s
    fadd    z0.s, z0.s, z16.s
    fadd    z1.s, z1.s, z17.s
    fadd    z2.s, z2.s, z18.s
    fadd    z3.s, z3.s, z19.s
    fadd    z0.s, z0.s, z1.s
    fadd    z2.s, z2.s, z3.s
    fadd    z0.s, z0.s, z2.s
    faddv   s0, p0, z0.s
    str     s0, [sp, #-16]!         // smstop zeroes every v register, so the result goes through memory
    smstop
    ldr     s0, [sp], #16
    ldp     d10, d11, [sp, #16]
    ldp     d12, d13, [sp, #32]
    ldp     d14, d15, [sp, #48]
    ldp     d8, d9, [sp], #64
    ret
.subsections_via_symbols
