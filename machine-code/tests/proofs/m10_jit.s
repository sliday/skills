// Claims: RWX needs MAP_JIT; write protection is per thread; writing while protected and executing while writable both
// raise SIGBUS; RW->RX mprotect also works in a non-hardened process; skipping the icache flush runs stale code.
.include "mac.inc"
.macro child fn                 // run \fn in a fork, w0 = terminating signal (0 = clean)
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
    mov x0, #0                  // RWX without MAP_JIT
    mov x1, #16384
    mov w2, #7
    mov w3, #0x1002
    mov w4, #-1
    mov x5, #0
    bl _mmap
    mov x19, x0
    bl ___error
    ldr w20, [x0]
    stp x19, x20, [sp]
    say "mmap RWX without MAP_JIT: %p errno %d\n"
    need x19, #-1, 1
    mov x0, #0                  // MAP_JIT = 0x800
    mov x1, #16384
    mov w2, #7
    mov w3, #0x1802
    mov w4, #-1
    mov x5, #0
    bl _mmap
    mov x19, x0
    cmn x0, #1
    cset w8, ne
    need w8, #1, 2              // MAP_FAILED: hardened runtime without allow-jit
    la x8, _page
    str x19, [x8]
    mov w0, #0
    bl _pthread_jit_write_protect_np
    movz w8, #0x0540            // d2800540 mov x0, #42
    movk w8, #0xd280, lsl #16
    movz w9, #0x03c0            // d65f03c0 ret
    movk w9, #0xd65f, lsl #16
    stp w8, w9, [x19]
    mov w0, #1
    bl _pthread_jit_write_protect_np
    mov x0, x19
    mov x1, #8
    bl _sys_icache_invalidate
    blr x19
    need x0, #42, 3
    child _bad_write
    mov w21, w0
    child _bad_exec
    mov w22, w0
    stp x21, x22, [sp]
    say "jit call = 42; write while protected: signal %d; execute while writable: signal %d\n"
    need w21, #10, 4            // SIGBUS
    need w22, #10, 5
    mov x23, #0                 // stale runs without flush
    mov x24, #0
4:  mov w0, #0
    bl _pthread_jit_write_protect_np
    add w10, w24, #1000         // never 42, never repeats: a match can only mean fresh code
    movz w8, #0xd280, lsl #16   // mov x0, #imm16 : imm at bit 5
    orr w8, w8, w10, lsl #5
    str w8, [x19]
    mov w0, #1
    bl _pthread_jit_write_protect_np
    blr x19
    add w10, w24, #1000
    cmp w0, w10
    cinc x23, x23, ne
    add x24, x24, #1
    cmp x24, #2000
    b.lt 4b
    stp x23, x24, [sp]
    say "stale executions without sys_icache_invalidate: %lld of %lld\n"
    cmp x23, #0
    cset w8, ne
    need w8, #1, 8
    mov x0, #0                  // W^X by mprotect, no MAP_JIT
    mov x1, #16384
    mov w2, #3
    mov w3, #0x1002
    mov w4, #-1
    mov x5, #0
    bl _mmap
    mov x20, x0
    movz w8, #0x00e0            // mov x0, #7
    movk w8, #0xd280, lsl #16
    movz w9, #0x03c0
    movk w9, #0xd65f, lsl #16
    stp w8, w9, [x20]
    mov x0, x20
    mov x1, #16384
    mov w2, #5
    bl _mprotect
    mov w21, w0
    mov x0, x20
    mov x1, #8
    bl _sys_icache_invalidate
    str x21, [sp]
    say "mprotect RW->RX = %d\n"
    need w21, wzr, 6
    blr x20
    need x0, #7, 7
    done
_bad_write:
    la x8, _page
    ldr x8, [x8]
    str wzr, [x8]
    ret
_bad_exec:
    stp x29, x30, [sp, #-16]!
    mov w0, #0
    bl _pthread_jit_write_protect_np
    la x8, _page
    ldr x8, [x8]
    blr x8
    ldp x29, x30, [sp], #16
    ret
.zerofill __DATA,__bss,_page,8,3
