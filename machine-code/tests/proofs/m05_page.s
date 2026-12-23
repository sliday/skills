// Claim: the page is 16384 bytes. 4K-granular mprotect fails.
.include "mac.inc"
.globl _main
_main: enter
    bl _getpagesize
    mov w19, w0
    mov x0, #0
    mov x1, #32768
    mov w2, #3
    mov w3, #0x1002             // MAP_ANON|MAP_PRIVATE
    mov w4, #-1
    mov x5, #0
    bl _mmap
    mov x20, x0
    add x0, x20, #4, lsl #12    // base+16384
    mov x1, #4096               // length rounds up
    mov w2, #0
    bl _mprotect
    mov w21, w0
    add x0, x20, #1, lsl #12    // base+4096
    mov x1, #4096
    mov w2, #0
    bl _mprotect
    mov w22, w0
    bl ___error
    ldr w23, [x0]
    stp x19, x21, [sp]
    stp x22, x23, [sp, #16]
    say "page %d; mprotect(+16K) = %d; mprotect(+4K) = %d errno %d\n"
    mov w8, #16384
    need w19, w8, 1
    need w21, wzr, 2
    need w23, #22, 3            // EINVAL
    done
