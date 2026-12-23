// Claims on M4+: SME2 is usable from user code; smstart zeroes v0-v31 (callee-saved d8-d15 too); NEON table/vector ops
// trap in streaming mode; the private AMX opcodes are a separate, undocumented thing.
.include "mac.inc"
.arch_extension sme2
.macro child fn
    bl _fork
    cbnz w0, Lp\@
    bl \fn
    mov w0, #0
    bl __exit
Lp\@:
    add x1, sp, #48
    mov w2, #0
    bl _waitpid
    ldr w0, [sp, #48]
    and w0, w0, #0x7f
.endm
.globl _main
_main: enter
    mov x8, #8
    str x8, [sp, #56]
    str xzr, [sp, #48]
    cstr x0, "hw.optional.arm.FEAT_SME2"
    add x1, sp, #48
    add x2, sp, #56
    mov x3, #0
    mov x4, #0
    bl _sysctlbyname
    ldr w8, [sp, #48]
    cbnz w8, 1f
    say "no SME2 on this chip\n"
    mov w0, #77                 // skip
    b Lfail
1:  fmov x27, d8
    fmov d8, #1.0
    smstart
    fmov x20, d8
    rdsvl x19, #1
    ptrue p0.s
    fmov z0.s, #2.0
    fmov z1.s, #3.0
    zero {za}
    fmopa za0.s, p0/m, p0/m, z0.s, z1.s
    mov w12, #0
    mova z2.s, p0/m, za0h.s[w12, 0]
    fmov w21, s2
    fmov d9, #1.0
    smstop                      // zeroes v0-v31 again
    fmov x22, d9
    need x22, xzr, 6
    fmov d8, x27
    fmov s0, w21
    fcvt d0, s0
    str x19, [sp]
    str x20, [sp, #8]
    str d0, [sp, #16]
    say "SVL %lld bytes; d8 after smstart %#llx; fmopa 2*3 = %g\n"
    need x19, #64, 1
    need x20, xzr, 2
    child _neon_in_streaming
    mov w22, w0
    child _scalar_fp_in_streaming
    mov w23, w0
    child _sve_outside
    need w0, #4, 5              // SIGILL: no SVE outside streaming mode
    child _amx
    mov w24, w0
    stp x22, x23, [sp]
    str x24, [sp, #16]
    say "signal: NEON tbl in streaming %d, scalar fadd in streaming %d, AMX set/clr outside streaming %d\n"
    need w22, #4, 3             // SIGILL
    need w23, wzr, 4
    done
_sve_outside:
    ptrue p0.s
    ret
_neon_in_streaming:
    smstart sm
    tbl v0.16b, {v1.16b}, v2.16b
    smstop sm
    ret
_scalar_fp_in_streaming:
    smstart sm
    fadd d0, d1, d2
    smstop sm
    ret
_amx: nop
    nop
    nop
    .long 0x00201220            // AMX set (op 17, imm 0)
    nop
    nop
    nop
    .long 0x00201221            // AMX clr (op 17, imm 1)
    ret
