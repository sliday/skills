# Linux x86-64: the whole ELF file, header included. clang --target=x86_64-linux-gnu -c, then elf_text.py
.intel_syntax noprefix
.text
base:
    .byte 0x7f,'E','L','F',2,1,1,0, 0,0,0,0,0,0,0,0
    .word 2, 62
    .long 1
    .quad 0x400000 + start - base
    .quad 64, 0
    .long 0
    .word 64, 56, 1, 0, 0, 0
    .long 1, 5
    .quad 0, 0x400000, 0x400000, end - base, end - base, 0x1000
.macro say text, reg            # keeps every register
    push rdi
    push rsi
    mov rsi, \reg
    lea rdi, [rip + Ls\@]
    jmp Lg\@
Ls\@: .asciz "\text=0x"
Lg\@: call sayhex
    pop rsi
    pop rdi
.endm
.macro want cc, code
    j\cc Lw\@
    mov edi, \code
    jmp exit
Lw\@:
.endm
start:
    mov rbx, rsp                # rsp is 16-aligned here, unlike after a call
    test spl, 15
    want z, 1
    mov rax, [rbx]
    lea rdi, [rbx + rax*8 + 16]
1:  mov rax, [rdi]
    add rdi, 8
    test rax, rax
    jnz 1b
    xor r12d, r12d              # vDSO
    xor r13d, r13d              # HWCAP
2:  mov rax, [rdi]
    mov rdx, [rdi + 8]
    add rdi, 16
    cmp rax, 33
    cmove r12, rdx
    cmp rax, 16
    cmove r13, rdx
    test rax, rax
    jnz 2b
    say "AT_SYSINFO_EHDR", r12
    say "AT_HWCAP_cpuid1_edx", r13
    # syscall clobbers rcx and r11, error is -errno in rax
    mov rcx, 0x1111
    mov r11, 0x1111
    mov rdi, -1
    mov eax, 3                  # close
    syscall
    mov r14, rcx
    mov r15, r11
    mov rbp, rax
    say "close(-1)", rbp
    say "rcx_after", r14
    say "r11_after", r15
    cmp rbp, -9
    want e, 2
    cmp r14, 0x1111
    want ne, 3
    # red zone: 128 bytes under rsp survive a signal
    sub rsp, 64
    lea rax, [rip + handler]
    mov [rsp], rax
    mov qword ptr [rsp + 8], 0x04000000   # SA_RESTORER is mandatory on x86-64
    lea rax, [rip + restorer]
    mov [rsp + 16], rax
    mov qword ptr [rsp + 24], 0
    mov edi, 10
    mov rsi, rsp
    xor edx, edx
    mov r10d, 8                 # 4th argument in r10, not rcx
    mov eax, 13
    syscall
    test rax, rax
    want z, 4
    mov eax, 39
    syscall
    mov edi, eax
    xor ecx, ecx
    mov r8d, 0x5a5a
3:  mov rdx, rcx
    neg rdx
    mov [rsp + rdx - 8], r8
    add ecx, 8
    cmp ecx, 4096
    jl 3b
    mov esi, 10
    mov eax, 62
    syscall
    xor ecx, ecx
4:  mov rdx, rcx
    neg rdx
    cmp [rsp + rdx - 8], r8
    jne 5f
    add ecx, 8
    cmp ecx, 4096
    jl 4b
5:  mov r14, rcx
    add rsp, 64
    say "intact_bytes_below_rsp_after_signal", r14
    cmp r14, 128
    want ge, 5
    # features: OSXSAVE, then XCR0, then leaf 7. Never AVX from the CPUID bit alone
    mov eax, 1
    xor ecx, ecx
    cpuid
    mov r14d, ecx
    bt r14d, 27
    jnc 6f
    xor ecx, ecx
    xgetbv
    mov r15d, eax
    say "xcr0", r15
6:  mov eax, 7
    xor ecx, ecx
    cpuid
    mov r15d, ebx
    say "leaf1_ecx", r14
    say "leaf7_ebx", r15
    xor edi, edi
exit: mov eax, 231
    syscall
handler: ret
restorer: mov eax, 15           # rt_sigreturn
    syscall
sayhex:                         # rdi label, rsi value
    push rax
    push rcx
    push rdx
    push r8
    push r11
    sub rsp, 128
    mov r8, rsp
1:  mov al, [rdi]
    inc rdi
    test al, al
    jz 2f
    mov [r8], al
    inc r8
    jmp 1b
2:  xor ecx, ecx
    bsr rcx, rsi
    and ecx, 60
3:  mov rax, rsi
    shr rax, cl
    and eax, 15
    cmp al, 10
    lea eax, [rax + 48]
    jb 4f
    add eax, 39
4:  mov [r8], al
    inc r8
    sub ecx, 4
    jns 3b
    mov byte ptr [r8], 10
    inc r8
    mov rdx, r8
    sub rdx, rsp
    mov rsi, rsp
    mov edi, 1
    mov eax, 1
    syscall
    add rsp, 128
    pop r11
    pop r8
    pop rdx
    pop rcx
    pop rax
    ret
end:
