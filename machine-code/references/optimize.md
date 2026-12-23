# Beating clang by hand

Read this before you write a kernel for speed, and again before you claim it won.

Numbers: Apple M4 Max P core, macOS 26.6.2, Apple clang 21 `-O3 -mcpu=native`, load average about 35. Kernels, C rivals and the racer are in `assets/kernels/` (`./run.sh fuzz`, `./run.sh time jsonscan`). `time` runs five processes and prints median, range and a verdict. Without SME2 (M1 to M3) it skips the SME kernels. Per-instruction costs are in `apple-silicon-tuning.md`.

## Method

1. **Name the bound before writing.** Count what one iteration needs per resource and divide by the width: loads / 3, stores / 2, loads + stores / 4 (a `ldp q` is 2; real loops reach 4.2 to 4.5, so `mc floor` can read 5 to 10% high), NEON ops / 4, integer ops / 8, total / 10. Then find the longest loop-carried chain in cycles. The largest number is the floor. If clang already sits on it, stop.
2. **Read clang's output** (`clang -O3 -mcpu=native -S`). Look for what it was not allowed or not able to do:
   - float reductions stay serial: reordering changes rounding, so `-O3` may not
   - loops with a data-dependent exit stay scalar (clang 21 and Homebrew clang 23 both did this on `jsonscan`)
   - table lookups stay scalar: it did not turn a LUT loop into `tbl`
   - it does not know your value ranges, alignment, or which inputs are common
   - it does not emit SME for plain C loops here
3. **Pick a lever** from the kernels below. Change the algorithm first, the instruction choice second, the order last. An out-of-order core with a 10-wide front end forgives order.
4. **Write it**, with tails. Overlap the last vector when n >= one vector; go scalar or predicated below that. Never read past the end.
5. **Prove it**: fuzz against the C rival with buffers flush to guard pages on both sides, sizes 0, 1, and every vector width +-1, plus an ABI canary. A fast wrong kernel is worth nothing.
6. **Race it** interleaved, on your real sizes, with an interval, **in at least five separate processes**. One process can give a tight interval around a wrong ratio (see below). Claim a win only when all of them agree. Race three rivals: plain C, the best C you can write (`-Ofast` if rounding may change, intrinsics), and the system library.
7. **Compare with the floor.** More than 20% above it means a chain or a port you missed. At the floor, stop.

Timing mistakes made while producing this file: calibrating the repeat count from a cold first call (counter overhead landed on one side and showed a fake 45% loss), and a `memset` loop the compiler deleted (it "ran" at 2570 B/cycle). Check that the absolute cycles are possible.

Two more, found by racing code against itself (A/A). Do that before you trust any racer:
- Identical code showed up to 25% on calls under 10 ns and 6% under 25 ns. `run.sh` uses dead bands of 25%, 5% (under 100 ns) and 1%. A 3% win on a 5 ns call is noise.
- Per-process modes: the same binary ran the C `sgemm` at n = 8 in 0.76 or 2.92 cycles per fma, constant within a process. A single run says "hand 0.65x" or "hand 2.5x", each with a narrow interval.

Also place hot loops of 16 instructions or fewer at `.p2align 6`: straddling a 4 KB boundary doubles them (`apple-silicon-tuning.md`).

## Kernel 1: `jsonscan`, movemask without movemask

(A faster one is `examples/json-escape/`: 3 ops per 16 bytes, a branch-free short path. This one shows the index trick.) Find the first `"`, `\` or byte below 0x20. Lever: wide compare, then turn a byte mask into an index.

NEON has no `pmovmskb`. Substitutes, by need:

| Need | Sequence | Cost |
|---|---|---|
| Any hit? | `umaxv b,v` + `fmov w,s` + `cbnz` | latency hides behind the predicted branch |
| Index in 16 bytes | `shrn v.8b, v.8h, #4` + `fmov x,d` + `rbit` + `clz`, then `lsr #2` | 4 bits per byte |
| Index in 64 bytes | `and` each mask with 1,2,4..128, three levels of `addp`, `fmov`, `rbit`, `clz` | 1 bit per byte, the true movemask |
| Count | `sub acc, acc, mask` (masks are -1), `uaddlv` at most every 255 rounds | stays in vector registers |

