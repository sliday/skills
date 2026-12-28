---
name: machine-code
version: 1.2.0
description: 'Use when the user asks for machine code, assembly, asm, ARM64/AArch64, Apple Silicon or M-series tuning, NEON, SME, AVX, SIMD kernels, "write it in hex", "no compiler", "bare metal speed", "max out my Mac/CPU/machine", the smallest possible binary, hand-optimised hot loops, beating the compiler, or instruction-level latency and throughput on this machine, even if they do not say "skill". Author raw instruction words or 1:1 assembly, check every word, emit Mach-O/ELF/PE directly, and fuzz and race the result against clang -O3. Skip for ordinary C/Rust/Swift work where compiler output is fine, and for reverse engineering existing binaries.'
author: Sliday
license: MIT
triggers:
  - "write it in machine code"
  - "write this in ARM64 assembly"
  - "beat the compiler on this loop"
  - "smallest possible binary"
  - "max out my Mac"
  - "/machine-code"
mutating: true
---

# Machine code

You are the author of the instructions. Do not write C in your head and translate it. A compiler keeps the data layout it was given, cannot assume what you know, and will not redesign a problem around one instruction. You can. That is the whole advantage, so the thinking below matters more than the syntax.

**Limits.** The tuning numbers come from one M4 Max: on any other chip measure again with `mc insn`. The Windows page was written from documentation and never run. The Linux and x86-64 pages were run in virtual machines, partly under Rosetta; lines marked `[not run here]` were not.

`scripts/mc` is the toolbox (Python 3.9+, no packages). Run it by full path; call it `mc` below.

| Step | Command | Question it answers |
|---|---|---|
| plan | `mc probe` | What is this machine, and which of its traps apply? (`--diff other.json`: what breaks on another one) |
| | `mc rival f.c` | Which loop does clang make, what is its floor per byte, so is there room to win? |
| | `mc super "EXPR"`, `--neon --mask "c<32\|\|c=='\"'"` | What is the shortest sequence for this, on the range only I know? Searches all short ones, then runs the words on every input (about 1 s) |
| | `mc insn "<asm>"` | What latency and throughput does this chip measure? (`--each "a" "b"`: one line per choice; `--pair "a" "b"`: do they share a unit?) |
| write | `mc new kernel NAME "SIG"` (`--words`: hex listing, also for `cli`; `--sme`: streaming mode), `mc new cli\|window\|doc\|jit\|threads NAME` | Where do I start? Stub, oracle and race script, or a tool, a 120 Hz window, a text editor in an app bundle with safe save, a run-time code writer or an all-P-cores job that already runs |
| | `mc imm 860.0` | What are the shortest words that load this constant? |
| | `mc enc`, `mc dis -f` | What are the bytes of this, what does each bit field say? (`enc --ren x0=x9 f.words` renames registers) |
| check | `mc words f.words -o f.bin` | Is each hex word the instruction I meant? |
| | `mc lint f.s` | Does it read a register nobody set, lose flags, break the ABI (then it prints the save and restore lines, or free registers), rely on code the linker may delete, drop the count of a `write`, or wait for a value it does not need? (Registers shared or returned on purpose: declare them, `// lint: global x19-x28`, `// lint: returns x0, x2`; `--contracts` proposes the lines. `--delay-load`: for `-delay_framework`. Whole program: all files in one call with `-I DIR`, `--save base.txt` once, then `--baseline base.txt` after each edit shows only what is new) |
| | `mc call f.words u8:1,2,3 3` | What does it return? Runs the raw words, 0.06 s |
| | `mc step f.s --set x0=@b --buf b=u8:1,2,3` | What did each instruction change? |
| prove | `mc race` | Is it correct, ABI-clean and faster than `clang -O3 -mcpu=native`, and how far from its floor? (A random mix of sizes 0 to 63 is timed by default, branch misses included, and a `tiny` line names each loss at 1 to 8 items. `--dist 0-63:90,4096:10` or `@FILE`: your mix; `--steps`: which size costs a jump; `--md`: table for a README) |
| | `mc race --mutate` | Would the race see a bug? Breaks one instruction at a time, runs the same fuzz on each copy, names each one that no case runs or notices |
| | `mc floor f.s` | What is the least this loop can cost, and what limits it? (not an M4: run `mc insn --table` once, 20 s) |
| ship | `mc build`, `mc emit` | Link and sign, or write the executable with no assembler and no linker |
| | `mc bind f.s "SIG" --run` | How do I call it from C, Swift, Rust, Zig, Go or Python? Header, object and a program for each, all run on one input |
| | `mc audit BIN` | What did I ship: size, imports, ISA level, x18, W+X, signature? (`--diff OLD`: what changed) |

