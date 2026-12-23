// Claim: raw syscalls work in a dynamic binary: number in x16, svc #0x80, error = carry set + positive errno in x0.
.include "mac.inc"
.globl _main
_main: enter
    mov x0, #1
    cstr x1, "raw write\n"
    mov x2, #10
    mov x16, #4
    svc #0x80
    need x0, #10, 1
    mov x0, #-1
    mov x16, #6                 // close(-1)
    svc #0x80
    cset w19, cs
    mov x20, x0
    mov x16, #-28               // mach trap: task_self_trap (negative numbers)
    svc #0x80
    mov x21, x0
    adrp x8, _mach_task_self_@GOTPAGE
    ldr x8, [x8, _mach_task_self_@GOTPAGEOFF]
    ldr w22, [x8]
    mov x1, #0x77
    mov x16, #20                // getpid writes x1 too
    svc #0x80
    mov x23, x1
    stp x19, x20, [sp]
    stp x21, x22, [sp, #16]
    str x23, [sp, #32]
    say "close(-1): carry %d x0 %d; trap -28 %#x, mach_task_self_ %#x; x1 after getpid %#llx (was 0x77)\n"
    need w19, #1, 2
    need x20, #9, 3             // EBADF
    need w21, w22, 4
    done
