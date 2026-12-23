# Apple silicon tuning facts (measured)

Read this when you schedule, unroll, or choose instructions for an Apple core, or when a cycle count surprises you.

Every number was measured on **Apple M4 Max (12P+4E), macOS 26.6.2**, load average about 35. Units are core cycles unless marked.
M1, M2 and M3 differ: `[not run here]`. Re-measure with `mc insn "<asm>"` and `assets/kernels/membench.c`.
A second pass rebuilt about 70 of these numbers with a separate harness and corrected the rows on atomics, store forwarding, `mov v` and loop placement. `mc insn` agreed on 29 instructions, except that it reached 0.25 for `fmla` and `udot` where a 24-register rotation gave 0.30.

## How to measure here

- `thread_selfcounts(1, uint64_t[2], 16)` (libSystem, private, no header) returns this thread's {instructions, cycles} **without root**. Kind 2 returns that pair per core type, P first, so you can drop samples that ran on the wrong core. One call pair costs about 380 cycles: subtract it.
- Use cycles, not ns. The P clock drifted between 1.8 and 3.9 GHz during these runs. A dependent `add` chain stayed at 1.000 cycle throughout: use it as the sanity check.
- `cntvct_el0` ticks at 1 GHz here (`cntfrq_el0` = 1000000000), but `mach_absolute_time` still ticks at 24 MHz (timebase 125/3). Read the frequency of the one you use; never mix them.
- QoS `USER_INTERACTIVE` lands on P, `BACKGROUND` on E. No hard affinity exists. CPU 0-3 are E, 4-9 and 10-15 are the two P clusters.
- Break value patterns when you time loads. This core predicts load values: `ldr x3,[x3]` on a self-pointer ran at 0.35 to 1.27 cycles, a 16-entry chase at 0.6. The real latency is 3. Addresses at a constant stride are guessed too: a chain of 100 `mul` whose inputs lay at a fixed stride ran in 279 cycles now and then, where 300 is the least. Visit inputs in an order with no fixed stride.
- **Keep the unroll under about 64 copies when you time memory operations.** With 100 or more distinct store-to-load or atomic sites in one loop, `ldadd` goes from 7.0 to 10.5 cycles and a slow store forward from 5.5 to 9.8. Real loops get the low figure. `mc insn` unrolls further, so it reports 10.5 for `ldadd`.
- Run the binary several times. The same binary settled into different speeds per process: a C loop nest with 8-iteration inner loops took 390 or 1495 cycles, steady inside each run, about 16 cycles per inner loop apart. Turning ASLR off did not change it. Cause unknown.

## Width

| Per cycle | P | E |
|---|---|---|
| Instructions, any mix (`nop`, or 4 add + 4 NEON + 2 ldr) | 10 | 5 |
| Simple integer (add, and, lsl, ubfx, clz, rbit, rev, ror) | 8 (7.6 to 7.9 seen) | 4 |
| Flag setters (`cmp`, `adds`), flag readers (`csel`, `cset`, `adc`) | 4 | `cmp` 3, `adds` 2, `csel` 4 |
| Shifted-operand add (`add x,x,x,lsl #n`) | 4 | 2 |
| `mul`, `umulh`, `umull` | 3 | 1 |
| `bfi`, `bfxil`, `extr`, `crc32x` | **1** | **1** |
| NEON, 128-bit, almost all ops | 4 | 3 (multiply and fma class 2) |
| Loads (x, q, or `ldp x,x`) | 3 | 2 |
| `ldp q,q` | 1.5 (48 B/cycle) | 1 |
| Stores (x, q, or `stp x,x`) | 2 | 1 |
| `stp q,q` | 1 (32 B/cycle) | 0.5 |
| Branches, not taken / taken | 3 / 2 | 2 / 1 |

A loop costs at least 1 cycle per iteration (one taken back edge). Pack at least 8 to 10 instructions per iteration.

## Latency and reciprocal throughput

Format: latency / reciprocal throughput. "acc" is latency through the accumulator.

