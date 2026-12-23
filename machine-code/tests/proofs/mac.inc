// Shared by the macOS proofs. `;` starts a comment in Darwin arm64 asm; `%%` separates statements.
.macro la r, s
    adrp \r, \s@PAGE
    add  \r, \r, \s@PAGEOFF
.endm
.macro cstr r, text:vararg      // \r = pointer to a literal
    .section __TEXT,__cstring,cstring_literals
Lcs\@: .asciz \text
    .text
    la \r, Lcs\@
.endm
.macro enter                    // frame: x19-x28, 64 bytes of outgoing args at sp
    stp x29, x30, [sp, #-96]!
    mov x29, sp
    stp x19, x20, [sp, #16]
    stp x21, x22, [sp, #32]
    stp x23, x24, [sp, #48]
    stp x25, x26, [sp, #64]
    stp x27, x28, [sp, #80]
    sub sp, sp, #64
.endm
.macro leave
    add sp, sp, #64
    ldp x19, x20, [sp, #16]
    ldp x21, x22, [sp, #32]
    ldp x23, x24, [sp, #48]
    ldp x25, x26, [sp, #64]
    ldp x27, x28, [sp, #80]
    ldp x29, x30, [sp], #96
    ret
.endm
.macro say text:vararg          // variadics must already sit at [sp], [sp,8], ...
    cstr x0, \text
    bl _printf
.endm
.macro need a, b, code          // return \code from main unless \a == \b
    cmp \a, \b
    b.eq Lok\@
    mov w0, #\code
    b Lfail
Lok\@:
.endm
.macro done
    mov w0, #0
Lfail:
    leave
.endm
