// Claim: mrs cntvct_el0 works in user mode; scale by cntfrq_el0, not by hw.tbfrequency from memory.
.include "mac.inc"
.globl _main
_main: enter
    mrs x19, cntfrq_el0
    la x0, _tb
    bl _mach_timebase_info
    isb
    mrs x20, cntvct_el0
    mov w0, #50000
    bl _usleep
    isb
    mrs x21, cntvct_el0
    sub x21, x21, x20
    mov x22, #-1                // smallest nonzero step
    mov x23, #20000
1:  mrs x8, cntvct_el0
2:  mrs x9, cntvct_el0
    subs x9, x9, x8
    b.eq 2b
    cmp x9, x22
    csel x22, x9, x22, lo
    subs x23, x23, #1
    b.ne 1b
    la x8, _tb
    ldp w9, w10, [x8]
    stp x19, x9, [sp]
    stp x10, x21, [sp, #16]
    str x22, [sp, #32]
    say "cntfrq %lld timebase %u/%u ticks in usleep(50000) %lld smallest step %lld\n"
    mov x8, #20                 // 50 ms must be at least cntfrq/20 ticks
    udiv x8, x19, x8
    cmp x21, x8
    cset w9, hs
    need w9, #1, 1
    done
.zerofill __DATA,__bss,_tb,8,3