| Integer | P | E |
|---|---|---|
| add, logic, shift, ubfx, clz, rbit, csel, adc | 1 / 0.13 (csel, adc 0.25) | 1 / 0.25 |
| `add x,x,x,lsl #n`, `eor x,x,x,ror #n` | 2 via the shifted operand, 1 via the other / 0.25 | 2 / 0.5 |
| `add x,x,w,uxtb` | 1 | 1 |
| `bfi`, `extr` (2 via the high-index `extr` operand) | 1 / **1.0** | 1 / 1.0 |
| `mul`, `umulh`, `smulh` | 3 / 0.33 | 3 / 1 |
| `madd` | 4 via multiplicands, **1 acc** / 0.35 | acc 1 / 1 |
| `udiv x` | 7 to 9 / **2** | small values 7, large about 21 / 21 |
| `crc32x`, `crc32cx` | 3 / 1 | 3 / 1 |

| NEON and fp | P | E |
|---|---|---|
| add, logic, cmeq, cmhi, smax, addp, ushr, ushl, cnt, dup lane, ext, zip | 2 / 0.25 | 2 / 0.33 |
| `tbl` 1 or 2 registers | 2 / 0.25 | 2 / 0.33, 2 regs 0.5 |
| `tbl` 3 registers | not measured / 0.5 | |
| `tbl` 4 registers (64-byte LUT) | 4 / 0.75 | 4 / 1.5 |
| `tbx` 1 register, `bsl` | 2 / 0.33 | 2 / 0.5 |
| `eor3`, `bcax` | 2 / 0.25 | 2 / 0.5 |
| `shrn`, `umaxv`, `addv`, `uaddlv`, `uabd`, `fcvtzs`, `scvtf`, `frintn` | 3 / 0.25 | 3 / 0.33 |
| `mul.4s`, `umull`, `pmull` | 3 / 0.25 | 3 / 0.5 |
| `mla`, `udot`, `uadalp` | acc 3 / 0.25 to 0.30 | acc 3 / 0.5 (uadalp 0.33) |
| `ummla` | acc 6 / 0.6 | acc 6 / 1 |
| `bfmmla` | acc 5 / 2 | acc 5 / 3 |
| `fadd` | 2 / 0.25 | 2.5 / 0.33 |
| `fmul` | 3 / 0.25 | 4 / 0.5 |
| `fmla`, `fmadd` | 3 / 0.25 | acc 3, multiplicand 4 / 0.5 |
| `fmax` | 2 / 0.25 | 2 / 0.33 |
| `fdiv.4s`, `fdiv d` | 8, 10 / 1 | 9, 10 / 2, 1 |
| `fsqrt d` | 13 / 2 | 13 / 2 |
| `fcmp` + `fcsel` | 4 for the pair / 0.5 each | 4 |

| Crypto | P | E |
|---|---|---|
| `aese` (state operand) | 2 / 0.25 | 2.5 / 0.33 |
| `aese` + `aesmc`, adjacent, same register | **2.2 for the pair** / 0.25 per pair | 2.3 / 0.5 |
| `sha256h`, `sha256su0` | 4 / 2, 2 / 1 | same |
| `sha512h`, `sha1h` | 2 / 2, 2 / 1 | same |

| Crossing register files (round trip) | P | E |
|---|---|---|
| `fmov x,d` + `fmov d,x` | **10** | 7 |
| `umov` lane 1 + `ins`, or `dup v,x` + `fmov` | 12 | 9 |
| `cmeq` + `shrn` + `fmov` + `dup` | 17 | 14 |
| `fjcvtzs` + `scvtf` | 16 | 12 |

Throughput of crossings: `fmov x,d`, `umov` and `fcvtzs x,d` 2 per cycle on P and E, and `fcmp` shares those 2 slots. `fmov d,x`, `dup v,x`, `ins v,x` and `scvtf d,x` go through the load slots: 3 per cycle on P and 2 on E, loads included (12 `ldr` + 12 `fmov d,x` = 8.0 cycles on P, 12.0 on E). One `fmov x,d` also takes about 1.8 integer slots on P, none on E. Cross once per block, never inside a dependency chain.

Shared units, measured with 12 + 12 independent ops (M4 Max). Two kinds on one line take turns:

