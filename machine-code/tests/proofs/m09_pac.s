// Claim: in a plain arm64 process PAC sign/auth instructions leave pointers alone, and indirect branches need no BTI pad.
.include "mac.inc"
.globl _main
_main: enter
    la x19, _target
    mov x20, x19
    mov x21, #0x1234
    pacia x20, x21
    mov x22, x19
    pacda x22, x21
    mov x23, x19
    pacib x23, x21
    mov x24, x19
    autia x24, x21              // would corrupt/fault with live keys
    pacga x25, x19, x21
    stp x19, x20, [sp]
    stp x22, x23, [sp, #16]
    stp x24, x25, [sp, #32]
    say "raw %#llx pacia %#llx pacda %#llx pacib %#llx autia %#llx pacga %#llx\n"
    need x19, x20, 1
    need x19, x22, 2
    need x19, x23, 3
    need x19, x24, 4
    blr x19
    need w0, #5, 5
    done
_target: mov w0, #5             // no bti c here
    ret
