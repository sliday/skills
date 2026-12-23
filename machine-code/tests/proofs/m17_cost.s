.include "mac.inc"
.include "objc.inc"
// Prices a frame loop pays. Minimum of 2000 batches of 100 calls; loop overhead included.
.macro bench name, cnt:req, body:vararg
    mov x20, #-1
    mov x21, #2000
1:  isb
    mrs x22, cntvct_el0
    mov x23, #\cnt
2:  \body
    subs x23, x23, #1
    b.ne 2b
    isb
    mrs x24, cntvct_el0
    sub x24, x24, x22
    cmp x24, x20
    csel x20, x24, x20, lo
    subs x21, x21, #1
    b.ne 1b
    ucvtf d0, x20
    mov x8, #\cnt
    ucvtf d1, x8
    fdiv d0, d0, d1
    str d0, [sp]
    say "\name %.2f ns\n"
.endm
.macro raw
    mov x16, #20
    svc #0x80
.endm
.macro sendd
    mov x0, x19
    msg "hash"
.endm
.macro reg
    cstr x0, "hash"
    bl _sel_registerName
.endm
.macro tog
    mov w0, #0
    bl _pthread_jit_write_protect_np
    mov w0, #1
    bl _pthread_jit_write_protect_np
.endm
.macro flush
    mov x0, x25
    mov x1, #64
    bl _sys_icache_invalidate
.endm
.globl _main
_main: enter
    mov w0, #0x21
    mov w1, #0
    bl _pthread_set_qos_class_self_np
    class x0, NSObject
    msg "new"
    mov x19, x0
    la x25, _main
    bench "svc getpid", 100, raw
    bench "libSystem getpid", 100, bl _getpid
    bench "mach_absolute_time", 100, bl _mach_absolute_time
    bench "msgSend hash", 100, sendd
    bench "sel_registerName", 100, reg
    bench "jit toggle pair", 100, tog
    bench "icache inval 64B", 100, flush
    done
