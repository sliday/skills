# Hand-made code on Linux, arm64 and x86-64

Read this when you write machine code for Linux: raw syscalls, static ELF files, vDSO time, feature detection, perf counters, or a program that draws without a toolkit.

Run here: Apple `container`, kernel 6.18.15, Alpine 3.22, on an M4 Max. arm64 is native in a VM. x86-64 runs under Rosetta: results count, timings do not, and section 7 lists what it hides. `scripts/x86-vm.sh 'COMMAND' FILES` runs the same file on a real x86-64 kernel (6.12, qemu TCG, about 1 minute): do that before you ship x86-64 code from a Mac. Proofs: `tests/proofs/l1_arm64.s`, `l2_x86_64.s`. `[not run here]` marks the rest. Constants below came from the kernel headers through a compiled C program.

Linux differs from macOS in the one way that matters: **the syscall ABI is stable**, so a program with no libc, no linker and no loader is legitimate and permanent.

## 1. Syscalls

| | arm64 | x86-64 |
|---|---|---|
| instruction | `svc #0` | `syscall` |
| number | x8 | rax |
| args | x0-x5 | rdi rsi rdx **r10** r8 r9 |
| result | x0 | rax |
| error | -4095..-1 | same |
| destroyed | x0 only | rax, **rcx, r11** |
| red zone | **0 bytes** | 128 bytes |

Error test: `cmn x0, #4095 ; b.hs err` (arm64) or `cmp rax, -4095 ; jae err`. Use the exact range, not the sign bit.

The 4th argument moves from rcx to r10 because `syscall` overwrites rcx with the return address and r11 with rflags. A loop counter in rcx dies at the first syscall.

| call | arm64 | x86-64 | | call | arm64 | x86-64 |
|---|---|---|---|---|---|---|
| read | 63 | 0 | | futex | 98 | 202 |
| write | 64 | 1 | | ppoll | 73 | 271 |
| openat | 56 | 257 | | clock_gettime | 113 | 228 |
| close | 57 | 3 | | perf_event_open | 241 | 298 |
| mmap | 222 | 9 | | sched_setaffinity | 122 | 203 |
| munmap | 215 | 11 | | memfd_create | 279 | 319 |
| mprotect | 226 | 10 | | getrandom | 278 | 318 |
| ioctl | 29 | 16 | | socket | 198 | 41 |
| rt_sigaction | 134 | 13 | | connect | 203 | 42 |
| rt_sigreturn | 139 | 15 | | sendmsg | 211 | 46 |
| exit_group | 94 | 231 | | recvmsg | 212 | 47 |

`io_uring_setup` 425, `io_uring_enter` 426, `clone3` 435 on both. arm64 has no `open`, `poll`, `fork`, `select`, `pipe`: use `openat` (dirfd -100), `ppoll`, `clone`, `pselect6`, `pipe2`. Use `exit_group`, not `exit`: the second ends one thread.

`write` may write less than you asked and any blocking call may return -EINTR (-4). Loop on both.

## 2. Process entry

`_start` is not a function: there is no return address. On the stack at sp: argc, argv pointers, 0, envp pointers, 0, then auxv pairs (type, value) up to type 0. sp is 16-aligned. On x86-64 that means a `call` from `_start` gives the callee the alignment it expects, while code copied from a function body is off by 8. Other registers hold nothing you can trust (x86-64: rdx may hold a function pointer for atexit in dynamic programs). End with `exit_group`.

## 3. ELF by hand

