# Win64: assembled and linked on macOS, NOT RUN. No CRT. clang --target=x86_64-windows-msvc -c; lld-link /entry:start
.intel_syntax noprefix
.text
.globl start
.seh_proc start
start:                          # entry: rsp = 8 mod 16, like after any call
    push rbx
    .seh_pushreg rbx
    sub rsp, 64                 # 32 shadow + 5th arg + a local. 8+8+64 = 80 = 0 mod 16
    .seh_stackalloc 64
    .seh_endprologue
    mov ecx, -11                # STD_OUTPUT_HANDLE
    call [rip + __imp_GetStdHandle]
    mov rbx, rax
    mov rcx, rbx
    lea rdx, [rip + text]
    mov r8d, offset textlen
    lea r9, [rsp + 48]          # DWORD written
    mov qword ptr [rsp + 32], 0 # 5th argument: first slot above the shadow space
    call [rip + __imp_WriteFile]
    xor ecx, ecx
    call [rip + __imp_ExitProcess]
    int3
.seh_endproc
.section .rdata,"dr"
text: .ascii "hello from hand-made win64\r\n"
.equ textlen, . - text
