# Hand-made code on Apple Silicon macOS

Read this when you write arm64 code that runs on macOS: any call into libSystem, any Objective-C or Metal, any JIT, any executable you build or patch.

Measured on Apple M4 Max, macOS 26.6.2, SDK 27.0, Command Line Tools only, load average 32 to 70. Proofs: `tests/proofs/mNN_*.s`, run by `tests/test_d.sh` (`V=1` prints values, `MC_GUI=1` opens the window). `[not run here]` marks the rest.

## 1. ABI: what differs from AAPCS64

| Topic | Linux AAPCS64 | Darwin arm64 | Proof |
|---|---|---|---|
| Variadic args | x/d registers, then stack | always 8-byte stack slots from `[sp]`, doubles too | m01 |
| Fixed stack args | each takes 8 bytes | packed to natural size and alignment | m02 |
| Narrow ints (`char`, `short`) | callee extends | caller extends to 32 bits, callee trusts it | m02 |
| x18 | ordinary scratch in practice | reserved, cleared under you | m03 |
| Red zone | 0 bytes | 128 bytes below sp | m04, l1 |
| `char` | unsigned | signed | clang -dM |
| `long double` | 16 bytes | 8 bytes, same as double | clang -dM |
| Page | 4K usually | 16384 | m05 |

Same as AAPCS64: x0-x7 and v0-v7 args, x8 indirect result, x19-x28 and the low 64 bits of v8-v15 callee-saved, sp 16-aligned at every access through it (a store at sp-8 died with SIGBUS). Keep x29 a valid frame record: backtraces and crash reports walk it.

**Variadics.** Named args go in registers, the `...` part goes on the stack:
```
str  x19, [sp]          // first %d / %s / %p
str  d0,  [sp, #8]      // %g: raw double, also one slot
adrp x0, fmt@PAGE
add  x0, x0, fmt@PAGEOFF
bl   _printf
```
Values left in x1.. are ignored and printf prints whatever sits on the stack. With `%d` or `%g` you get a wrong number and no crash, so you hunt for the bug elsewhere; with `%s` the garbage is a pointer and it segfaults (139). Variadic: printf family, `open` with a mode, `fcntl`, `ioctl`, `NSLog`, `stringWithFormat:`. `objc_msgSend` is not called as variadic.

**Packed stack args.** A 9th arg `char a`, then `short b`, `int c`, `char d` sit at sp+0, sp+2, sp+4, sp+8. This bites in AppKit: `keyEventWithType:...isARepeat:keyCode:` puts the BOOL at sp+0 and the `unsigned short` at sp+2 (m13).

**x18.** Lost in 100 of 100 `usleep` calls, and in 11 to 19 of 20 loops (16M iterations) that made no call at all: an interrupt is enough. Do not use it for one instruction. Compilers on Linux allocate x18, so never paste Linux compiler output unread.

**Red zone.** Exactly 128 bytes survived a signal. A leaf may keep 128 bytes under sp without moving it. Do not carry that habit to arm64 Linux, where 0 bytes survive.

Assembler syntax (Apple clang): `;` starts a comment, `%%` separates statements. Symbols take a leading `_`. Addresses: `sym@PAGE`/`@PAGEOFF` for your own data, `sym@GOTPAGE`/`@GOTPAGEOFF` for imported data. `.quad label` inside `__TEXT` fails to link ("Illegal text-relocations"): put pointer tables in `__DATA,__const`, or store 32-bit offsets from the table base.

## 2. Syscalls: possible, and the wrong default

`svc #0x80`, number in x16, args x0-x5. On error the carry flag is set and x0 holds a positive errno (Linux: negative in x0). Mach traps use negative numbers (`x16 = -28` is `task_self_trap`). A syscall also writes x1: getpid returned with x1 = 0 (m06).
```
mov  x16, #4            // write
svc  #0x80
b.cs failed             // x0 = errno
```
Call libSystem in anything you ship. Apple keeps the numbers private and changes them between releases; libSystem is the stable interface. It also costs less: `getpid` 0.6 to 1.0 ns through libSystem (cached), 69 to 84 ns through `svc` (m17). Raw `svc` fits experiments and async-signal paths on a machine you control.

