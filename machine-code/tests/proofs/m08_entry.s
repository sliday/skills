// Claim: LC_MAIN enters like a C function: x0 argc, x1 argv, x2 envp, x3 apple[]; returning exits with w0.
.include "mac.inc"
.globl _entry                   // any name: ld -e _entry
_entry: enter
    mov x19, x3
    mov x20, x0
    tst x29, #15
    cset w21, ne
    ldr x22, [x3]
    stp x20, x22, [sp]
    ldr x8, [x1]
    str x8, [sp, #16]
    say "argc %d apple[0] %s argv[0] %s\n"
    mov x0, x22
    cstr x1, "executable_path="
    mov x2, #16
    bl _strncmp
    need w0, wzr, 1
    need w21, wzr, 2
    need x20, #3, 3
    mov w0, #42
    b Lfail
Lfail: leave
