// Claim: x18 is not yours. The kernel clears it on return to user mode.
.include "mac.inc"
.globl _main
_main: enter
    mov x19, #0                 // times lost across a sleep
    mov x20, #100
1:  movz x18, #0xbeef
    mov w0, #200
    bl _usleep
    mov x21, #0xbeef
    cmp x18, x21
    cinc x19, x19, ne
    subs x20, x20, #1
    b.ne 1b
    mov x22, #0                 // times lost in pure user code (timer interrupts)
    mov x20, #20
2:  movz x18, #0xbeef
    movz x8, #0x100, lsl #16
3:  subs x8, x8, #1
    b.ne 3b
    cmp x18, x21
    cinc x22, x22, ne
    subs x20, x20, #1
    b.ne 2b
    mov x23, x18
    stp x19, x22, [sp]
    str x23, [sp, #16]
    say "x18 lost: %lld/100 across usleep, %lld/20 in 16M-iteration loops without any call; last value %#llx\n"
    need x19, #100, 1
    done
