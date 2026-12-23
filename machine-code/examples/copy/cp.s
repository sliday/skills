// void cp(u8 *d, const u8 *s, size n): no overlap. Two copies that meet in the middle for 1 to 64 bytes, then a 64 B loop.
// On an M4 it beats `memcpy` up to 128 bytes and ties above: paste the arm for your size, call the library from 256 up.
.globl _cp
.p2align 6
_cp:
    add x8, x1, x2
    add x9, x0, x2
    cmp x2, #16
    b.lo 1f
    cmp x2, #32
    b.hi 2f
    ldr q0, [x1]
    ldur q1, [x8, #-16]
    str q0, [x0]
    stur q1, [x9, #-16]
    ret
1:  tbz x2, #3, 3f
    ldr x3, [x1]
    ldur x4, [x8, #-8]
    str x3, [x0]
    stur x4, [x9, #-8]
    ret
3:  tbz x2, #2, 4f
    ldr w3, [x1]
    ldur w4, [x8, #-4]
    str w3, [x0]
    stur w4, [x9, #-4]
    ret
4:  cbz x2, 5f
    lsr x5, x2, #1
    ldrb w3, [x1]
    ldrb w4, [x1, x5]
    ldurb w6, [x8, #-1]
    strb w3, [x0]
    strb w4, [x0, x5]
    sturb w6, [x9, #-1]
5:  ret
2:  cmp x2, #64
    b.hi 6f
    ldp q0, q1, [x1]
    ldp q2, q3, [x8, #-32]
    stp q0, q1, [x0]
    stp q2, q3, [x9, #-32]
    ret
6:  ldp q4, q5, [x8, #-64]
    ldp q6, q7, [x8, #-32]
    sub x2, x2, #64
7:  ldp q0, q1, [x1], #64
    ldp q2, q3, [x1, #-32]
    subs x2, x2, #64
    stp q0, q1, [x0], #64
    stp q2, q3, [x0, #-32]
    b.hi 7b
    stp q4, q5, [x9, #-64]
    stp q6, q7, [x9, #-32]
    ret