| Unit | P core, per cycle | E core, per cycle |
|---|---|---|
| `fdiv` (any width), `frecpe`, `frsqrte`, `sha256su0/su1`, `fjcvtzs` | 1 (`fsqrt` 0.5) | 1, and 0.5 for `.4s`/`.2d` `fdiv` and `frecpe` |
| `sha256h/h2`, `sha512h` | 0.5 | 0.5 |
| `eor3`, `bcax`, `bsl`, `tbx`, two-register `tbl`, `saba`, `frecps` | 4, as any NEON op | 2, shared with NEON multiplies, `fcmp` and `fmov x,d` |
| `bfi`/`extr` and `crc32` | 1 each, separate units | 1 for both, shared with `mul` |
| two decode slots | `madd`, `fcvtzs x,d`, `dup`/`ins`/`scvtf` from x, `ldp` | `extr`, `dup`/`ins`/`scvtf` from x, `ldp` |

Operand paths that differ (P / E core cycles): `fmla` by element 4 through the factors, 4 / **3** through the accumulator; `fmla`, `fmadd` accumulator 3 / 3 for singles and 3 / **4** for doubles; a shifted operand 2 / 2, the plain operand beside it 1 / **2**; `extr` 1 through the first source, 2 through the second; `sha256h` 4 through the state, 5 through the rest. Put the long chain on the short path.

`frecpe` + `frecps` is no way round `fdiv`: the estimate costs the same slot as the divide.

**Who gets a float result early.** `fadd`/`fsub`/`fabd` take 3 cycles and `fmul`/`fma` 4. The 2 and 3 you read in tables hold between these ops only:

| Core | Result goes to | `fadd` | `fmul`, `fma`, `frecps` |
|---|---|---|---|
| P | plain `fadd`, `fmul`, `fma` (any operand), `frecps` | 2 | 3 |
| P | the rest: `eor`, `fmax`, `fneg`, `fcsel`, `fcvt`, `faddp`, `fcmla`, by-element forms | 3 | 4 |
| E | `fadd` | 2.3 to 2.5 | 4 |
| E | the rest | 3 | 4 (fma to the accumulator of a fma, singles: 3) |

So keep sign flips and masks out of a float chain: use `fmls`, `fnmul`, `fsub` the other way round. A vector `mov` in between costs nothing on P; scalar `fmov d,d` costs 3.

**Flag setters beside vector work, E core only.** 12 `cmp` + 12 vector adds take 6.0 cycles, and 8.0 when the vector ops write one same register; 12 `adds` + 12 vector adds take 8.0. `add`, `csel` and `lsl` in their place add nothing, and the P core shows none of it. No simple rule fits, so `mc floor --chip m4-e` stays a lower limit there: in a NEON loop, keep one `subs` and no more.

**Operand side, P core only.** A register that the loop only reads should stand on one side. If one op reads it as first source and another as second, integer work slows: 12 `lsl d,x19,#3` beside 12 `add d,x19,x20` take 4.03 cycles, beside `add d,x20,x19` 3.02. Shifts, `ubfx`, `neg`, `mvn`, `sxtw`, `rev`, `clz` read their source on the second side; `add`, `and`, `cmp` with an immediate on the first; in `lsl d,n,m` the count `m` is the first. `add d,x19,x19` alone runs 4 per cycle, `lsl d,x19,#1` 8. Free of it: values the loop computes, registers set by `mov x,#imm`, NEON registers, the E core. A `mov` copy does not help, it names the same physical register. `mc floor` prints the swap to make; in 14 random loops of 24 ops it gained 2 to 7%.

Accumulators for fma: latency x throughput says 12, yet 12 chains gave 3.0 `fmla` per cycle and **16 gave 4.0**. If operands come from memory, loads cap you at 1.5 `fmla` per cycle and 8 accumulators are enough.

## Moves and zero idioms

- `mov x,x`: free when mixed with work (`add;mov` chain = 1.00). Long back-to-back chains are not: `add;mov;mov` = 1.9. `add x,x,#0` is the same thing.
- `mov w,w`, `uxtb`, `sxtw`: **not** free, 1 cycle. Keep values 64-bit clean so you can skip them.
- `mov v.16b,v.16b`: uses no NEON unit (10 per cycle), but it is free in latency only when other work surrounds it. In a bare chain it costs 1 to 1.6 cycles (`add;mov` = 3.6 against 2.0); with 8 or more independent instructions around it, `add;add;mov` = 4.0, free. After `fmla` it still cost 0.6. `fmov d,d`: never free, 2 cycles. Copy scalars with the vector form.
- Zeroing: `mov x,#0` and `movi v.2d,#0` run at 10 per cycle. **`eor x,x,x` and `eor v,v,v` are not zero idioms**: they wait for the old value and use an ALU. This is the opposite of x86.
- `movz` + up to 3 `movk` ran at 9.5 instructions per cycle, above the 8 ALUs, so a 64-bit constant costs decode slots only. Prefer it to a literal load.
- `adrp` + `add` pairs: 4.8 per cycle (9.6 instructions), also beyond the ALU limit.

