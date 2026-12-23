// Claim: QoS steers the cluster. BACKGROUND stays on E-cores; USER_INTERACTIVE prefers P-cores (a preference, not a pin).
// Checks core numbers, not speed: under load P-cores throttle to about 2.1 GHz and an E-core can win.
.include "mac.inc"
.globl _main
_main: enter
    mov w0, #0x21
    bl _run
    mov x19, x0
    mov w0, #0x09
    bl _run
    mov x20, x0
    mov x8, #8
    str x8, [sp, #56]
    str xzr, [sp, #48]
    cstr x0, "hw.perflevel1.physicalcpu"
    add x1, sp, #48
    add x2, sp, #56
    mov x3, #0
    mov x4, #0
    bl _sysctlbyname
    ldr x8, [sp, #48]
    mov x9, #-1
    lsl x9, x9, x8              // P-core mask: E-cores are numbered first
    tst x20, x9                 // BACKGROUND: no P-core
    cset w8, ne
    need w8, #0, 1
    tst x19, x9                 // USER_INTERACTIVE: at least one P-core
    cset w8, ne
    need w8, #1, 2
    done
_run: enter                     // w0 = qos class; returns the bitmap of cpus seen; prints the best speed of 6M dependent adds
    mov w19, w0
    mov w1, #0
    bl _pthread_set_qos_class_self_np
    mov x20, #-1
    mov x21, #0                 // bitmap of cpu numbers seen
    mov x22, #60
    mov w0, #20000
    bl _usleep                  // let the scheduler move us
1:  isb
    mrs x23, cntvct_el0
    movz x8, #0x6, lsl #16      // 393216 * 16 adds
2:  .rept 16
    add x9, x9, #1
    .endr
    subs x8, x8, #1
    b.ne 2b
    isb
    mrs x24, cntvct_el0
    sub x24, x24, x23
    cmp x24, x20
    csel x20, x24, x20, lo
    add x0, sp, #56
    bl _pthread_cpu_number_np
    ldr x8, [sp, #56]
    mov x9, #1
    lsl x9, x9, x8
    orr x21, x21, x9
    subs x22, x22, #1
    b.ne 1b
    mrs x8, cntfrq_el0
    ucvtf d0, x8
    ucvtf d1, x20
    movz x8, #0x60, lsl #16     // 6291456 adds
    ucvtf d2, x8
    fmul d0, d0, d2
    fdiv d0, d0, d1
    movz x8, #0xca00
    movk x8, #0x3b9a, lsl #16
    ucvtf d1, x8
    fdiv d0, d0, d1             // GHz if one add per cycle
    stp x19, x21, [sp]
    str d0, [sp, #16]
    say "qos %#x: cpus seen %#llx, dependent add chain %.2f G/s\n"
    mov x0, x21
    leave
