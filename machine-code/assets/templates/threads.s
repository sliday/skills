// TITLE: one job on all performance cores. A whole program to start from: it times one P-core against all of them
// and fails if the totals differ. The job here: points of the Mandelbrot set, counted by row. Replace _work and ROWS.
// What makes it scale:
//   chunks: each worker takes the next row from a counter (ldadd), so slow rows do not leave cores idle
//   no shared line: the counter has 128 bytes alone, each worker keeps its sum in a register and returns it
//   QoS USER_INTERACTIVE: the scheduler prefers P-cores. Make a chunk 2 us or longer (tuning reference, chunk size)
.equ ROWS, 1024
.equ COLS, 1024
.equ ITER, 1000
.equ MAXT, 64
.macro la r, s
    adrp \r, \s@PAGE
    add  \r, \r, \s@PAGEOFF
.endm
.text
// _work: w0 chunk -> x0 result. Leaf; changes x0-x7, v0-v31 (d8, d9 kept). 16 points at a time, 4 independent chains.
.macro step zr, zi, cr, cnt, t, m
    fmul  \t\().4s, \zi\().4s, \zi\().4s
    fmul  \zi\().4s, \zi\().4s, \zr\().4s
    fmul  \m\().4s, \zr\().4s, \zr\().4s
    fadd  \zi\().4s, \zi\().4s, \zi\().4s
    fsub  \zr\().4s, \m\().4s, \t\().4s
    fadd  \m\().4s, \m\().4s, \t\().4s
    fadd  \zi\().4s, \zi\().4s, v8.4s
    fadd  \zr\().4s, \zr\().4s, \cr\().4s
    fcmge \m\().4s, v9.4s, \m\().4s         // -1 while |z|^2 <= 4
    sub   \cnt\().4s, \cnt\().4s, \m\().4s