## Fusion that shows in the timing

The pair must be adjacent. The vector pairs must also write the same register. P core, unless the row says E.

| Pair | Adjacent | With a `nop` between |
|---|---|---|
| `aese` + `aesmc` (also `aesd` + `aesimc`) | 2.2 cycles | 5.0 |
| `aese` + `eor` (last round) | 2.2 | not run; parts sum to 4 |
| `pmull` / `pmull2` + `eor`, either operand order | 3.0 | 5.0 (also 5.0 when `eor` writes another register) |
| `cmp` / `adds` / `subs` / `and` + branch | 2.7 groups per cycle | 2.0 to 2.2 |
| `fcmp a,b` + `fcsel d,a,b` or `d,b,a`, any condition, same size | **2.0**, 2 pairs per cycle | 4.0, 1 pair per cycle |
| E core: `fadd`/`fsub` + `fabs`/`fneg` on the same register, scalar or vector | 3.2 | 5.0 |
| E core: `fmul` + `fabs`/`fneg`, the same way | 4.6 | 6.0 |

So C's `a < b ? a : b`, NaN rule included, has the latency of `fmin` (which still runs 4 per cycle). Put nothing between the two.

No fusion seen in 86 pairs, adjacent against split by a `nop`, for units and for latency. Among them: `add`+`add`, `eor`+`eor` (x or v), `add`+`lsl`, `mul`+`add`, `cmeq`+`and`, `cmp`+`cset`, `cmp`+`csel`, `mul`+`umulh`.

## Branches

- Mispredict: about **16 cycles** on P and E (random `cbz` against the same loop with a predictable pattern, assuming half are missed).
- The predictor learns long patterns: a random sequence repeated every 16384 branches cost 3.3 cycles per iteration against 2.0 fully predictable and 9.8 random. Benchmarks on a small fixed input lie: use fresh data.
- `csel`/`cinc` removes the cost: 2.0 cycles per iteration on the random data.
- `bl` + `ret` to a tiny leaf: 2 cycles. `br x` to a stable target: 1 cycle.
- **A small loop that straddles a 4 KB address boundary loses a cycle per iteration.** P core, cycles per iteration, inside a page against across it: 4, 8 or 10 instructions 1.0 / **2.0**; 16 instructions 1.67 / 2.0; 20 and 24 instructions: no loss when split in the middle, 2.0 / 3.0 and 2.67 / 3.0 when one instruction sits before the boundary. E core: 4 instructions 1.0 / 2.0. Crossing 64 B, 1 KB or 2 KB costs nothing.
  Which loop gets hit changes with each link, so an unrelated edit can "slow down" a kernel. Put `.p2align 6` before a hot loop of 16 instructions or fewer: a loop that fits in 64 aligned bytes cannot straddle. Loop-head alignment has no other effect worth padding for (2 to 48 instructions at 16 offsets: within 20%).

## Memory, one P core

Load-to-use in L1: **3 cycles** for `ldr x,[x]` fed by another load, 4 for `[x,x]` and `[x,x,lsl #3]`. `ldr q` + `fmov x`: 10.

Random pointer chase, 128-byte stride:

| Working set | P cycles (ns) | E cycles |
|---|---|---|
| up to 128K (E: 64K) | 3 (0.8) | 3 |
| 256K to 3M | 25 to 28 (7) | 14 to 15 (256K to 1M) |
| 4M to 8M | 33 to 36 (9) | DRAM or SLC: 75 to 120 |
| 16M | 70 to 106 (28) | 213 to 227 |
| 20M to 32M | 130 to 337 (50 to 103) | 200 to 290 |
| 64M and up | 245 to 370 (110 to 130) | 195 to 285 |

The SLC shows as a ramp, not a plateau: other processes were using it. Treat the 20M to 48M rows as loaded-machine figures.

