// TITLE [FILE...]: lines and bytes of each file, or of stdin. A whole command-line tool to start from:
// arguments, 1 MB reads, a NEON kernel, buffered output, errors to stderr, exit code. Replace _work and the print.
// x19 argv  x20 exit code  x21 fd  x22 lines  x23 bytes  x24 name (0 = stdin)  x25 buffer  x26 out start  x27 out end
.macro la r, s
    adrp \r, \s@PAGE
    add  \r, \r, \s@PAGEOFF
.endm
.globl _main
.p2align 4
_main:
    stp  x29, x30, [sp, #-96]!
    mov  x29, sp
    stp  x19, x20, [sp, #16]
    stp  x21, x22, [sp, #32]
    stp  x23, x24, [sp, #48]
    stp  x25, x26, [sp, #64]
    str  x27, [sp, #80]
    add  x19, x1, #8
    mov  w20, #0
    la   x25, L_in
    la   x26, L_out
    mov  x27, x26
    mov  x24, #0
    mov  w21, #0
    cmp  w0, #2
    b.lo L_file                         // no arguments: stdin
L_next:
    ldr  x24, [x19], #8
    cbz  x24, L_done
    mov  x0, x24
    mov  w1, #0                         // O_RDONLY: the mode argument is not read
    bl   _open
    mov  w21, w0
    tbnz w0, #31, L_fail
L_file:
    mov  x22, #0
    mov  x23, #0
L_read:
    mov  w0, w21
    mov  x1, x25
    mov  x2, #0x100000
    bl   _read
    cbz  x0, L_print
    tbnz x0, #63, L_rerr
    add  x23, x23, x0
    mov  x1, x0
    mov  x0, x25
    bl   _work
    add  x22, x22, x0
    b    L_read
L_rerr:
    bl   ___error
    ldr  w8, [x0]
    cmp  w8, #4                         // EINTR: a signal, read again
    b.eq L_read
    bl   L_close
L_fail:
    la   x0, L_stdin
    cmp  x24, #0
    csel x0, x0, x24, eq
    bl   _perror
    mov  w20, #1
    cbz  x24, L_done
    b    L_next
L_print:
    bl   L_close
    mov  x0, x22
    mov  x1, x27
    bl   L_num
    mov  x27, x0
    mov  w8, #' '
    strb w8, [x27], #1
    mov  x0, x23
    mov  x1, x27
    bl   L_num
    mov  x27, x0
    cbz  x24, 2f
    mov  w8, #' '
1:  strb w8, [x27], #1                  // the name: argv strings end in 0, PATH_MAX is 1024
    ldrb w8, [x24], #1
    cbnz w8, 1b
2:  mov  w8, #'\n'
    strb w8, [x27], #1
    sub  x8, x27, x26
    cmp  x8, #0xf000                    // 64 KB buffer: flush while the next line still fits
    b.lo 3f
    mov  x0, x26
    mov  x1, x27
    bl   L_flush
    orr  w20, w20, w0
    mov  x27, x26
3:  cmp  w21, #0
    b.ne L_next
L_done:
    mov  x0, x26
    mov  x1, x27
    bl   L_flush
    orr  w0, w20, w0                    // output lost is a failure too
    ldp  x19, x20, [sp, #16]
    ldp  x21, x22, [sp, #32]
    ldp  x23, x24, [sp, #48]
    ldp  x25, x26, [sp, #64]
    ldr  x27, [sp, #80]
    ldp  x29, x30, [sp], #96
    ret

L_close:                                // keeps stdin open
    cbz  w21, 1f
    mov  w0, w21
    b    _close
1:  ret

L_flush:                                // (start, end): write all of it, a pipe may take less than asked. w0 = 1 on error
    stp  x29, x30, [sp, #-32]!
    mov  x29, sp
    stp  x19, x20, [sp, #16]
    mov  x19, x0
    mov  x20, x1
1:  subs x2, x20, x19
    mov  w0, #0
    b.eq 3f
    mov  w0, #1
    mov  x1, x19
    bl   _write
    tbnz x0, #63, 2f
    add  x19, x19, x0
    b    1b
2:  bl   ___error
    ldr  w8, [x0]
    cmp  w8, #4
    b.eq 1b
    mov  w0, #1
3:  ldp  x19, x20, [sp, #16]
    ldp  x29, x30, [sp], #32
    ret

L_num:                                  // x0 to decimal at x1, returns the end
    mov  x9, #0xcccccccccccccccc        // x / 10 = x * 0xcccccccccccccccd >> 67
    movk x9, #0xcccd
    sub  sp, sp, #32
    add  x10, sp, #32
    mov  w12, #10
1:  umulh x11, x0, x9
    lsr  x11, x11, #3
    msub w8, w11, w12, w0
    add  w8, w8, #'0'
    strb w8, [x10, #-1]!
    mov  x0, x11
    cbnz x0, 1b
    add  x11, sp, #32
2:  ldrb w8, [x10], #1
    strb w8, [x1], #1
    cmp  x10, x11
    b.ne 2b
    mov  x0, x1
    add  sp, sp, #32
    ret

// u64 work(const u8 *p, size_t n): the kernel. Here: bytes equal to '\n'. p has 64 spare bytes after n.
.globl _work
.p2align 6
_work:
    movi v16.16b, #'\n'
    movi v17.2d, #0                     // u64 totals
    mov  x8, #0
    mov  w11, #255
1:  lsr  x9, x1, #6                     // whole 64-byte blocks left
    cbz  x9, 3f
    cmp  x9, x11
    csel x9, x9, x11, lo                // a byte lane holds 255 hits, so at most 255 rounds
    sub  x1, x1, x9, lsl #6
    movi v4.2d, #0
    movi v5.2d, #0
    movi v6.2d, #0
    movi v7.2d, #0
2:  ldp  q0, q1, [x0], #64
    ldp  q2, q3, [x0, #-32]
    cmeq v0.16b, v0.16b, v16.16b
    cmeq v1.16b, v1.16b, v16.16b
    cmeq v2.16b, v2.16b, v16.16b
    cmeq v3.16b, v3.16b, v16.16b
    sub  v4.16b, v4.16b, v0.16b         // a hit is -1
    sub  v5.16b, v5.16b, v1.16b
    sub  v6.16b, v6.16b, v2.16b
    sub  v7.16b, v7.16b, v3.16b
    subs x9, x9, #1
    b.ne 2b
    uaddlp v4.8h, v4.16b
    uadalp v4.8h, v5.16b
    uadalp v4.8h, v6.16b
    uadalp v4.8h, v7.16b                // at most 2040 per lane
    uaddlp v4.4s, v4.8h
    uadalp v17.2d, v4.4s
    b    1b
3:  cbz  x1, 5f
4:  ldrb w9, [x0], #1
    cmp  w9, #'\n'
    cinc x8, x8, eq
    subs x1, x1, #1
    b.ne 4b
5:  addp d17, v17.2d
    fmov x0, d17
    add  x0, x0, x8
    ret

.section __TEXT,__cstring
L_stdin: .asciz "stdin"
.zerofill __DATA,__bss,L_in,0x100040,14
.zerofill __DATA,__bss,L_out,0x10000,14