One 64-byte file header, one 56-byte program header, then code. No sections needed. `l1_arm64.s` starts with exactly this and is 1520 bytes with all its tests:
```
.byte 0x7f,'E','L','F',2,1,1,0, 0,0,0,0,0,0,0,0
.hword 2, 183            // ET_EXEC; e_machine 183 = aarch64, 62 = x86-64
.word  1
.quad  0x400000 + start - base       // entry
.quad  64, 0             // phoff, shoff
.word  0
.hword 64, 56, 1, 0, 0, 0
.word  1, 5              // PT_LOAD, flags R=4 W=2 X=1
.quad  0, 0x400000, 0x400000, end - base, end - base, 0x10000
```
Rules:
- `p_offset` and `p_vaddr` must be congruent modulo the page size. arm64 kernels run 4K, 16K or 64K pages, so place every segment so that the two agree modulo 0x10000, and never put two segments with different permissions in one 64K block. The `p_align` field itself is not what saves you: the same one-segment file ran with p_align 0, 16, 4096 and 65536 on the 4K kernel here (larger pages `[not run here]`). Write 0x10000 for tools and PIE loading. Read the real size from AT_PAGESZ.
- Writable data: second PT_LOAD with flags 6. `p_memsz` > `p_filesz` gives zeroed bss. The stack is free scratch and needs no segment.
- Add a PT_GNU_STACK header (type 0x6474e551, flags 6) or old kernels may map an executable stack `[not run here]`.
- A wrong `e_machine` gives ENOEXEC, "Exec format error".
- Smallest file: `examples/tiny-elf/wcl.words`, 253 bytes, counts lines and bytes of stdin (800 MB in 0.08 s, busybox `wc` 2.45 s, both under Rosetta). Three tricks: the program header starts at offset 56, so `e_phnum` and `e_shentsize` are also its `p_type`; `p_flags` 7 is also `e_shnum`; code sits in `e_shoff`..`e_ehsize`, `p_paddr` and `p_align`, with `jmp` from piece to piece. Keep `e_ident[8..15]` zero: binfmt_misc handlers (Rosetta, qemu-user) compare those bytes and refuse the file. Passes `test.sh` under Rosetta and on a real x86-64 kernel 6.12.
- Smaller still: `examples/tiny-elf/wcl191.words`, 191 bytes, same job and speed class. It adds: program header at offset 48, so 16 bytes serve twice (`p_offset` 1 is also `e_phnum` 1); instructions that run straight through `p_filesz` and `p_memsz`, whose operands are chosen to be valid sizes; the `pshufd` pattern in `e_version`; scan from the end down, so no tail code. The price: it crashes when the output disk is full, and the 253-byte one ignores that error. Spend the bytes on a check if the result matters.

Build, cheapest first:
- `mc emit CODE.bin -o prog --format elf-aarch64|elf-x86_64`.
- Header in the source: `clang --target=aarch64-linux-gnu -c f.s` (Apple clang can do this), then `python3 tests/proofs/elf_text.py f.o prog`. No linker needed.
- `as f.s -o f.o && ld f.o -o f`: 848 bytes for three instructions; `ld -s -n`: 344 bytes.
- From macOS: `ld.lld` ships in Homebrew `lld`, not in `llvm`.
- Position independent static: `ld -static -pie --no-dynamic-linker`. You must apply `R_*_RELATIVE` relocations yourself, or keep only pc-relative references so that none exist.

Addressing: arm64 `adr` (+-1 MB) covers a small program, otherwise `adrp` + `add :lo12:sym`. x86-64: `[rip + sym]`.

## 4. Signals

Pass the 32-byte kernel struct to `rt_sigaction` with sigsetsize 8: handler, flags, restorer, mask. It is not libc's layout.
- x86-64: `SA_RESTORER` (0x04000000) and a restorer that calls `rt_sigreturn` are mandatory.
- arm64: leave the restorer 0; x30 points at the vDSO trampoline and `ret` returns.
- arm64 writes the signal frame directly under sp: 0 bytes below sp survived in l1. Move sp before you store. x86-64 guarantees 128 bytes.

## 5. vDSO time