Bandwidth, one thread, bytes per cycle:

| | L1 (32K) | L2 (1M to 8M) | 32M | 512M |
|---|---|---|---|---|
| `ldp q` read | 48 | 27 | 27 | 26 |
| `stp q` write (`stnp` is the same) | 31 | 31 | 31 | 31 |
| `dc zva` (64-byte block) | 60 | 63 | 64 | 62 |
| `memcpy`, read + write bytes | 58 | 41 | 41 | 40 |
| SME `ld1b` x4 registers | **230 to 245** | **235 to 240** | 52 | 50 |
| SME `ldr z` | 115 | 118 to 124 | 50 | 50 |
| SME `ldr za` | 63 | 63 | 37 to 46 | 37 |
| SME `st1b` x4 | 63 | 63 | 48 | 32 to 35 |

Best DRAM rates seen, dot product over two 256 MB arrays: 112 GB/s with NEON, 138 GB/s with SME. NEON reads run at the same B/cycle from L2 and DRAM, so the core is the limit. `dc zva` zeroes at twice the speed of `stp`.

TLB (one load per 16K page):

| | P | E |
|---|---|---|
| First level holds | 128 to 160 pages (2 to 2.5 MB) | about 192 pages (3 MB) |
| Miss, second-level hit | about +11 cycles | +6 |
| Second level holds | about 3072 pages (48 MB) | between 2048 and 3072 pages |
| Beyond it | about +37 cycles on top | about +18 |

### Loads that share low address bits

Loads at different addresses get in each other's way when the low bits of the addresses agree. Rounds of 16 `ldr` at `base + k * spacing`, cycles per round (M4 Max, macOS 26.6.2):

| Spacing in bytes | 8, 16, 32 | 64, 192 | 128 | 256, 512, 1024, 4096 | 264, 272, 288, 4112 |
|---|---|---|---|---|---|
| P, `ldr x` or `ldr q` | 5.3 | 6.5 | 9.0 | **15.8** | 5.3 |
| E, `ldr x` or `ldr q` | 8.0 | 8.0 | **16.0** | 16.0 | 8.0 |
| P, 16 counters, load + add + store | 15.1 | 15.1 | 19.3 | 30 | 15.1 |
| E, the same | 16.0 | 16.0 | 31.6 | 31.6 | 16.0 |

- Equal modulo 256 on P, modulo 128 on E: 1 load per cycle in place of 3 and 2. 8 loads show the same factor, and on P 4 loads too.
- `ldp q`, or `ldr q` of two neighbours, hides it on E and weakens it on P (10.7 to 18.4).
- Stores alone: P 8.0 to 12.0 at multiples of 256, E nothing.
- Who meets it: counter tables side by side, rows of an image or matrix whose stride is a multiple of 256, columns of a structure of arrays that start on round addresses.
- Cure: make tables 8 to 64 bytes longer than the power of two. 1024 + 24 works, 1024 + 128 does not. With a stride you cannot choose, read four vectors of one row before the next row: at stride 128, 12.1 against 10.7 cycles for 32 loads; at 256 it gains little (13.5 against 12.6).
- Spacing of 8192 or 16384 runs into L1 ways as well: 16 counters, P 142 cycles at 16384, E 270 from 8192.

## Store forwarding and unaligned access

- Store then load of the same location through the **same base register and immediate** costs about **1 cycle** (P and E) when other work sits in the chain. This held with hashed values, so it is renaming, not value prediction. Spills are nearly free. A bare `str;ldr;str;ldr` chain with nothing between is worse: 3 to 5.
- Any other shape costs a real forward, **5 to 6 cycles** in a normal loop, 9 to 10 in code with 100 or more such sites: register-offset addressing, a different base register with the same address, a moved base (post-index), another store in between, `stp`/`ldp`, or a size change. On E: 1 to 1.6 for the fast case (`[x1,x26]` on both sides included), 5 to 7 otherwise, and 20 instructions between store and load already lose the fast case.
- Size mismatch does not add a penalty: `str x` then `ldr w` (low or high half), two `str w` then `ldr x`, and `strb` then `ldr x` all cost 6. Through a vector register (`str x`, `ldr d`, `fmov`): 11. Joining two words with `bfi` in a register costs 1: do not build a value in memory. `mc lint --all` marks it (`fwd-split`).
- A write to one lane keeps the rest of the register, so it waits for the last writer: `ld1 {v.s}[0]`, `ins`, `xtn2` 2 cycles, `fcvtn2`, `sqrshrn2` 3. A full write (`ldr s`, `fmov s`, `fcvtn`) waits for nothing: 3 to 4 per cycle. Start each turn of a loop with a full write. `mc lint` marks the other case (`lane-chain`).
- Unaligned loads and stores: no throughput cost, also across 64 and 128 bytes. Crossing a **16K page**: 29 cycles per load, 33 per store, 64 for a store-to-load round trip. Keep the split off the hot path, do not align everything.