**Shortest path for a hot loop:** `mc new kernel`, write the C oracle, `mc rival` it, answer the four `?` lines in the stub, write the body, `./race.sh --no-time` until it passes, `./race.sh --mutate` until no line says NOT RUN, then `./race.sh`. On a wrong result the race prints the `mc step` line that replays the failing case: run that before you reread your code. `references/worked-log.md` shows the whole trip once, from 0.5x to 15x.

**Shortest path for a whole program:** read `references/programs.md`. Register contracts at the top of the file, lint baseline on day one, a test driver against the original before the code, `mc new cli` or `mc new doc` as the start, hostile text through load and save. When it works, sample it and send the hottest routine down the path above: do not skip `mc rival`, `floor` and `race` because the program is large.

## 1. Know the machine

Run `mc probe` first. Plan with its output, not with memory: feature flags, vector width, page size, line size and the trap list differ between an M1, an M4, a Zen 5 and a cloud ARM box. Do not quote latency tables from memory. Apple publishes none and `llvm-mca` models every Apple core as one old 6-wide design. If a decision depends on a number, measure it with `mc insn`.

## 2. Think in this order

1. **State.** What is the least state the problem has, in bits? Write the bit layout down before any instruction.
2. **Shape the data so that the question becomes one instruction.** This is where the big factors come from. Look for the layout in which your inner loop turns into `and`, `tst`, `cnt`, `tbl`, a compare mask or a shift. Put sentinel bits in the data so bounds checks vanish. `references/layouts.md` has the layouts that worked and the places where clang is weak.
3. **Delete loops and branches.** Can one register hold the whole object? Can a prefix-OR, popcount or carry chain do all columns at once? Can all candidates be tested at once and the first hit found with `rbit`+`clz`? A mispredict costs more than a dozen vector instructions. Keep one branch if it is predictable and the caller waits for the result (`race --serial`): it cuts the latency. A function that is called now and then: `race --cold`, where small code beats wide code.
4. **Register map.** Write it as a comment: which register holds what, for how long. Constants that live across the loop go in registers once.
5. **Dependency graph.** Longest chain = latency bound. Instruction count / issue width = throughput bound. Widen until the two meet. Unroll for latency, not by habit.
6. **Offsets.** Hot scalars near the base register: AArch64 `ldp` w/s reaches only -256..252, x/d -512..504. Bulk data last. One state block with fixed offsets beats many symbols.
7. **Now write the words.** Look in `references/idioms.md` first: 40 small questions (clamp, find a byte, flood fill in a register, parse digits, page-safe tail, exact store) and byte classes in checked words. Not there: ask `mc super` before you settle for your first idea.

**Stop rule.** When the measured cycles are within about 5% of the floor of `mc floor`, instruction order has nothing left. Change the layout or the algorithm, or stop and report.

Worked example (from `examples/bitboard/core.words`). A grid row is a 16-bit lane whose wall bits are always set. A 4x4 shape is 4 lanes, so it is one x register. Collision is `lsl`, `ldr`, `tst`: no cell loop, no bounds check. To score a grid, a prefix-OR `s` of the rows gives all three features as popcounts: heights `cnt(s)`, holes `cnt(s & ~v)`, bumpiness `cnt(s ^ s>>1)`. 93 words, no loop, 8 ns against 29 ns for clang on the same bit trick and about 435 ns for the per-cell loop anyone would write first (M4 Max, busy machine). Layout gave 15x, hand scheduling and NEON gave 3.5x.

## 3. Write at the right level

- **Words** (`.words` listing: `8b030408 ; add x8, x0, x3, lsl #1`). Use for leaf kernels, code for a machine with no toolchain, JIT templates, or when the user wants machine code in the strict sense. You write the hex, `mc words` judges it. Read `references/encoding-aarch64.md` (SIMD: `encoding-aarch64-simd.md`) or `references/encoding-x86_64.md` first.
- **Assembly**, one line per instruction, few macros. Use for the body of a program: calls, imports, UI, long control flow. On AArch64 it maps 1:1 to words.
- **No toolchain, or the user said "no assembler":** `mc call` and `mc emit` run on Python alone. `mc dis` needs an objdump. `mc words`, `enc`, `imm`, `step`, `super`, `build` and `race` call the assembler or C compiler, to check you or to build the test: say so in the report if you use them.
- Link both with `mc build core.words app.s -o app --framework AppKit`. Labels in a listing become symbols, so never hand-count offsets between the two.
- C is allowed as an **oracle and rival**: a slow obvious reference to fuzz against and a fast one to race. It never ships. If the user wants C to ship, this is the wrong skill.