AT_SYSINFO_EHDR (33) holds the address of an ELF image. Parse it: program headers, PT_DYNAMIC, DT_SYMTAB (6), DT_STRTAB (5), then match names. `l1_arm64.s` does it in about 50 instructions.
- Names: `__kernel_clock_gettime` on arm64, `__vdso_clock_gettime` on x86-64.
- DT_HASH may be missing in some kernels (6.18.15 arm64 has both DT_HASH and DT_GNU_HASH). The proof walks symtab until strtab, which relies on the two being adjacent; parse DT_GNU_HASH if you want the strict way.
- Call it as a C function: aligned stack, caller-saved registers die.
- Measured in this VM (cntvct at 24 MHz): 1000 calls took 330 ticks by vDSO (14 ns each), about 2330 ticks by `svc` (97 ns each), best runs; one loaded run gave 1804 and 3245.
- AT_SYSINFO_EHDR can be 0 (it is under Rosetta). Keep the syscall as fallback.

## 6. Feature detection

arm64: use auxv, not `mrs ID_AA64*`. AT_HWCAP is 16, AT_HWCAP2 is 26.

| HWCAP | bit mask | | HWCAP2 | bit mask |
|---|---|---|---|---|
| ASIMD | 0x2 | | SVE2 | 0x2 |
| ATOMICS (LSE) | 0x100 | | I8MM | 0x2000 |
| CPUID | 0x800 | | BF16 | 0x4000 |
| ASIMDDP | 0x100000 | | BTI | 0x20000 |
| SVE | 0x400000 | | SME | 0x800000 |
| PACA | 0x40000000 | | | |

The hypervisor masks features. This VM on an M4 Max reports HWCAP 0x2fb3fffb, HWCAP2 0x106181: no SVE, no SME, no pointer auth, although the chip has SME2. Detect at run time on the machine that runs the code, never from the chip name. With HWCAP_CPUID the kernel emulates `mrs midr_el1` (0x610f0000 here).

x86-64: CPUID leaf 1 and leaf 7, and for AVX you need three checks: CPUID.1:ECX bit 27 (OSXSAVE), then `xgetbv` with ecx = 0 and XCR0 & 6 == 6, then the feature bit. AVX-512 needs XCR0 & 0xe6 == 0xe6. Without the XCR0 check the first ymm instruction can SIGILL on a kernel that does not save the state.

## 7. Memory, icache, JIT

- RWX `mmap` worked in the container. SELinux or seccomp may refuse it: the portable path is RW, write, `mprotect` R+X.
- arm64 needs cache maintenance, and Linux lets user code do it: `dc cvau`, `dsb ish`, `ic ivau`, `dsb ish`, `isb`, per line. Line sizes come from `ctr_el0` (DminLine, IminLine), readable on Linux, SIGILL on macOS. x86-64 needs none for same-thread use after a jump.

**Rosetta hides x86-64 bugs.** In the amd64 container: r11 survived a `syscall`, rcx came back 0 instead of the return address, and all 4096 bytes under rsp survived a signal. On a real x86-64 kernel rcx came back as the return address, r11 as the flags, and 168 bytes under rsp survived (the ABI guarantees 128). AVX2 was visible (leaf 7 EBX 0x128, XCR0 7), AVX-512 was not. Passing under Rosetta proves logic, not clobbers, red zone or speed. Test clobbers and red zone with `scripts/x86-vm.sh` (add `-cpu Nehalem` for a CPU without AVX), speed only on real hardware. No network in the container (`apk add` fails on DNS): `container run --dns 1.1.1.1`.

## 8. perf

- CLI: `perf stat -e cycles,instructions,branch-misses,cache-misses ./prog`, then `perf record` / `perf annotate` for per-instruction heat `[not run here]`.
- In code: `perf_event_open(attr, 0, -1, -1, 0)`. `perf_event_attr`: type u32 at 0, size u32 at 4, config at 8, read_format at 32, flag bits at 40 (bit 0 disabled, bit 5 exclude_kernel, bit 6 exclude_hv). Type 0 config 0 = cycles, config 1 = instructions. ioctl ENABLE 0x2400, DISABLE 0x2401, RESET 0x2403, then `read` 8 bytes.
- `/proc/sys/kernel/perf_event_paranoid` above 2 blocks unprivileged use on some distributions.
- VMs often have no PMU. Here cycles returned -2 (ENOENT) as root. Fall back to a dependent add chain to convert time to cycles, as `mc insn` does.
- Pin with `sched_setaffinity` before timing. Linux honours it, macOS has no equivalent.

