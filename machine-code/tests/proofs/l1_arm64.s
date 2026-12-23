// Linux arm64: the whole ELF file, header included. No linker, no libc. clang --target=aarch64-linux-gnu -c, then elf_text.py
.text
base:
    .byte 0x7f,'E','L','F',2,1,1,0, 0,0,0,0,0,0,0,0
    .hword 2, 183               // ET_EXEC, EM_AARCH64
    .word 1
    .quad 0x400000 + start - base
    .quad 64, 0                 // phoff, shoff
    .word 0
    .hword 64, 56, 1, 0, 0, 0
    .word 1, 5                  // PT_LOAD, R+X
    .quad 0, 0x400000, 0x400000, end - base, end - base, 0x10000   // 64K align: runs on 4K, 16K and 64K kernels
.macro say text, reg            // prints "text=0xHEX\n"; preserves all but x0-x8
    mov x3, \reg
    adr x0, Ls\@
    b Lg\@
Ls\@: .asciz "\text=0x"
    .p2align 2
Lg\@: bl sayhex
.endm
.macro sys n
    mov x8, #\n
    svc #0
.endm
.macro want cond, code
    b.\cond Lw\@
    mov x0, #\code
    b exit
Lw\@:
.endm
start:
    mov x19, sp                 // [sp] argc, argv.., 0, envp.., 0, auxv pairs
    ldr x9, [x19]
    add x9, x19, x9, lsl #3
    add x9, x9, #16             // envp
1:  ldr x10, [x9], #8
    cbnz x10, 1b
    mov x20, #0                 // HWCAP
    mov x21, #0                 // HWCAP2
    mov x22, #0                 // vDSO base
    mov x23, #0                 // page size