Min costs, P-core, ns, spread over 4 runs under load: `mach_absolute_time` 3.9 to 4.8, `objc_msgSend` of `hash` 1.3 to 1.4, `sel_registerName` 8.3 to 10, `pthread_jit_write_protect_np` off+on 21 to 26, `sys_icache_invalidate` of 64 bytes 76 to 92.

EL0 system registers: `cntvct_el0`, `cntfrq_el0`, `dczid_el0`, `tpidr_el0`, `tpidrro_el0` read fine, and `dc cvau`, `ic ivau`, `dc zva` work. `ctr_el0`, `midr_el1`, `pmccntr_el0` raise SIGILL. So portable arm64 cache-flush code that starts by reading `ctr_el0` dies here: call `sys_icache_invalidate`. Detect features with `sysctlbyname("hw.optional.arm.FEAT_...")`, never with `ID_AA64*` or a chip name table.

**Clock.** `cntfrq_el0` reads 1,000,000,000 on this M4 Max while `mach_timebase_info` says 125/3 and `hw.tbfrequency` says 24 MHz. Smallest observed step of `cntvct_el0`: 17 ticks. Always scale `cntvct_el0` by `cntfrq_el0` read in the same process, and scale `mach_absolute_time` by the timebase. Never mix them. Put `isb` before each read.

## 3. Process start

- A static binary (no dyld) is SIGKILLed at exec (m07), even with a valid ad-hoc signature. There is no "no libc" option like on Linux. `ld` also refuses a dynamic executable without libSystem.
- `LC_MAIN` holds the file offset of the entry. dyld calls it like a C function: x0 argc, x1 argv, x2 envp, x3 apple (`apple[0]` = `executable_path=...`). Return, and the process exits with w0 (m08). Any symbol works: `clang -Wl,-e,_entry`.
- `__PAGEZERO` covers the low 4 GB, so no valid pointer fits 32 bits. Do not truncate pointers.
- Segments align to 16K in memory and file. The smallest linked program here is 16832 bytes: one `__TEXT` page plus `__LINKEDIT`.
- Minimum load commands for hand-emitted Mach-O: `mc emit` handles them. Segments `__PAGEZERO`, `__TEXT`, `__LINKEDIT`, then `LC_DYLD_CHAINED_FIXUPS`, `LC_SYMTAB`, `LC_DYSYMTAB`, `LC_LOAD_DYLINKER`, `LC_BUILD_VERSION`, `LC_MAIN`, `LC_LOAD_DYLIB` libSystem, `LC_CODE_SIGNATURE`.

**Imports = chained fixups** (min OS 12+; targeting 11 gives `LC_DYLD_INFO_ONLY`). Each page has a linked list threaded through its own pointers. Raw 8-byte slots from a real GOT:
```
80100000 00000000   bind, next = 2 strides of 4 bytes, import ordinal 0
80100000 00000001   same, ordinal 1
80000000 00000004   bind, next = 0: end of chain
```
Bit 63 = bind, bits 51-62 = next (in 4-byte units), bits 24-31 = addend, bits 0-23 = ordinal. Format 6, `DYLD_CHAINED_PTR_64_OFFSET`, page size 0x4000. A rebase (bit 63 clear) stores the target as an offset from the image base. dyld writes the real address before entry and then makes `__DATA_CONST` read-only: a store to a GOT slot is SIGBUS. Inspect: `dyld_info -fixups -fixup_chain_details BIN`.

Call through the slot. `bl _puts` becomes a stub that does this; skip the stub in hot code:
```
adrp x16, _puts@GOTPAGE
ldr  x16, [x16, _puts@GOTPAGEOFF]
blr  x16
```

## 4. Code signing

The kernel kills (SIGKILL, exit 137, no message) unsigned arm64 code and any page whose hash does not match. Tested:

| Action | Result |
|---|---|
| `codesign --remove-signature`, run | killed |
| flip one byte of a string, run | killed |
| then `codesign -s - -f BIN` | runs |
| patch the file while the process sleeps, even a page it has not touched yet | running process finished; next launch killed |
| `cat new > old` or `cp new old` right after `old` ran, both validly signed | **killed in 2 to 20 of 30 tries** |
| same, but 0.3 s or more after the run | runs (0 of 70 killed) |
| `mv new old`, or `rm old` first | runs (0 of 80 killed) |

