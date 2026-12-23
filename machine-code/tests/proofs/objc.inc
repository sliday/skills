// Objective-C from asm. Classes and selectors are cached by dyld: one load each at run time.
.macro class r, name            // \r = Class. ld turns classrefs into GOT loads anyway, so load the GOT slot
    adrp \r, _OBJC_CLASS_$_\name@GOTPAGE
    ldr  \r, [\r, _OBJC_CLASS_$_\name@GOTPAGEOFF]
.endm
.macro msg text:vararg          // [x0 text args...]; loads x1 and calls. Clobbers x16, x17 + all caller-saved
    .section __TEXT,__objc_methname,cstring_literals
Lmn\@: .asciz \text
    .section __DATA,__objc_selrefs,literal_pointers,no_dead_strip
    .p2align 3
Lsr\@: .quad Lmn\@
    .text
    adrp x1, Lsr\@@PAGE
    ldr  x1, [x1, Lsr\@@PAGEOFF]
    bl   _objc_msgSend
.endm
.macro nsstr r, text:vararg     // constant NSString, no call needed
    .section __TEXT,__cstring,cstring_literals
Lns\@: .asciz \text
Lne\@:
    .section __DATA,__cfstring
    .p2align 3
Lcf\@: .quad ___CFConstantStringClassReference
    .quad 0x7c8
    .quad Lns\@
    .quad Lne\@ - Lns\@ - 1
    .text
    la \r, Lcf\@
.endm
.section __DATA,__objc_imageinfo,regular,no_dead_strip
    .long 0, 0x40               // without this section dyld never registers the selrefs
.text