## Atomics, barriers, sharing

Uncontended, same address, small loop, P (E): `cas` that succeeds 3.0 (3 to 4), `swp` 2.5 (6.3 to 7), `ldadd` or `ldaddal` **7.0** (6 to 8.5), `ldxr`+`stxr` 9.0 (17), `caspal` 16.6 (13). Acquire/release adds nothing. `ldadd` rotating over separate lines: 2.5 each. A `ldr`+`add`+`casal` increment is 7.1, equal to `ldadd`.

**A `cas` that fails its compare costs about 50 cycles on P** (49 to 56; E 14), also with no other thread near. A loop where half fail averaged 27. Load and compare first when failure is likely: test-and-test-and-set pays even without contention.

`ldar`, `ldapr`, `stlr`: 1 per cycle. `dmb ish`: 1.6. `isb`: 34. `mrs tpidrro_el0`: free. `mrs cntvct_el0`: 1 per cycle and not ordered, so put `isb` before it.

**Sharing granule: 64 bytes inside a P cluster, 128 bytes between clusters.** Two threads, 150 samples each, median ns per op (a second run at a lower clock gave 3.4 against 24 ns for the bold row, and the same pattern in each row):

| Distance between the two counters | `ldadd`, same cluster | `ldadd`, across clusters | plain `ldr;add;str`, same / across |
|---|---|---|---|
| 8 to 56 bytes | 7.0 to 7.2 | 13 | 1.03 / 1.2 |
| 64 bytes, inside one aligned 128 | **1.8** | **13.3** | **0.26 / 1.18** |
| 64 bytes, across a 128 boundary | 2.0 | 1.75 | 0.25 / 0.25 |
| 128 bytes or more | 1.8 | 1.7 | 0.26 / 0.25 |

**Chunk size** for a shared `ldadd` counter, best of 25, load about 9, two runs (12P M4 Max). Share of perfect speedup:

| work per chunk | 4 threads | 6 threads | 12 threads |
|---|---|---|---|
| 30 ns | 31 to 34% | 12% (slower than one thread) | 7% |
| 100 ns | 70% | 39% | 15% |
| 450 ns | 88 to 93% | 82 to 86% | 70% |
| 1.8 us | 92 to 97% | 88 to 94% | 84 to 90% |
| 14 us | 95 to 99% | 93 to 96% | 90 to 94% |

So 2 us or more per chunk. Smaller items: take 16 or 64 at a time.

**A kernel over gigabytes, from a host language.** `DispatchQueue.concurrentPerform` over chunks is enough. `popcount` (`examples/popcount/`) on 4 GB, load 25, 12P M4 Max: 78 GB/s on one core, 288 to 295 GB/s with any chunk from 256 KB to 32 MB. Past the L2 the memory is the limit, so cut to threads before you cut another cycle from the loop.

```swift
let parts = n / chunk                                   // chunk = 1 << 17 words; count the last n % chunk words after it
DispatchQueue.concurrentPerform(iterations: parts) { i in r[i] = popcount(b + i * chunk, chunk) }
```

