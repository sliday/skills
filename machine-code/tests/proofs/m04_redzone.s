// Claim: 128 bytes below sp survive a signal handler on the same stack. Byte 129 and below do not have to.
.include "mac.inc"
.globl _main
_main: enter
    la x8, _handler
    str x8, [sp]
    str xzr, [sp, #8]
    mov w0, #30                 // SIGUSR1
    mov x1, sp
    mov x2, #0
    bl _sigaction
    mov x16, #20                // getpid, raw: no stack use
    svc #0x80
    mov x21, x0
    mov x19, #0x5a5a
    mov x9, #0
1:  sub x10, sp, #8
    sub x10, x10, x9
    str x19, [x10]
    add x9, x9, #8
    cmp x9, #8192
    b.lt 1b
    mov x0, x21
    mov x1, #30
    mov x2, #1
    mov x16, #37                // kill(self, SIGUSR1)
    svc #0x80
    mov x9, #0                  // first damaged offset
2:  sub x10, sp, #8
    sub x10, x10, x9
    ldr x11, [x10]
    cmp x11, x19
    b.ne 3f
    add x9, x9, #8
    cmp x9, #8192
    b.lt 2b
3:  mov x20, x9
    la x8, _hits
    ldr x22, [x8]
    stp x22, x20, [sp]
    say "handler ran %lld time(s); intact bytes below sp: %lld\n"
    need x22, #1, 1
    need x20, #128, 2
    done
_handler:
    la x8, _hits
    ldr x9, [x8]
    add x9, x9, #1
    str x9, [x8]
    ret
.zerofill __DATA,__bss,_hits,8,3
