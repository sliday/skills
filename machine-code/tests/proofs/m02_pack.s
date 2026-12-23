// Claim: fixed stack args are packed to natural size (AAPCS64 uses 8-byte slots), and the caller extends narrow ints.
.include "mac.inc"
.globl _main
_main: enter
    mov w8, #1
    strb w8, [sp]               // char  a at sp+0
    mov w8, #2
    strh w8, [sp, #2]           // short b at sp+2
    mov w8, #3
    str w8, [sp, #4]            // int   c at sp+4
    mov w8, #4
    strb w8, [sp, #8]           // char  d at sp+8
    bl _nine                    // C callee: a + 10b + 100c + 1000d
    mov w19, w0
    str x19, [sp]
    say "packed sum %d\n"
    mov w8, #4321
    need w19, w8, 1
    mov w0, #0x1ff              // not extended: callee trusts bits 8-31
    bl _widen
    mov w19, w0
    str x19, [sp]
    say "widen(signed char 0x1ff) = %d\n"
    need w19, #511, 2
    done