One call costs (the kernel's 2 ns for 15 words included): Swift 2.1 ns, Go through cgo 17 ns, Python ctypes 240 ns. C, Rust and Zig emit the same plain `bl` as Swift; not timed. From Go or Python pass the whole array, never one item per call.

You cannot pin threads to a cluster, so **align and pad shared hot data to 128**. A test that only pads to 64 can pass on your desk and fail under load.

## SME2 (SVL 512 bits)

Arm's streaming unit sits outside the core. Apple gives each cluster one, shared by its cores (public reverse engineering; the two-thread Accelerate result in `optimize.md` fits it, no direct test here).

- Entry is cheap: `smstart sm` + `smstop sm` = **36 cycles** (E 30). `smstart za` + `smstop za` = 24.
- Getting data back is not. Enter, load, store, leave, read the result with NEON: **220 to 260 cycles**. `fmov x,d` + `mov z,x` round trip in streaming mode: 85 to 93.
- **A branch on a vector compare costs about 90 cycles** (`cmpeq p` then `b.any`; E 66). The flags come back from the SME unit. Test once per several KB, or accumulate in z and test at the end. Predicate arithmetic alone is quick: `cntp` + `whilelo` chain = 6.
- Integer and fp `x` code keeps normal speed in streaming mode. `smstop` zeroes every v/z register: pass results through memory.
- **macOS enters a signal handler with streaming mode still on.** A fault inside a kernel made `snprintf` in the handler hit an illegal NEON instruction, then loop forever. Start such a handler with `smstop`.

| Streaming op | P latency / recip. throughput | Note |
|---|---|---|
| `add z`, `eor z`, `tbl z` | 3 / 1 | 64 B/cycle, the same as 4 NEON units |
| `fmla z`, `fadd z` | **8** / fmla **4** | 4 floats per cycle: NEON does 16. Do not port NEON fma loops to z registers |
| `fmopa za.s` | 4 on one tile / **1** rotating 4 tiles | 256 fma per cycle (E: 1 per 4 cycles, 64 fma) |
| `fmopa za.d`, `smopa za.s` (b to s), `bfmopa` | 1, 2, 2 | E: 4, 8, 8 |
| `fmla za.s[w,n,vgx4]`, multi x multi | 4 on one slice / 2 | 32 fma per cycle; by-element form 1 (64 fma) |
| `add`, `udot`, `fmla` (by one z) `za.s[w,n,vgx4]` | 4 on one slice / **1** | Rotate `n` over 4 or more slices: a sum into one slice runs at a quarter of the speed. `udot` multi x multi 2. vgx2 costs the same as vgx4 |
| `mova {z x4}, za.d[vgx4]` | 4 | E 3.6 |
| `zero {za}` | 4 | E 16 |
| `ld1b` x4 | about 1 at 256 B | from fresh lines; reloading one address is 4x slower |

When SME pays: matrix outer products from about 16x16, and scans or reductions over more than about 16 KB of input with no early exit. See `optimize.md`.

Break-even, bytes per cycle, one thread (`examples/sme-sum/race.sh` repeats the sum):

| n bytes | sum u8: SME | NEON `udot` | copy: SME | `memcpy` | fill: SME | `memset` |
|---|---|---|---|---|---|---|
| 1 K | 4.5 | 36 | 23 | 25 | 23 | 31 |
| 4 K | 16 | 40 | 64 | 26 | 64 | 26 |
| 16 K | 53 | 41 | 64 | 30 | 64 | 30 |
| 64 K | 129 | 40 | 64 | 31 | 64 | 32 |
| 1 M | **225** | 28 | 64 | 21 | 64 | 32 |

**An SME copy is fast only if this core does not read the result next.** The bytes land in L2, not L1. Copy, then read the copy with NEON: SME loses to `memcpy` at 4 K (0.41x), 16 K (0.51x) and 64 K (0.81x), wins at 96 K (1.7x) and 1 M (1.4x). The rule: SME loses while source and result together fit in L1D (128 KB). `add_arrays` (3 arrays) crosses at 147 KB in total. `mc race` adds this read by itself for SME code (`--use`). Use it for data that another core, the GPU or a later phase reads.

Counting bytes over a limit does not pay: it needs 2 vector ops per 64 bytes, and the unit does 1 per cycle. That is the 2 cycles NEON needs.
An operation on both clusters has two SME units. Accelerate does this for large `sgemm`; a single-threaded kernel reaches one.

## Measured only as a hint

- Two DRAM misses with up to 1400 `nop`s between them still overlapped. With `add`s between them the result was too noisy to give a window size. Window size: unknown.
- In a plain arm64 process `pacia`/`autia` ran at 10 per cycle: they act as no-ops there. Their cost in an arm64e process is unmeasured.
- `mov`-heavy swaps (`mov x3,x4; mov x4,x3`) ran at 0.9 per `mov`.