The OS supplies window, GPU driver and sound. Say so; do not claim that those are yours. Metal shaders are source that Apple's driver compiles. If "all mine" matters, draw the pixels with NEON into an IOSurface: a full Retina frame fits easily in 8.3 ms.

## 4. Prove it, in small steps

Assemble after each routine, not after a thousand lines. Then:

1. `mc words`: zero mismatches.
2. `mc race`: random inputs, guard pages, callee-saved canaries, then timing with a confidence interval. "Faster" is a claim only when the interval excludes 1. Report ties and losses. A search or a check leaves early on random bytes: race it again on data that runs to the end (`in u8 s[n]=97..122`, or `--gen G.c`), with the hit at each place.
3. `mc race --mutate` before you say "correct" (13 to 84 s for the examples here, on a busy M4 Max). NOT RUN is code the PASS says nothing about: give it a size, a range, `--specials` or `--gen`, or delete it. NOT SEEN is a missing test, an instruction you can delete, or a choice that changes only speed: read each one and know which.
4. Whole program: give it headless modes written in the same assembly: render to a file and look at the picture, `--bench`, and a live mode that counts real display ticks. Then drive real input through the real window.
5. Look at a picture of each target, rendered from the exact sources you package. A test that passes says nothing about a file nobody merged.
6. `mc audit`: no x18 on Darwin, no W+X, ISA level the target has.

A goal with no oracle ("fluid", "soft", "fills the gaps") needs a meter first: turn each rule of the user into a number with a limit, and test each effect in the smallest scene where only it happens. `references/simulation-log.md` assesses one such job, with the 30 variants that were scanned with the wrong experiment.

If a check fails, suspect the checker, the oracle and the code equally, and find out which. A check that has never failed is unproven: plant a bug once (`--mutate` does it for a kernel).

**The yardstick belongs to the user.** Write the oracle, the signature and its ranges before the kernel. To make a red race green, change the words. If the oracle was wrong or a limit has to move, change it openly: say what, why, and what is no longer checked. The race prints THE YARDSTICK CHANGED when it passes only after such a change; copy that line into the report.

Mistakes that assembled cleanly and were still wrong. Look for these in your own code:

- Branch offsets counted by hand after inserting a line. Recount, or let `mc words` tell you.
- Double constants built with `movz/movk`: compute the bits, do not recall them.
- A register assumed live across a call. Everything outside x19-x28, d8-d15 (low halves only) dies.
- Flags assumed live across an instruction that sets them, or killed by one that does not.
- `ldrb`/`ldr w` zero-extend, `ldrsw`/`sxtw` do not happen by themselves: a negative w index in an x address is a wild pointer.
- 8-bit fades: premultiplied colour rounds to zero before alpha does, so the tail of a fade darkens.
- Variadic calls (`printf`, `open` with a mode) take their variable arguments on the stack on Apple arm64, not in registers.
- A scalar write (`fadd s16`, `ldr s16`, `fmov s16`) clears the other lanes of v16. Give scalar work its own registers. `ldr d1` over a live `s1` is the same slip in the load form; carry a double you only copy in an x register (`mc lint`: `half-read`).
- A callee that got one more argument, and a caller nobody told: x1 holds what the last call left (`mc lint`: `stale-arg`).
- `fcvt h7, s7` then a read of s7, or the reverse: the narrower view is not the value any more (`mc lint`: `half-read`).
- A base register used as its own scratch: `adrp x9` ... `add x9, x9, x9` (`mc lint`: `lost-base`). The same for a macro that loads a constant into the register that counts your loop.
- A path that no case enters: the tail of a loop for 3072 bytes and up was wrong, and the race passed. `mc race` now adds sizes next to such a constant in the code, but not for a limit it cannot read (from a table, from two registers): `--mutate` names the path, `--n 3073,3085,4099` enters it.
- A tail that stores 16 bytes past the end of a row: right in each picture until the row is the last one of the buffer.
- `ccmp` compares with 0 to 31 only, and its flag value is 0 to 15. For a larger constant put it in a register.
- A count that nobody compared: `write`, `CFStringGetBytes` and others stop early and say so only in x0 (`mc lint`: `dropped-result`). This one destroys user files.
- `.subsections_via_symbols` with `-dead_strip`: a short branch, `adr` or fall-through past a named label loses its target (`mc lint`: `split-atom`). Leave both out of a program.
- `_objc_msgSend$selector` stubs abort unless the image has an `__objc_imageinfo` section.

