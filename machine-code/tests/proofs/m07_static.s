// Claim: a static (no dyld) arm64 executable is SIGKILLed by the kernel. Link: ld -static -e _start
.globl _start
.p2align 2
_start: mov x0, #0
    mov x16, #1
    svc #0x80