`ld` signs ad hoc for you (`linker-signed`), one SHA-256 per 4096-byte page (`codesign -f` re-signs with 16K pages; both run). Your own patcher or a hex editor invalidates it: re-sign last. Apple's `strip` and `install_name_tool` re-signed the ad-hoc file themselves here. "Killed: 9" right after exec means signature or static binary; check `codesign -v BIN`, then `otool -l BIN`.

**Never rewrite an executable in place.** The kernel seems to keep the old signature with the inode for a short time after a run (cause inferred, effect measured), so an edit-build-run loop that writes into the same file dies at random. `codesign -v` says the file is fine, and the file stays dead on every later launch (still killed 5 s later). Write to a temp name and `mv` it over the target. Rescue a dead file with `cp a b && mv b a` (12 of 12 revived). `clang`, `codesign -f` and `mc emit` already create a new inode.

## 5. JIT and self-modifying code

```
mmap(0, len, RWX=7, MAP_PRIVATE|MAP_ANON|MAP_JIT = 0x1802, -1, 0)
pthread_jit_write_protect_np(0)     // this thread: writable, not executable
... store instruction words ...
pthread_jit_write_protect_np(1)     // this thread: executable, not writable
sys_icache_invalidate(p, len)
blr p
```
Facts from m10:
- RWX without `MAP_JIT` (0x800): `mmap` fails, errno 13.
- Writing while protected, or executing while writable: SIGBUS (signal 10), not SIGSEGV. The state belongs to the thread, so each writer thread flips its own.
- Without `sys_icache_invalidate`, 1999 or 2000 of 2000 rewrites of one instruction ran the OLD code; with it, 0 did. Skipping the flush is a certain bug in a tight loop, not a rare race.
- RW page, then `mprotect` to R+X, works with no `MAP_JIT` in an ad-hoc signed, non-hardened process.
- Under hardened runtime (`codesign -o runtime`, needed for notarization): `MAP_JIT` fails (errno 22) without the entitlement `com.apple.security.cs.allow-jit`. With it, the MAP_JIT path works. The `mprotect` route returns 0 and is then SIGKILLed when you jump to it, with or without that entitlement.

Batch code generation: one toggle pair costs about 22 ns, one flush about 80 ns. Emit everything, toggle once, flush once.

## 6. PAC and BTI in plain arm64

Your binaries are `arm64`, not `arm64e`. In such a process `pacia`, `pacib`, `pacda` and `autia` left the pointer unchanged, and `blr` to code without `bti c` worked (m09). So:
- Skip `paciasp`/`retab`/`bti c` in your own arm64 code: they cost slots and protect nothing.
- `pacga` does work and returns a keyed 32-bit MAC in the top half. Do not assume all PAC instructions are inert.
- System libraries are arm64e. Pointers you receive through public API are plain in an arm64 process. Do not patch arm64e vtables or return addresses.
- Do not build `arm64e` executables: third-party arm64e needs a boot-arg `[not run here]`.

## 7. Objective-C from asm

`objc_msgSend(x0 self, x1 SEL, x2...)`: set registers exactly as if calling the method's C function. A nil receiver returns 0 in x0, x1 and d0-d3, but a struct returned through x8 is left UNTOUCHED: your buffer keeps its old garbage. C compilers zero it at the call site; you must do it yourself or check for nil.

**Structs** (m11, m12, m13):

| Type | Passed | Returned |
|---|---|---|
| CGPoint, CGSize (2 doubles) | d0, d1 | d0, d1 |
| CGRect, MTLClearColor (4 doubles) | d0-d3 | d0-d3 |
| CAFrameRateRange (3 floats) | s0-s2 | s0-s2 |
| NSRange (2 ints, 16 bytes) | 2 x regs | x0, x1 |
| MTLSize, MTLOrigin (3 ints, 24 bytes) | pointer in one x reg to your copy | via x8 |
| NSOperatingSystemVersion, MTLRegion, CATransform3D (not an HFA of 1-4, over 16 bytes) | pointer | caller sets x8 to a buffer |

Integer and float registers count separately: `initWithContentRect:styleMask:backing:defer:` is d0-d3 for the rect, x2 style, x3 backing, w4 defer. arm64 has no `objc_msgSend_stret` (link error); it exists for x86_64 only.