.endm
.p2align 6
_work:
    stp  d8, d9, [sp, #-16]!
    adr  x4, L_k
    ldp  s16, s17, [x4]                     // step, top
    ucvtf s18, w0
    fmadd s8, s18, s16, s17
    dup  v8.4s, v8.s[0]                     // ci of the row
    fmov v9.4s, #4.0
    mov  x0, #0
    mov  w1, #0                             // column
1:  dup  v24.4s, w1
    ldp  q25, q26, [x4, #16]                // 0..7
    ldp  q27, q28, [x4, #48]                // 8..15
    ldp  s29, s30, [x4]
    ldr  s31, [x4, #8]                      // left
    dup  v31.4s, v31.s[0]
    mov  v16.16b, v31.16b
    mov  v17.16b, v31.16b
    mov  v18.16b, v31.16b
    mov  v19.16b, v31.16b
.macro col c, i
    add   \i\().4s, \i\().4s, v24.4s
    ucvtf \i\().4s, \i\().4s
    fmla  \c\().4s, \i\().4s, v29.s[0]
.endm
    col  v16, v25
    col  v17, v26
    col  v18, v27
    col  v19, v28
.irp r, 0, 1, 2, 3, 4, 5, 6, 7, 20, 21, 22, 23
    movi v\r\().2d, #0
.endr
    mov  w2, #ITER
2:  step v0, v4, v16, v20, v24, v28
    step v1, v5, v17, v21, v25, v29
    step v2, v6, v18, v22, v26, v30
    step v3, v7, v19, v23, v27, v31
    orr  v28.16b, v28.16b, v29.16b
    orr  v30.16b, v30.16b, v31.16b
    orr  v28.16b, v28.16b, v30.16b
    umaxp v28.4s, v28.4s, v28.4s
    fmov x3, d28
    cbz  x3, 3f                             // all 16 points left the circle
    subs w2, w2, #1
    b.ne 2b
3:  add  v20.4s, v20.4s, v21.4s
    add  v22.4s, v22.4s, v23.4s
    add  v20.4s, v20.4s, v22.4s
    uaddlv d20, v20.4s
    fmov x3, d20
    add  x0, x0, x3
    add  w1, w1, #16
    cmp  w1, #COLS
    b.lo 1b
    ldp  d8, d9, [sp], #16
    ret
.p2align 4
L_k: .float 0.00244140625, -1.25, -2.0, 0   // 2.5 / 1024, top, left
    .long 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15

// worker: takes chunks until none is left, returns its sum as the thread result
.p2align 4
_worker:
    stp  x29, x30, [sp, #-32]!
    mov  x29, sp
    stp  x19, x20, [sp, #16]
    mov  x19, #0
    la   x20, L_row
1:  mov  x0, #1
    ldadd x0, x0, [x20]                     // relaxed is enough: join orders the results
    cmp  x0, #ROWS
    b.hs 2f
    bl   _work
    add  x19, x19, x0
    b    1b
2:  mov  x0, x19
    ldp  x19, x20, [sp, #16]
    ldp  x29, x30, [sp], #32
    ret

// run: w0 threads (this one included) -> x0 total, x1 nanoseconds
_run:
    stp  x29, x30, [sp, #-128]!
    mov  x29, sp
    stp  x19, x20, [sp, #16]
    stp  x21, x22, [sp, #32]
    str  x23, [sp, #48]
    sub  w19, w0, #1                        // helpers
    la   x20, L_tid
    la   x8, L_row
    str  xzr, [x8]
    add  x0, sp, #56                        // pthread_attr_t, 64 bytes
    bl   _pthread_attr_init
    add  x0, sp, #56
    mov  w1, #0x21                          // USER_INTERACTIVE
    mov  w2, #0
    bl   _pthread_attr_set_qos_class_np
    mov  w0, #8                             // CLOCK_UPTIME_RAW
    bl   _clock_gettime_nsec_np
    mov  x23, x0
    mov  w21, #0
1:  cmp  w21, w19
    b.hs 2f
    add  x0, x20, w21, uxtw #3
    add  x1, sp, #56
    adr  x2, _worker
    mov  x3, #0
    bl   _pthread_create
    cbnz w0, 2f                             // no more threads: the ones we have do all the work
    add  w21, w21, #1
    b    1b
2:  mov  x0, #0
    bl   _worker
    mov  x22, x0
3:  cbz  w21, 4f
    sub  w21, w21, #1
    ldr  x0, [x20, w21, uxtw #3]
    add  x1, sp, #120
    bl   _pthread_join
    ldr  x8, [sp, #120]
    add  x22, x22, x8
    b    3b
4:  mov  w0, #8
    bl   _clock_gettime_nsec_np
    sub  x23, x0, x23
    add  x0, sp, #56
    bl   _pthread_attr_destroy
    mov  x0, x22
    mov  x1, x23
    ldr  x23, [sp, #48]
    ldp  x21, x22, [sp, #32]
    ldp  x19, x20, [sp, #16]
    ldp  x29, x30, [sp], #128
    ret

.globl _main
_main:
    stp  x29, x30, [sp, #-112]!
    mov  x29, sp
    stp  x19, x20, [sp, #16]
    stp  x21, x22, [sp, #32]
    str  x23, [sp, #48]
    mov  w0, #0x21
    mov  w1, #0
    bl   _pthread_set_qos_class_self_np
    mov  x8, #4
    stp  xzr, x8, [sp, #56]
    adr  x0, L_pcores
    add  x1, sp, #56
    add  x2, sp, #64
    mov  x3, #0
    mov  x4, #0
    bl   _sysctlbyname
    ldr  w19, [sp, #56]
    cmp  w19, #0                            // sysctl failed: one thread
    csinc w19, w19, wzr, ne
    mov  w8, #MAXT
    cmp  w19, w8
    csel w19, w19, w8, lo
    mov  w0, #1
    bl   _run
    mov  x20, x0
    mov  x21, x1
    mov  w0, w19
    bl   _run
    mov  x22, x0
    mov  x23, x1
    movz x8, #0x4240                        // 1e6 ns in a ms
    movk x8, #0xf, lsl #16
    ucvtf d3, x8
    ucvtf d0, x21
    ucvtf d1, x23
    fdiv d2, d0, d1
    fdiv d0, d0, d3
    fdiv d1, d1, d3
    sub  sp, sp, #48
    str  x22, [sp]                          // variadic arguments go to the stack on Darwin
    str  d0, [sp, #8]
    str  x19, [sp, #16]
    stp  d1, d2, [sp, #24]
    adr  x0, L_fmt
    bl   _printf
    add  sp, sp, #48
    cmp  x20, x22
    cset w0, ne                             // exit 1 if the threads lost work
    ldr  x23, [sp, #48]
    ldp  x21, x22, [sp, #32]
    ldp  x19, x20, [sp, #16]
    ldp  x29, x30, [sp], #112
    ret
L_pcores: .asciz "hw.perflevel0.physicalcpu"
L_fmt: .asciz "total %llu: one P-core %.1f ms, %d P-cores %.1f ms, %.1fx\n"
.zerofill __DATA, __bss, L_row, 128, 7
.zerofill __DATA, __bss, L_tid, 8 * MAXT, 7