## 9. Drawing and input without a toolkit

None of these ran here: the container has no `/dev/dri`, `/dev/input` or `/dev/fb0`. The numbers are from the headers (64-bit).

| Path | When | Cost |
|---|---|---|
| Terminal, ANSI escapes + raw tty | quick, works over ssh | trivial, no key release events |
| `/dev/fb0` | old or embedded consoles | small: 2 ioctls + mmap, no vsync |
| DRM/KMS dumb buffers | full screen on a bare console, vsync | medium, needs DRM master |
| Wayland `wl_shm` | a window on a modern desktop | medium: socket protocol, no library |
| X11 socket | a window, also under XWayland | similar |
| Vulkan/EGL | GPU rendering | needs the dynamic loader and libc: link dynamically |

**evdev.** Read 24-byte `input_event` from `/dev/input/eventN`: time 16 bytes, type u16 at 16, code u16 at 18, value s32 at 20. Type 1 = key; value 1 press, 0 release, 2 autorepeat. Codes: left 105, right 106, up 103, down 108, space 57, esc 1. Needs the `input` group. `EVIOCGNAME(256)` 0x81004506, `EVIOCGRAB` 0x40044590.

**fbdev.** FBIOGET_VSCREENINFO 0x4600 (160 bytes), FBIOGET_FSCREENINFO 0x4602 (80 bytes, `line_length` at 48). mmap the device. Step rows by `line_length`, not width * 4.

**DRM/KMS.** open `/dev/dri/card0`; GETRESOURCES 0xc04064a0 (call twice: counts, then arrays); GETCONNECTOR 0xc05064a7; GETENCODER 0xc01464a6; CREATE_DUMB 0xc02064b2; ADDFB 0xc01c64ae; MAP_DUMB 0xc01064b3 then mmap at the returned offset; SETCRTC 0xc06864a2; per frame PAGE_FLIP 0xc01864b0 with the event flag and `read` the fd for the flip event. Two buffers. Restore the old CRTC on exit or the console stays black. A running compositor holds DRM master: use a free VT.

**Wayland.** Connect a unix socket to `$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY`. Every message: u32 object id, u32 (size << 16 | opcode), args padded to 4 bytes, strings with length including the NUL. Sequence: `wl_display.get_registry`, bind `wl_compositor`, `wl_shm`, `xdg_wm_base`, `wl_seat`; `memfd_create` + mmap; pass the fd with `sendmsg` SCM_RIGHTS in `wl_shm.create_pool`; create surface, `xdg_surface`, `xdg_toplevel`; commit once with no buffer, wait for `configure`, ack it, then attach, damage, commit. Pace with `wl_surface.frame`. Answer `xdg_wm_base.ping` or the compositor calls you hung. Keyboard events carry evdev codes.

## 10. Symptom table

| Symptom | Look at |
|---|---|
| Exec format error | e_machine, e_phentsize, truncated file |
| Segfault before the first instruction | p_offset not congruent to p_vaddr modulo the page size |
| Wrong 4th syscall argument on x86-64 | rcx used instead of r10 |
| Loop counter corrupt on x86-64 | rcx or r11 live across `syscall` |
| Crash only with signals on arm64 | data stored below sp |
| movaps fault | rsp misaligned at a call |
| SIGILL on AVX | XCR0 not checked |
| Works on a 4K kernel, dies on a 16K/64K one | segments packed at 4K distance, or 4K mprotect |
| Passes under Rosetta, fails on Intel/AMD | section 7 |
