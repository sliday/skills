// uint64_t abi_call(f, a, b, c, d, uint64_t *broken, float *fret): call f with canaries in every callee-saved register.
// *broken: bit 0 x18, 1..10 x19..x28, 11..18 d8..d15, 19 sp, 20 x29, 21 SVCR (streaming mode or ZA left on), 22 FPCR.
// The frame address is also kept in memory, so a kernel that loses sp or x29 is reported and not followed.
.globl _abi_call
.p2align 4
_abi_call:
    stp     x29, x30, [sp, #-192]!
    mov     x29, sp
    stp     x19, x20, [sp, #16]
    stp     x21, x22, [sp, #32]
    stp     x23, x24, [sp, #48]
    stp     x25, x26, [sp, #64]
    stp     x27, x28, [sp, #80]
    stp     d8, d9, [sp, #96]
    stp     d10, d11, [sp, #112]
    stp     d12, d13, [sp, #128]
    stp     d14, d15, [sp, #144]
    stp     x5, x6, [sp, #160]
    mrs     x9, fpcr
    str     x9, [sp, #176]
    adrp    x9, Lframe@PAGE
    str     x29, [x9, Lframe@PAGEOFF]
    mov     x18, #0                 // the kernel may zero x18 at any time, so 0 is the only safe canary
    mov     x16, x0
    mov     x0, x1
    mov     x1, x2
    mov     x2, x3
    mov     x3, x4
.irp r,19,20,21,22,23,24,25,26,27,28
    mov     x\r, #0x5a00 + \r
.endr
.irp r,8,9,10,11,12,13,14,15
    mov     x9, #0x6b00 + \r
    fmov    d\r, x9
.endr
    blr     x16
    adrp    x9, Lframe@PAGE
    ldr     x9, [x9, Lframe@PAGEOFF]
    cmp     x18, #0
    cset    x10, ne
    mov     x11, sp
    cmp     x11, x9
    cset    x12, ne
    orr     x10, x10, x12, lsl #19
    cmp     x29, x9
    cset    x12, ne
    orr     x10, x10, x12, lsl #20
    mov     x29, x9
    mov     sp, x9
    str     s0, [sp, #184]
    mrs     x11, fpcr
    ldr     x12, [sp, #176]
    msr     fpcr, x12
    cmp     x11, x12
    cset    x12, ne
    orr     x10, x10, x12, lsl #22
.irp r,19,20,21,22,23,24,25,26,27,28
    mov     x11, #0x5a00 + \r
    cmp     x\r, x11
    cset    x12, ne
    orr     x10, x10, x12, lsl #(\r - 18)
.endr
.irp r,8,9,10,11,12,13,14,15
    mov     x11, #0x6b00 + \r
    fmov    x12, d\r
    cmp     x12, x11
    cset    x12, ne
    orr     x10, x10, x12, lsl #(\r + 3)
.endr
    adrp    x11, _abi_sme@PAGE
    ldr     w11, [x11, _abi_sme@PAGEOFF]
    cbz     w11, 1f
    mrs     x11, S3_3_C4_C2_2       // SVCR
    cbz     x11, 1f
    orr     x10, x10, #1 << 21
    .inst   0xd503467f              // smstop
1:  ldp     x5, x6, [sp, #160]
    ldr     w11, [sp, #184]
    str     x10, [x5]
    str     w11, [x6]
    ldp     x19, x20, [sp, #16]
    ldp     x21, x22, [sp, #32]
    ldp     x23, x24, [sp, #48]
    ldp     x25, x26, [sp, #64]
    ldp     x27, x28, [sp, #80]
    ldp     d8, d9, [sp, #96]
    ldp     d10, d11, [sp, #112]
    ldp     d12, d13, [sp, #128]
    ldp     d14, d15, [sp, #144]
    ldp     x29, x30, [sp], #192
    ret
.zerofill __DATA,__bss,Lframe,8,3
.globl _abi_sme
.zerofill __DATA,__common,_abi_sme,4,2
.subsections_via_symbols