## 5. Read what the job needs

- An app or a tool with many routines: `references/programs.md`
- A proof, for all inputs: that a routine stays in its memory and ends (NoCompiler, Lean), or that a short piece gives the right result (zerolang, z3): `references/prove-no-fault.md`
- Any macOS program, window, Metal, objc from asm, signing, JIT, linker flags: `references/macos-arm64.md`
- Linux syscalls, static ELF, feature detection, perf: `references/linux.md`. Smallest binaries: `examples/tiny-elf/` (253 and 191 bytes). x86-64 Linux from a Mac: `scripts/x86-vm.sh` runs it on a real x86-64 kernel
- Windows ABI, PE, imports: `references/windows-x64.md` (written from documentation, not run)
- Making it fast on M-series: `references/apple-silicon-tuning.md` (measured on one M4 Max; re-measure with `mc insn` on any other chip)
- Beating the compiler, worked kernels with wins and losses, when not to bother: `references/optimize.md`, `assets/kernels/`
- One kernel from first draft to its floor, with the numbers of each step: `references/worked-log.md`
- A simulation, or anything tuned by eye: model, meters, order of work, what went wrong: `references/simulation-log.md`
- A whole app with many builders, frame-by-frame checks, the user's words as tests, a regression found by ablation, a DMG for other Macs: `references/ship-log.md`
- The same assembly core on iPhone, iPad and Mac, the Simulator with no Xcode project, blocks and Game Center from asm, store signing and uploads: `references/apple-ship.md`
- Small questions in checked words: `references/idioms.md`; the x86-64 set (32 functions, AVX2 level): `references/idioms-x86_64.md`
- A complete program to copy from (AppKit window, IOSurface swap chain, display link, all pixels from three NEON kernels at 1.25 cycles each): `examples/plasma/`

Kernels to copy from. The gain is against clang `-O3` on the M4 Max:

| Need | Example | Gain |
|---|---|---|
| Sum of bytes in SME2, with a NEON rival and the size where they cross | `examples/sme-sum/` | wins from about 16 KB; call the NEON one below that |
| Count matches, one branch-free tail | `examples/countge/` | 15.5x |
| Count each byte value, in raw words | `examples/histogram/` | 1.03x to 1.25x on random bytes, 2x to 19x on runs |
| Keep the values under a limit, no branch on the data | `examples/filter/` | 1.3x to 6.8x |
| An image with strides, in place or not | `examples/premul/` | 1.6x to 5.5x |
| Popcount of big bitmaps | `examples/popcount/` | 2 vector ops per 16 bytes, clang needs 4 |
| A search with one predictable branch | `examples/json-escape/` | 11x to 28x |
| Index of the smallest float | `examples/argmin/` | 8x to 18x from 256 floats up |
| Running sum, the chain cut to one carry per 16 values | `examples/prefix/` | 2.4x |
| A decoder that checks as it goes, one `tbl` for value and check | `examples/hexdec/` | 19x |
| Text with three paths (bulk, tail, missing page), and a proof for input that random bytes cannot reach | `examples/utf8/` | 7x to 16x on text, 39x on ASCII |
| Shapes on a grid: fit, rest, full rows, three features with no loop | `examples/bitboard/` | 15x from the layout, 3.5x more from the words |

## 6. Other people's machines

Tune for the host by default. If the result leaves this machine, ask what it must run on or choose the oldest chip of that family, check with `mc audit --baseline apple-m1` (or `x86-64-v3`), and gate newer instructions (SME2, AVX-512) behind a run-time feature test with a baseline path. Tuning numbers do not transfer; layouts do. To hand an app to other Mac users without a Developer ID: `references/ship-log.md`, "Ship to other Macs". For the App Store, TestFlight or an iPhone: `references/apple-ship.md`.

## 7. Report

For a written report fill `assets/templates/REPORT.md`. State, in this order: what runs and how to start it; measured numbers with chip, OS and rival; what is hand-written words, what is assembly, what the OS supplies; what you did not test. For each claim name its kind of evidence: proved for all inputs (and under which contract), tested on N cases, measured on this chip, or not checked. A tool that is missing gives "not run", never "passed". One failed or tied race told plainly is worth more than five adjectives.