Second lever, range tricks: `(b ^ 2) < 33` covers both `b < 0x20` and `"`, so three classes need two compares.

| n | Hand, cyc/B | vs clang -O3 | vs same algorithm in intrinsics |
|---|---|---|---|
| 8 | 1.75 | 0.8x to 1.2x, no verdict | no verdict |
| 24 | 0.33 | 4.1x to 6.1x | 1.9x (overlapping tail instead of byte loop) |
| 64 | 0.13 | 11x to 15x | 1.06x, inside the noise band |
| 1024 | 0.085 | 17x to 24x | 1.09x |
| 64K | 0.083 | 16x to 24x | 1.09x |

The algorithm gives 18x. Assembly over intrinsics gives 9%, because clang inserted a needless `shl` + `cmlt` before `umaxv`. If 9% does not matter to you, ship the intrinsics.
Floor check: 16 classify ops + 3 `orr` + `umaxv` + `fmov` = 21 per 64 B, / 4 = 5.25 cycles. Measured 5.3, so it is done. Clang's two extra ops predict 5.75; it measured 5.8.

## Kernel 2: `b64enc`, table lookup

`tbl` with four registers is a 64-entry byte LUT, 16 lookups at once. `ld3` and `st4` do the 3-way and 4-way interleave. `sli` (shift left and insert) replaces shift + or.

| n (input bytes) | Hand, cyc/B | vs clang -O3 |
|---|---|---|
| 12 | 1.12 | 1.03x, tie |
| 47 | 1.02 | **0.98x, tie** |
| 192 | 0.17 | 5.6x |
| 3072 | 0.17 | 5.7x |
| 768K | 0.17 | 5.9x |

Below 48 bytes both run scalar code, and clang's scalar code is as good as mine. Floor: `tbl` x4 (3) + `st4` (2) + `ld3` (1) + 8 shifts and ands / 4 (2) = 8 cycles per 48 B if they all compete for the same units. Measured 8.1.
- `tbl` returns 0 for indexes out of range. `tbx` keeps the old destination byte instead: chain `tbl` and `tbx` (index minus 64 each time) for 128 and 256-byte tables. The 256-byte chain was checked for correct output here, not raced.
- `tbl` with one register is a 16-entry nibble LUT at 4 per cycle. Splitting a byte into two nibble lookups and an `and` classifies any byte set.

## Kernel 3: `dotf32`, multi-accumulator reduction, then SME

`-O3` must keep one serial `fadd` chain: about 2.1 cycles per element once the array is long. Hand code may reassociate only if you accept different rounding. Say so in the header.

| n floats | NEON hand vs -O3 | NEON hand vs -Ofast | SME hand vs -Ofast |
|---|---|---|---|
| 16 | 1.01x | 0.8x to 0.9x, no verdict | 0.02x |
| 64 | 3.3x | 1.13x to 1.2x, no verdict | 0.04x |
| 256 | 5x | **0.7x to 0.97x** | 0.12x |
| 1024 | 10.5x | 1.06x | 0.4x |
| 4096 | 12.1x | 1.24x | 1.4x to 1.6x |
| 16K | 12.2x | 1.30x | 3.1x to 3.8x |
| 256K (L2) | 8.0x | **1.00x** | **5.8x to 7.0x** |
| 1M (L2) | 8.0x | **1.00x** | **5.5x to 7.1x** |
| 64M (DRAM) | 7.6x | 1.01x | 1.5x |