**Selectors and classes.** Let dyld resolve them once, then each use costs one load:
```
.section __TEXT,__objc_methname,cstring_literals
Lname: .asciz "setDevice:"
.section __DATA,__objc_selrefs,literal_pointers,no_dead_strip
.p2align 3
Lsel:  .quad Lname
.section __DATA,__objc_imageinfo,regular,no_dead_strip
       .long 0, 0x40
.text
adrp x1, Lsel@PAGE
ldr  x1, [x1, Lsel@PAGEOFF]
bl   _objc_msgSend
```
- **`__objc_imageinfo` is mandatory.** Without it dyld leaves the selref pointing at your string. The call aborts with "selector ... does not match selector known to Objective C runtime" / "unrecognized selector", although the name prints correctly.
- Class: `adrp/ldr _OBJC_CLASS_$_NSWindow@GOTPAGE/@GOTPAGEOFF`. A hand-made `__objc_classrefs` entry with an `L` label crashed ld ("unsupported references to class-ref"); the GOT form works and is what ld produces anyway.
- Shortcut: `bl "_objc_msgSend$setDevice:"`. ld writes the stub and the selref. The quotes are required when the name has a colon, else the assembler reports "unexpected token". You still need `__objc_imageinfo`.
- Do not call `sel_registerName` per message: about 8 ns against 1.3 ns for the whole send.
- Constant NSString: a `__DATA,__cfstring` record of 4 quads: `___CFConstantStringClassReference`, `0x7c8`, pointer, length. See `nsstr` in `tests/proofs/objc.inc`. Copy that file AND `mac.inc`, and include `mac.inc` first (objc.inc uses its `la`); the macros `class`, `msg`, `nsstr` carried every proof.
- Your own class: `objc_allocateClassPair(super, "Name", 0)`, `class_addMethod(cls, sel, imp, "v@:@")`, `objc_registerClassPair`. The IMP is a plain function: x0 self, x1 _cmd, x2 first arg.
- Every message clobbers x0-x17, v0-v7, v16-v31. Keep objects in x19-x28. Names starting `alloc/new/copy/Create` give you +1; anything else is autoreleased, so `retain` or keep it inside the pool. Wrap setup in `objc_autoreleasePoolPush/Pop`; run loop callbacks get a pool from AppKit.

## 8. Window, Metal and the frame loop

`tests/proofs/m13_window.s` is a complete working program (51 KB binary): window, layer, pipeline, 120 Hz callback, key handler, pixel readback. Start from it. It drew 60 frames at 120.3 and 120.6 Hz in two runs, 98.8 and 116.1 Hz in two others under load, and read back the expected orange pixel.

No offline compiler: `xcrun metal` is absent on Command Line Tools machines. Compile at run time: `newLibraryWithSource:options:error:` with MSL text in `__cstring`. Always pass an error pointer and print `localizedDescription` when the result is nil, or a shader typo becomes a silent nil pipeline.

