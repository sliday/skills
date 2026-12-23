# Data layouts, and where the compiler is weak

Read this at step 2 (shape the data). The factors are from our own races on one M4 Max (clang 21 `-O3 -mcpu=native`, December 2026); a factor includes layout plus hand code.

| The problem asks | Lay the data out as | The loop becomes | Seen |
|---|---|---|---|
| does this shape hit that grid? | one bit per cell, wall bits always set | `lsl`, `ldr`, `tst` | 15x from the layout alone (`examples/bitboard`) |
| is this sequence legal? | three nibble tables whose `and` names the error | 3 x `tbl`, no branch per byte | 7x to 16x on text, 39x on ASCII (`examples/utf8`) |
| which class is this byte? | range tricks, or a 16-entry nibble table | `cmhi` or 2 x `tbl` + `and` | 17x to 24x (`jsonscan`, n >= 1024) |
| how many match? | byte counters in vector lanes, reduce each 255 rounds | `cmhs`, `sub` | 15.5x (`countge`) |
| keep some rows, drop others | a bit mask that indexes a shuffle table | `addv`, `tbl`, a store that always writes all lanes, then the pointer moves by the count | 1.3x to 6.8x (`examples/filter`), `lineclear` |
| how often does each value occur? | 8 counter tables, one per byte of the round, each 24 bytes longer than 1024; sum them at the end | `ldr`, `add`, `str` with no chain between neighbours | 1.25x on random bytes, 8x on runs (`examples/histogram`) |
| sum of products | structure of arrays, one stream per field | `fmla` in latency x width accumulators, or SME tiles | see `dotf32`, `sgemm` |
| does the loop end here? | a sentinel after the data | no bounds check at all | |
| a piece of state, read together | one block, hot fields within 252 bytes of the base | one `ldp` for two fields | |
| a set of up to 64 things | one x register | `bic`, `orr`, `cnt`, `rbit` + `clz` | |
| which things hang together? (up to 64) | one x register of neighbours per thing | a flood fill whose queue is a register: `reach` in `idioms.md` | |
| a picture of many soft blobs | a field of floats per pixel block; each blob adds to it, then one pass lights it; keep the rows that changed | `fmla` over rows, no test per blob and pixel | 1280x1716 in 0.43 ms |
| slow and fast effects in one simulation | each effect in the loop of its own speed: contacts 960 per second, slow flow 240 | fewer instructions, same motion | |

Pick the layout for the question asked most often, and convert at the border. A conversion that runs once per frame is free next to a loop that runs a million times.

## Where clang -O3 leaves room

- **Early exit on data**: the loop stays scalar.
- **Counters wider than the data**: a `uint64_t` count of bytes is widened to 64 bits per lane. You know it fits a byte for 255 rounds.
- **Lookup tables**: a byte table stays a load per byte, never `tbl`.
- **Float sums**: serial by the rules of C, so latency bound.
- **Where is the smallest?** An index that moves with a minimum stays scalar, 2 cycles per float. Keep the minimum per 1 KB block and look the index up once, in the winning block: 8x at 256 floats, 18x at 4096, and 0.8x at 1 and 2 floats, about one cycle behind clang's plain loop. Below 65 floats, straight classes of overlapping halves instead of loops took random sizes 0 to 63 from 43 to 28 cycles (`examples/argmin/`).
- **Running sums**: one `add` per value in a chain. Sum inside 4 vectors first, carry once per 16 values: 2.4x at 1.01 times the floor (`examples/prefix/`). The same shape fits delta decoding and byte offsets from lengths.
- **Value and check from one table.** A decoder needs the value of a byte and if the byte is legal. Let the table hold both: index `c & 31`, low nibble = value, high nibble chosen so that `uhsub(c, t)` is at or above one bound only for legal bytes. 3 vector ops for 16 hex digits, 19x over clang (`examples/hexdec/`).
- **A tail for running sums.** Overlap works here too. Load the last 16 values before the loop, sum them on their own, and the result is wrong by one constant: carry minus the own sum at the place where the loop stopped. One `tbl` with an index from a table reads that sum. No branch on the tail length: random sizes 0 to 63 went from 47.5 to 31.3 cycles, 1.08x to 1.64x over clang.
- **Tails**: a scalar loop. One masked load replaces it.
- **Rounding you can prove.** `/ 255` in floats keeps clang at `fdiv` or a slow exact path. A multiply is enough if it gives the same float for each possible input. Race draws samples: `v + v/255` passed 200,000 random cases and is wrong for 251 of the 65,026 products of two bytes. When a step has few inputs, loop over all of them in C (`examples/premul/prove.c`), and race the whole kernel after that.
- **Runs of one value.** `ror x, v, #8` then `cmp x, v`: equal means 8 equal bytes. One branch per 8 bytes took counting a run from 1.13x slower than clang to 19x faster, and random bytes lost nothing (`examples/histogram/`).
- **Anything you know and C cannot say**: ranges, alignment, sorted input, "this is rare".

- **Byte sums**: `uint64_t t += p[i]` widens each byte four times, 5.3 bytes per cycle. `udot` against a vector of ones does 41 in NEON, 225 in SME from 1 MB (`examples/sme-sum/`).

## Where it does not

Straight integer code, one multiply-add chain, plain copies from 256 bytes to 4 KB (call `memcpy`; SME wins only past L1D, or when this core does not read the copy: `apple-silicon-tuning.md`), simple sums over i32 arrays: expect a tie. Say so, and spend the time on the layout.

Small copies are the exception. Inline code against `memcpy`, random offsets, M4 Max, cycles per call (`examples/copy/race.sh`):

| bytes | 3 | 8 | 16 | 32 | 64 | 128 | 256 | 1024 | 4096 | 65536 |
|---|---|---|---|---|---|---|---|---|---|---|
| inline | 5.0 | 4.0 | 3.1 | 3.1 | 4.0 | 6.0 | 9.7 | 37 | 172 | 2110 |
| `memcpy` | 8.0 | 8.0 | 9.0 | 11.0 | 7.0 | 7.0 | 11.1 | 39 | 164 | 2112 |

If you know the size range, paste only the arm for it: for 16 to 32 bytes that is two loads and two stores.

### Size ladder

Short calls are most calls. Give each size class straight code, with loads that overlap instead of a tail loop:

| n | loads, from the start `p` and the end `e = p + n` |
|---|---|
| 1 to 15 | one 16-byte load if it stays in the page (`idioms.md`, page-safe tail), else the 16 bytes that end at `e` |
| 16 to 32 | `[p]`, `[e-16]` |
| 33 to 64 | `[p]`, `[p+16]`, `[e-32]`, `[e-16]` |
| 65 to 128 | the first 64 and the last 64, all 8 loads, one test at the end |
| more | 64-byte loop, then the last 64 bytes again |

An image is the ladder per row: pick the class once from the width, then run rows. Rows without padding are one long row. `examples/premul/` does this, and its `race.sh` shows a signature with strides, the last row without padding, and `--alias dst=src` for in-place calls.

The class borders are where speed is lost. `mc race --steps` times each size next to a power of 2 and next to each constant in your compares. A byte scanner that went to its loop at 65 took 6.0 cycles for 64 bytes and 10.1 for 65; the rival with one more straight class took 9.2 and 8.6 (M4 Max). Then give your real sizes with `mc race --dist 0-63:90,4096:10`: random order makes the ladder mispredict as in real use. `countge` takes 6 to 8 cycles at each fixed size up to 64, and 37 in that mix.