- `-Ofast` unrolls to 4 accumulators. The fma chain limits it (3 cycles / 16 floats). Eight accumulators move the limit to the loads: 16 `ldr q` / 3 per cycle = 5.3 cycles per 32 floats, measured 5.5. More accumulators cannot help.
- Outside L1 the NEON load path (27 B/cycle) is the limit and no scheduling fixes it. Both versions tie.
- SME loads 4 z registers at about 235 B/cycle from L2. `ld1w` x4 + `fmla za.s[vgx4]` uses that. Entry, exit and the result trip cost about 350 cycles, so it loses below roughly 4096 floats. Against Accelerate `vDSP_dotpr` it is 1.1x to 1.3x at 4096 and 5.4x to 6.6x at 1M.
- The n = 256 loss shows in this racer and varies by process. It vanishes in a separate harness that calls the kernel directly (45.0 against 44.6 cycles, 22 process launches). Cause not established; a 4 KB straddle is ruled out. Short-loop results depend on the caller's branch history.

## Kernel 4: `lineclear`, branch-free bitboard work

A grid of 24 rows of 10 bits: remove full rows, close the gaps, return the count. Lever: `tbl` as a compress instruction, driven by a mask-indexed table (256 x 16 bytes).

The useful trick: give lane i the weight `256 + (1 << i)`. One `addv` then returns the mask in the low byte and the number of full rows above it.

| Board | Hand, cycles | vs branch-free C | vs branchy C |
|---|---|---|---|
| no full rows | 5.1 | 2.9x | 2.8x |
| 1 row in 64 full | 5.1 | 4.8x | 3.7x |
| 1 row in 6 full | 5.1 | 3.3x | **8.5x** |

- Branchy C goes from 14 to 44 cycles as the data gets random. The hand version does not move.
- Clang made the branch-free C into `cmp; cset; sub` per row: a good scalar loop, and I found no better scalar one. The win comes from working on 8 rows at once.
- These are throughput figures on independent boards. If each board depends on the last result, latency counts instead: not measured.
- The table takes 4 KB of L1. In a program short of L1, race it in place.

For 64-bit boards (chess, Othello, life) stay in `x` registers unless you have two or more boards: `x` logic has latency 1 and 8 per cycle, NEON logic 2 and 4. `rbit` + `clz` is ctz in 2 cycles. Popcount is `fmov d,x; cnt; addv; fmov`, with a 10-cycle register crossing in it (this core has no scalar `cnt`, `FEAT_CSSC` = 0), so batch popcounts in NEON.

## Kernel 5: `sgemm`, SME outer products

n x n f32 multiply. Lever: `fmopa` does 256 fused multiply-adds per instruction, 1 per cycle when you rotate over 4 tiles (latency 4). It wants A by column, so transpose each 16-row strip through a tile: load rows horizontally, store them vertically.

| n | vs C, i-k-j loop, -O3 | vs Accelerate, default threads | vs Accelerate, 1 thread |
|---|---|---|---|
| 4 | 0.14x to 0.92x | 0.1x to 0.3x | 0.1x to 0.3x |
| 8 | 0.65x to 2.5x, no verdict | 0.2x to 0.4x | 0.15x to 0.4x |
| 16 | 4x to 16x | 1.3x to 1.9x | 0.76x to 0.89x |
| 32 | 12x to 30x | 0.83x | 0.84x to 0.90x |
| 64 | 27x to 53x | 0.85x | 0.84x |
| 256 | 47x | 0.87x | 0.80x to 0.88x |
| 1000 | 55x | **0.51x** | 0.97x |

