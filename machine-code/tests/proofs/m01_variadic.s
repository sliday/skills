// Claim: Darwin reads every variadic argument from 8-byte stack slots, never from x/d registers.
.include "mac.inc"
.globl _main
_main: enter
    la x19, _buf
    mov x8, #7
    str x8, [sp]                // %d
    fmov d0, #1.5
    str d0, [sp, #8]            // %g, also one 8-byte slot
    mov x0, x19
    mov x1, #64
    cstr x2, "%d %g"
    bl _snprintf
    mov x0, x19
    cstr x1, "7 1.5"
    bl _strcmp
    need w0, wzr, 1
    mov x8, #111                // AAPCS64/Linux style: values in x3, d0. Stack holds decoys.
    str x8, [sp]
    fmov d1, #2.0
    str d1, [sp, #8]
    mov x3, #7
    fmov d0, #1.5
    mov x0, x19
    mov x1, #64
    cstr x2, "%d %g"
    bl _snprintf
    str x19, [sp]
    say "register-style call printed: %s\n"
    mov x0, x19
    cstr x1, "111 2"
    bl _strcmp
    need w0, wzr, 2
    done
.zerofill __DATA,__bss,_buf,64,3
