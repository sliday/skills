// Claims: CGRect travels in d0-d3 both ways; 16-byte int structs return in x0,x1; larger non-HFA structs return
// through x8 and are passed by pointer; arm64 has no _stret entry point.
.include "mac.inc"
.include "objc.inc"
.globl _main
_main: enter
    bl _objc_autoreleasePoolPush
    mov x19, x0
    class x0, NSValue           // +[NSValue valueWithRect:] CGRect {1,2,3,4}
    fmov d0, #1.0
    fmov d1, #2.0
    fmov d2, #3.0
    fmov d3, #4.0
    msg "valueWithRect:"
    mov x20, x0
    movi d0, #0
    movi d1, #0
    movi d2, #0
    movi d3, #0
    mov x0, x20
    msg "rectValue"
    stp d0, d1, [sp]
    stp d2, d3, [sp, #16]
    fmov d4, #4.0
    fcmp d3, d4
    cset w21, eq
    say "rectValue -> d0-d3 = %g %g %g %g\n"
    need w21, #1, 1
    nsstr x0, "hello machine code"
    nsstr x2, "machine"
    msg "rangeOfString:"
    mov x21, x0
    mov x22, x1
    stp x21, x22, [sp]
    say "NSRange -> x0 %lld x1 %lld\n"
    need x21, #6, 2
    need x22, #7, 3
    class x0, NSProcessInfo
    msg "processInfo"
    la x8, _ver                 // 24-byte struct: caller passes the result buffer in x8
    msg "operatingSystemVersion"
    la x8, _ver
    ldp x9, x10, [x8]
    ldr x11, [x8, #16]
    mov x23, x9
    stp x9, x10, [sp]
    str x11, [sp, #16]
    say "NSOperatingSystemVersion via x8 = %lld.%lld.%lld\n"
    cmp x23, #11
    cset w23, ge
    need w23, #1, 4
    mov x0, x19
    bl _objc_autoreleasePoolPop
    done
.zerofill __DATA,__bss,_ver,24,3