- At n = 1000 it reaches 228 fma per cycle of a possible 256 (about 1.6 TFLOP/s at that run's clock).
- **The library wins.** With default threads it is 2x faster at n = 1000. With `VECLIB_MAXIMUM_THREADS=1` that lead shrinks to 3%: it was using a second SME unit, not a better kernel. Accelerate loses n = 16 with default threads and wins it with one, so that row says nothing about the kernels.
- The strip buffer lives on the stack: about 64 x n bytes. n = 8200 worked on a default 512 KB `pthread` stack, n = 9000 crashed. Give the thread a bigger stack above n = 8000.
- The C rival is the plain vectorised loop, not a blocked and packed one. 55x is against what people write, not against what C can do.
- Use this kernel when you may not link Accelerate, or as a base for a product the library lacks.

## When NOT to hand-write

- **A system library covers it**: `sgemm`, FFT, large `memcpy`, crypto. Apple's use the same SME and crypto units. Race the library before you start.
- **Short inputs with a scalar tail.** At 16 floats or fewer, at 12 to 47 bytes of base64 and at 8 bytes of `jsonscan`, no hand kernel above has a provable win. A masked or page-safe vector tail changes that: `examples/json-escape/` does the `jsonscan` job on random lengths 0 to 63 in 6.4 cycles, `jsonscan` needs 26, clang 67.
- **The array is in L2 or DRAM and NEON is your tool.** Clang's loop saturates the load path already. Change the data layout, block the loop, or go to SME.
- **The loop vectorises already.** Simple maps do. Raced: `a[i] = b[i]*3 + c[i]`, n = 1024, hand 180 cycles, clang 179, load floor 171.
- **One flag fixes it.** `-Ofast` (or `#pragma clang fp reassociate(on)`) took the dot product from 12x behind to 1.2x behind. `restrict` and a known trip count often do the rest.
- **Intrinsics get within 10%** and the code must run on two ISAs or be maintained by others.
- **The hot spot is under about 10% of run time.** An infinitely fast kernel then saves 10%.
- **The cost is a cache miss or a mispredict.** 115 ns of DRAM latency is 300 to 400 cycles. Fix the access pattern first.

Hand-write when the compiler may not (rounding, ranges), cannot (early exit, LUT, compress, SME), or the call runs on almost every item of a hot path longer than a vector or two.

## The same levers on x86 `[not run here]`

Checked code for most AVX2 cells: `references/idioms-x86_64.md` (results tested, speed not). Sources: Intel SDM and Intrinsics Guide, uops.info. Measure on the target before you quote a cycle.

| Lever | NEON / SME here | AVX2 | AVX-512 |
|---|---|---|---|
| Mask to bits | `shrn #4`, or `and` + 3 x `addp` | `vpmovmskb r32, ymm` | compares write `k` registers; `kmovq` |
| First set bit | `rbit` + `clz` | `tzcnt` (BMI1) | same |
| Unsigned byte compare | `cmhi` | none: `vpminub` + `vpcmpeqb`, or flip the sign bit + `vpcmpgtb` | `vpcmpub` |
| 16-entry LUT | `tbl` 1 register | `vpshufb` (per 128-bit lane; index bit 7 zeroes the byte) | `vpshufb zmm` |
| 64-entry LUT | `tbl` 4 registers | several `vpshufb` + blends, or range arithmetic | `vpermb` (VBMI); `vpermi2b` gives 128 entries |
| Compress | `tbl` + mask table | `vpermd` + table, or `pdep`/`pext` to build the index (slow on AMD before Zen 3) | `vpcompressd`, `vpcompressw`/`b` (VBMI2) |
| 3-input logic | `eor3`, `bcax`, `bsl` | none | `vpternlogd`, any function |
| Byte dot product | `udot`, `ummla` | `vpmaddubsw` + `vpmaddwd` (saturates), AVX-VNNI `vpdpbusd` | `vpdpbusd` |
| fma accumulators | 8 from memory, 16 from registers | often 8 to 10 (latency 4, 2 per cycle) | same rule |
| Tails | overlap the last vector; `whilelo` in SME | overlap, or `vmaskmovps` | `k` mask from `bzhi` |
| Matrix | `fmopa` | fma micro-kernel, about 6x16 | 14x32 or so; AMX `tdpbf16ps`, `tdpbssd` |
| Zeroing | `movi v.2d,#0`, `mov x,#0` | `vpxor x,x,x`, `xor r32,r32` (idioms there, not on M4) | same |

x86 traps with no Apple equivalent: run `vzeroupper` before SSE code, watch 64-byte line splits, align hot loops to 32 bytes on cores with a uop cache, break the false output dependency of `popcnt`/`tzcnt` on older Intel cores, and expect a lower clock under heavy AVX-512 on older server parts.