Order that works:
1. `NSApplication sharedApplication`; `setActivationPolicy:` 0 for a normal app (needed for focus when there is no bundle), 1 for a test window that must not steal focus.
2. Runtime class derived from NSView with `acceptsFirstResponder` (return 1), `keyDown:`, and the display link callback.
3. NSWindow alloc/init (style 3 = titled+closable, +4 miniaturize, +8 resize; backing 2; defer 0).
4. `MTLCreateSystemDefaultDevice`; CAMetalLayer: `setDevice:`, `setPixelFormat:` 80 (BGRA8) or 81 (sRGB), `setDrawableSize:` in pixels = points * `backingScaleFactor`.
5. View `setLayer:` BEFORE `setWantsLayer:`; then `setContentView:`, `makeFirstResponder:`.
6. Queue, library, pipeline (attachment pixel format must equal the layer's), shared buffers.
7. `CAMetalDisplayLink initWithMetalLayer:`, `setDelegate:`, `setPreferredFrameRateRange:` (s0 min, s1 max, s2 preferred), `addToRunLoop:forMode:` main loop, `NSRunLoopCommonModes` (default mode alone stalls during window drags and menus).
8. `makeKeyAndOrderFront:`, `activate`, `[NSApp run]`.

Callback `metalDisplayLink:needsUpdate:` gets the update in x3. Per frame: `[update drawable]`, `texture`, `renderPassDescriptor`, `colorAttachments[0]` with texture / load 2 clear / store 1 / clear colour d0-d3, command buffer, encoder, `setRenderPipelineState:`, `setVertexBytes:length:atIndex:` (under 4 KB), `drawPrimitives:vertexStart:vertexCount:` (3 = triangles, 4 = strip), `endEncoding`, `presentDrawable:`, `commit`. Advance the simulation from `targetTimestamp` (d0), not from a frame count: the rate varies.

Design rules:
- Dispatch itself is not the cost: 30 sends are about 40 ns, plus whatever the methods do. Spend your effort on one shared `MTLBuffer` (storage mode 0) that hand code fills with instance data; `contents` gives a pointer you can cache. Use 3 regions in rotation so the CPU never writes what the GPU reads.
- Compute: `dispatchThreads:threadsPerThreadgroup:` takes two MTLSize by pointer, x2 and x3 (m12).
- A locked or sleeping screen gives no display link ticks, with no error. A frame-rate test needs its own timeout (`window.s --live` has one; `tests/fakelink.m` is a display link for machines with no screen, with late ticks planted) and must count late refreshes: the average alone hides them, and the cost of drawing is not the interval.
- IOSurface swap chain: take 4 surfaces, not 3. Under load (about 55) 3 surfaces gave 113.4 fps with 205 missed refreshes, because the window server still held each one; 4 gave 119.2 with 2. Pick a free one with `IOSurfaceIsInUse`, and count the frames that found none.
- The delegate is held weakly. Keep the +1 reference in a global or a saved register.
- Keys: handle `keyDown:` with `[event keyCode]` (123 left, 124 right, 125 down, 126 up, 49 space, 53 esc) and `isARepeat`. Not handling it makes the system beep. Track held keys from `keyDown:`/`keyUp:` if you want your own repeat rate.

`CAMetalDisplayLink` needs macOS 14. `CVDisplayLink` is deprecated since 15.0 in favour of `NSView displayLinkWithTarget:selector:` (14+). CVDisplayLink calls you on its own thread, so you must hop to the main thread or own all Metal state there `[CVDisplayLink not run here]`.

Debug: `MTL_DEBUG_LAYER=1 ./prog` turns on API validation, which aborts with a message on a wrong argument. Verify pixels with a blit to a shared buffer (end of m13), which needs `setFramebufferOnly:` 0, not with a screenshot that needs screen-recording permission.

## 9. Cores and QoS

You cannot pin a thread to a core. `pthread_set_qos_class_self_np(class, 0)` steers: BACKGROUND 0x09 ran on cpus 0-3 only (the 4 E-cores) in all 400+ logged runs. USER_INTERACTIVE 0x21 ran mostly on P-cores and touched E-cores in 4 of 40 runs under load (m14).

**P-cores throttle under load, so a minimum in ns is not safe.** The best of 60 samples of a dependent add chain (1 add = 1 cycle) gave 3.6 to 4.0 G/s at load 35, but only 1.8 to 2.9 G/s at load 63, and in 12 of 40 runs the E-core run was the faster one. So: set 0x21 before timing anything, read `pthread_cpu_number_np` after it and drop E-core samples, and interleave the add chain with your kernel so that you report cycles (`mc insn` does; `mc race` interleaves the rivals and reports cycles or a ratio). Never compare ns from two separate runs. On other chips the cpu numbering may differ: check `hw.perflevel1.physicalcpu`.

## 10. Matrix units: SME2 yes, AMX no

- **SME2 is public from M4.** Check `hw.optional.arm.FEAT_SME2`. SVL here is 64 bytes (512-bit), `fmopa` works from user code (m15). Assemble with `.arch_extension sme2`.
- `smstart` zeroes v0-v31, including callee-saved d8-d15: save them before and restore after `smstop`. Read results out of ZA or Z registers through memory or x registers before `smstop`, which zeroes v registers too.
- Streaming mode forbids NEON vector code. SIGILL: `fadd/fmla/add v.4s`, `tbl`, `addv`, `dup`, `umov`, `mov v.d[0], x`, `ld1 {v.16b}`, `aese`, and `movi d0, #0` (the usual way to zero a double: write `fmov d0, xzr`). Fine: scalar `fadd d`, `fsqrt s`, `fmov d, x`, `ldr q`, `ldp q, q`. Keep streaming regions separate from NEON code and make no calls inside them.
- SVE outside streaming mode raises SIGILL (`ptrue`, `whilelt`, `cntb`, `addvl` tested). `rdsvl` works there: use it to size buffers. Do not write SVE loops for M4.
- **AMX** (opcodes `0x00201000 | op<<5 | reg`) still executes set/clr on this M4 Max without a fault. It is undocumented, private, and Apple may change it. Reach it through Accelerate on M1 to M3, use SME2 on M4+, and never ship the raw opcodes.

## 11. Linker flags that break correct code

**The rule: leave `.subsections_via_symbols` and `-dead_strip` out of a program.** Without that line the file is one atom, and ld keeps it whole. Use the line only in a file of kernels that never rely on a neighbour (`assets/kernels/`), where a caller wants the unused ones gone. `mc lint` reports a break of this rule as `split-atom`.

Why: the line makes each named label start an atom of its own. A label that starts with `L`, or a number, belongs to the named label above it. Short branches, `adr`, `ldr x0, Lq` and falling through leave no relocation, so ld does not see that one atom needs the other. Measured on macOS 26.7.4, Xcode 27.2, with the line present:

| `_main` reaches past another named label by | plain link | `-Wl,-dead_strip` |
|---|---|---|
| `cbz w0, Lpart2`, `b Lpart2` | right | SIGILL (132) |
| falling through into the next named label | right | SIGILL (132) |
| the same, with `.alt_entry next` above `next:` | right | right |
| `adr x0, Ldata`, `ldr w0, Lq` | right | **wrong value, no crash** |
| data: `[x1, #4]` with x1 = `t1`, where `t2:` starts | right | **wrong value, no crash** |

`.alt_entry NAME` makes a named label part of the atom above it. It is the repair when you must keep the line.

**`-delay_framework`** (AppKit loads at its first use, so a text command starts fast) replaces an `adrp x, sym@GOTPAGE` by a call to a helper. If any `stp x29, x30` stands earlier in the same atom, ld takes `bl`, and a routine that has not saved x30 loses its return address (exit 139). In a file that is one atom, that is nearly each leaf. Repair: save x30 before the GOT load, in each routine that `mc lint --delay-load` names. Do not repair it with `.subsections_via_symbols`: that opens the first trap.

## 12. Calls that do half the work

These return how far they came. Compare that number with what you asked for, each time: an ignored count is lost user data. `mc lint` reports `dropped-result`.

- `write`, `read`, `pwrite`: loop until done, retry on EINTR (4). `linux.md` has the same rule.
- `CFStringGetBytes` returns the UTF-16 units it converted. It stops at half a surrogate pair, which editing by code units can leave behind. An editor that ignored this cut a 34-byte file to 11 bytes. Write U+FFFD for that unit and go on: `text` in `assets/templates/doc.s`.
- `CFStringCreateWithBytes` returns NULL when one byte is not valid. Refuse the file; do not fall back to a lossy decode and then save. With UTF-8 it also eats one byte order mark, whatever `isExternalRepresentation` says. Put a second mark in front if a save must give the file back unchanged.
- `mkstemp`, `fsync`, `rename`, `close`: check the first three. Read `errno` before the next call writes over it.

## 13. Symptom table

| Symptom | Look at |
|---|---|
| Killed: 9, exit 137 at start | signature, static binary |
| Killed: 9 at random in a build-run loop, `codesign -v` passes | executable rewritten in place: `mv` a new file over it |
| printf shows garbage | variadic arg not on the stack |
| "unrecognized selector" with a correct name | missing `__objc_imageinfo` |
| SIGBUS on `str` near sp | sp not 16-aligned |
| SIGBUS in JIT memory | wrong write-protect state for this thread |
| JIT runs old code | no `sys_icache_invalidate` |
| SIGBUS on a store to a GOT slot | `__DATA_CONST` is read-only after start |
| SIGILL | NEON in streaming mode (also `movi d0, #0`), SVE outside it, `ctr_el0`, missing ISA feature |
| value in a register vanishes at random | x18 |
| doubles wrong after SME code | d8-d15 zeroed by `smstart` |
| crash or a wrong constant only in the release link | `-dead_strip` and split atoms, §11 |
| x30 wrong after a GOT load, only with `-delay_framework` | §11 |
| a saved file is shorter than the text | a count nobody compared, §12 |
| menu or alert shows no text | length field 0 in a hand-made `__cfstring` record |
| Metal pipeline nil | error string not printed, pixel format mismatch |
| `mprotect`/`mmap` EINVAL (22) | 4K alignment on a 16K system |
