// TITLE X C0 C1 ...: ((C0 * X + C1) * X + C2) ... by code that this program writes at run time.
// The shape of any specialiser: known values become immediates, known zeros and loop tests vanish. Edit L_gen (what to emit).
// It prints the words it made: paste them after `mc dis`. Signed programs with the hardened runtime need allow-jit.
// x19 argv  x20 argc  x21 code start  x22 code end  x23 index  x24 bytes mapped
.macro la r, s
    adrp \r, \s@PAGE
    add  \r, \r, \s@PAGEOFF
.endm
.macro word r, v                        // one instruction word, whole, in a register
    movz \r, #(\v & 0xffff)
    movk \r, #(\v >> 16), lsl #16
.endm
.globl _main
.p2align 4
_main:
    stp  x29, x30, [sp, #-64]!
    mov  x29, sp
    stp  x19, x20, [sp, #16]
    stp  x21, x22, [sp, #32]
    stp  x23, x24, [sp, #48]
    mov  x19, x1
    sxtw x20, w0
    cmp  w0, #3
    b.lt L_usage
    mov  w9, #20                        // at most 5 words for each argument
    mul  x24, x20, x9
    mov  x9, #0x403f
    add  x24, x24, x9
    and  x24, x24, #~0x3fff             // whole 16K pages
    mov  x0, #0
    mov  x1, x24
    mov  w2, #7                         // read | write | execute
    mov  w3, #0x1802                    // MAP_PRIVATE | MAP_ANON | MAP_JIT
    mov  w4, #-1
    mov  x5, #0
    bl   _mmap
    cmn  x0, #1
    b.eq L_nomap
    mov  x21, x0
    mov  w0, #0
    bl   _pthread_jit_write_protect_np  // this thread may write, not run
    mov  x0, x21
    mov  x1, x19
    mov  x2, x20
    bl   L_gen
    mov  x22, x0
    mov  w0, #1
    bl   _pthread_jit_write_protect_np  // run, not write
    mov  x0, x21
    sub  x1, x22, x21
    bl   _sys_icache_invalidate         // without this the core can run stale words
    sub  x9, x22, x21
    lsr  x9, x9, #2
    la   x0, L_count
    str  x9, [sp, #-16]!                // variadic arguments go on the stack
    bl   _printf
    add  sp, sp, #16
    mov  x23, x21
1:  ldr  w9, [x23], #4
    la   x0, L_hex
    str  x9, [sp, #-16]!
    bl   _printf
    add  sp, sp, #16
    cmp  x23, x22
    b.ne 1b
    ldr  x0, [x19, #8]
    mov  x1, #0
    mov  w2, #0
    bl   _strtoll
    blr  x21                            // the new function: x0 = X in, result out
    str  x0, [sp, #-16]!
    la   x0, L_result
    bl   _printf
    add  sp, sp, #16
    mov  w0, #0
L_out:
    ldp  x19, x20, [sp, #16]
    ldp  x21, x22, [sp, #32]
    ldp  x23, x24, [sp, #48]
    ldp  x29, x30, [sp], #64
    ret
L_nomap:
    la   x0, L_mmap
    bl   _perror
    mov  w0, #1
    b    L_out
L_usage:
    la   x0, L_use
    bl   _puts
    mov  w0, #2
    b    L_out

// gen(x0 where to write, x1 argv, x2 argc) -> x0 end. The function it writes: x0 = X, x1 = sum, x2 = coefficient.
L_gen:
    stp  x29, x30, [sp, #-48]!
    mov  x29, sp
    stp  x19, x20, [sp, #16]
    str  x21, [sp, #32]
    mov  x21, x0
    add  x19, x1, #16                   // next coefficient
    add  x20, x1, x2, lsl #3            // end of argv
    ldr  x0, [x19], #8
    mov  x1, #0
    mov  w2, #0
    bl   _strtoll
    mov  x1, x0
    mov  x0, x21
    mov  w2, #1
    bl   L_imm                          // x1 = C0
    mov  x21, x0
1:  cmp  x19, x20
    b.hs 3f
    ldr  x0, [x19], #8
    mov  x1, #0
    mov  w2, #0
    bl   _strtoll
    cbz  x0, 2f
    mov  x1, x0
    mov  x0, x21
    mov  w2, #2
    bl   L_imm                          // x2 = Ci
    mov  x21, x0
    word w9, 0x9b000821                 // madd x1, x1, x0, x2
    str  w9, [x21], #4
    b    1b
2:  word w9, 0x9b007c21                 // mul x1, x1, x0: a zero costs no constant
    str  w9, [x21], #4
    b    1b
3:  word w9, 0xaa0103e0                 // mov x0, x1
    word w10, 0xd65f03c0                // ret
    stp  w9, w10, [x21], #8
    mov  x0, x21
    ldp  x19, x20, [sp, #16]
    ldr  x21, [sp, #32]
    ldp  x29, x30, [sp], #48
    ret
L_imm:                                  // (x0 where to write, x1 value, w2 register) -> x0 end. movz, then a movk for each half that is not 0
    word w9, 0xd2800000                 // movz x0, #0: hw is bits 22:21, imm16 is 20:5, rd is 4:0
    word w10, 0xf2800000                // movk
    orr  w9, w9, w2
    orr  w10, w10, w2
    and  w11, w1, #0xffff
    orr  w9, w9, w11, lsl #5
    str  w9, [x0], #4
    mov  w12, #1
1:  lsr  x1, x1, #16
    and  w11, w1, #0xffff
    cbz  w11, 2f
    orr  w9, w10, w11, lsl #5
    orr  w9, w9, w12, lsl #21
    str  w9, [x0], #4
2:  add  w12, w12, #1
    cbnz x1, 1b
    ret

.section __TEXT,__cstring,cstring_literals
L_count:  .asciz "%lld words:"
L_hex:    .asciz " %08x"
L_result: .asciz "\n%lld\n"
L_mmap:   .asciz "mmap"
L_use:    .asciz "usage: TITLE X C0 [C1 ...]    prints ((C0 * X + C1) * X + ...)"