2:  ldp x10, x11, [x9], #16
    cmp x10, #16
    csel x20, x11, x20, eq
    cmp x10, #26
    csel x21, x11, x21, eq
    cmp x10, #33
    csel x22, x11, x22, eq
    cmp x10, #6
    csel x23, x11, x23, eq
    cbnz x10, 2b
    say "AT_HWCAP", x20
    say "AT_HWCAP2", x21
    say "AT_PAGESZ", x23
    say "AT_SYSINFO_EHDR", x22
    tst x20, #2                 // HWCAP_ASIMD bit 1
    want ne, 1
    // errors: -errno in x0, all other registers preserved
    mov x1, #0x11
    mov x7, #0x77
    mov x18, #0x18
    mov x0, #-1
    sys 57                      // close
    mov x24, x0
    say "close(-1)", x24
    cmn x24, #9
    want eq, 2
    cmp x18, #0x18              // x18 is an ordinary register here
    want eq, 3
    // signal frame lands directly under sp: no red zone on arm64 Linux
    sub sp, sp, #64
    adr x9, handler
    stp x9, xzr, [sp]           // flags 0: arm64 needs no SA_RESTORER, the vDSO supplies sigreturn
    stp xzr, xzr, [sp, #16]
    mov x0, #10
    mov x1, sp
    mov x2, #0
    mov x3, #8
    sys 134                     // rt_sigaction
    sys 172                     // getpid
    mov x25, x0
    movz x26, #0x5a5a
    mov x9, #0
3:  sub x10, sp, #8
    sub x10, x10, x9
    str x26, [x10]
    add x9, x9, #8
    cmp x9, #4096
    b.lt 3b
    mov x0, x25
    mov x1, #10
    sys 129                     // kill(self, SIGUSR1)
    mov x9, #0
4:  sub x10, sp, #8
    sub x10, x10, x9
    ldr x11, [x10]
    cmp x11, x26
    b.ne 5f
    add x9, x9, #8
    cmp x9, #4096
    b.lt 4b
5:  mov x27, x9
    say "intact_bytes_below_sp_after_signal", x27
    add sp, sp, #64
    // RWX mmap and user-mode icache maintenance (EL0 dc cvau / ic ivau are enabled by Linux)
    mov x0, #0
    mov x1, #4096
    mov x2, #7
    mov x3, #0x22
    mov x4, #-1
    mov x5, #0
    sys 222
    mov x24, x0
    movz w9, #0x0540
    movk w9, #0xd280, lsl #16
    movz w10, #0x03c0
    movk w10, #0xd65f, lsl #16
    stp w9, w10, [x24]
    dc cvau, x24
    dsb ish
    ic ivau, x24
    dsb ish
    isb
    blr x24
    cmp x0, #42
    want eq, 4
    mov x24, x0
    say "rwx_code_returned", x24
    // perf_event_open(cycles, self)
    sub sp, sp, #128
    mov x0, sp
    mov x1, #128
6:  sub x1, x1, #16
    add x2, x0, x1
    stp xzr, xzr, [x2]
    cbnz x1, 6b
    mov w9, #128
    str w9, [sp, #4]            // attr.size; type 0 = HARDWARE, config 0 = cycles
    mov x9, #0x61               // disabled | exclude_kernel | exclude_hv
    str x9, [sp, #40]
    mov x0, sp
    mov x1, #0
    mov x2, #-1
    mov x3, #-1
    mov x4, #0
    sys 241
    mov x24, x0
    add sp, sp, #128
    say "perf_event_open_cycles", x24
    // vDSO: find __kernel_clock_gettime and compare its cost with the syscall
    cbz x22, 9f
    bl vdso_lookup
    mov x26, x0
    say "vdso_clock_gettime", x26
    cmp x26, #0
    want ne, 5
    sub sp, sp, #32
    mrs x27, cntvct_el0
    mov x28, #1000
7:  mov x0, #1
    mov x1, sp
    blr x26
    subs x28, x28, #1
    b.ne 7b
    mrs x9, cntvct_el0
    sub x27, x9, x27
    say "ticks_1000_vdso", x27
    mrs x27, cntvct_el0
    mov x28, #1000
8:  mov x0, #1
    mov x1, sp
    sys 113
    subs x28, x28, #1
    b.ne 8b
    mrs x9, cntvct_el0
    sub x27, x9, x27
    say "ticks_1000_svc", x27
    mrs x27, cntfrq_el0
    say "cntfrq", x27
    mrs x27, MIDR_EL1           // trapped and emulated by the kernel when HWCAP_CPUID is set
    say "midr_el1", x27
9:  mov x0, #0
exit: sys 94                    // exit_group
handler: ret                    // x30 points at the vDSO sigreturn trampoline
vdso_lookup:                    // x22 = ELF base -> x0 = address or 0
    ldr x9, [x22, #32]
    add x9, x22, x9
    ldrh w10, [x22, #56]
    mov x14, #0                 // load bias
    mov x15, #0                 // dynamic
1:  ldr w11, [x9]
    ldr x12, [x9, #16]
    ldr x13, [x9, #8]
    cmp w11, #1
    b.ne 2f
    sub x14, x22, x12
    add x14, x14, x13
2:  cmp w11, #2
    csel x15, x12, x15, eq
    add x9, x9, #56
    subs w10, w10, #1
    b.ne 1b
    add x15, x15, x14
3:  ldp x9, x10, [x15], #16
    cmp x9, #5
    csel x12, x10, x12, eq      // DT_STRTAB
    cmp x9, #6
    csel x13, x10, x13, eq      // DT_SYMTAB
    cbnz x9, 3b
    add x12, x12, x14
    add x13, x13, x14
4:  cmp x13, x12                // symtab sits right before strtab; DT_HASH may be absent
    b.hs 7f
    ldr w9, [x13]
    add x9, x12, x9
    adr x10, vname
5:  ldrb w11, [x9], #1
    ldrb w15, [x10], #1
    cmp w11, w15
    b.ne 6f
    cbnz w11, 5b
    ldr x0, [x13, #8]
    add x0, x0, x14
    ret
6:  add x13, x13, #24
    b 4b
7:  mov x0, #0
    ret
vname: .asciz "__kernel_clock_gettime"
    .p2align 2
sayhex:                         // x0 label, x3 value
    sub sp, sp, #128
    mov x1, sp
1:  ldrb w4, [x0], #1
    cbz w4, 2f
    strb w4, [x1], #1
    b 1b
2:  clz x5, x3
    mov x6, #60
    bic x5, x5, #3
    subs x5, x6, x5
    csel x5, x5, xzr, pl        // shift of the top nibble
3:  lsr x4, x3, x5
    and x4, x4, #15
    cmp x4, #10
    add x4, x4, #48
    b.lo 4f
    add x4, x4, #39
4:  strb w4, [x1], #1
    subs x5, x5, #4
    b.pl 3b
    mov w4, #10
    strb w4, [x1], #1
    mov x2, sp
    sub x2, x1, x2
    mov x1, sp
    mov x0, #1
    sys 64
    add sp, sp, #128
    ret
    .p2align 3
end:
