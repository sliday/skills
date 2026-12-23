# One kernel, from half the speed of clang to 15x

`countge`: count the bytes of `s[0..n)` that are >= k. Source: `examples/countge/`. M4 Max, macOS 26.6.2, clang 21 `-O3 -mcpu=native`, cycles, machine under load, December 2026. Repeat with `examples/countge/race.sh --n 1,15,64,1024,65536`.

| Step | Change | n=15 | n=64 | n=1024 | n=65536 | vs clang at 64 KB |
|---|---|---|---|---|---|---|
| clang | 68-instruction loop: widens each byte to 64 bits | 11 | 37 | 517 | 32,787 | 1x |
| 0 | the obvious scalar loop by hand | 21 | 71 | 1,072 | 65,804 | 0.50x |
| 1 | 16 lanes: `cmhs`, `ushr #7`, `uaddlv`, `fmov`, `add` | 20 | 7.1 | 71 | 4,555 | 7.1x |
| 2 | 64 bytes, count in byte lanes, flush every 255 blocks | 20 | 6.1 | 34 | 2,107 | 15.5x |
| 3 | tail: one masked load, no byte loop | 5.0 | 6.4 | 35 | 2,108 | 15.5x |
| 4 | one 64-byte masked load for all tails | 5.6 | 6.0 | 34 | 2,096 | 15.6x |

What each step teaches:

0. **Writing assembly is not a speedup.** Hand scalar lost 2x to the compiler. If the plan is "the same loop, in asm", stop.
1. **Ask for the one instruction.** "Is it >= k" is `cmhs`, 16 answers at a time. `mc rival` shows why clang is slow: it keeps a 64-bit counter per byte because the C says `uint64_t r`. You know that a byte can count to 255.
2. **Move work out of the loop.** The horizontal add and the trip to x registers cost more than the compare. A mask is -1, so `sub` counts; reduce once per 255 blocks, the most a byte holds.
3. **The tail is the common case.** Most strings are short. Load 16 bytes, mask the lanes past the end. The load may cross the end but not the page: near a page end load backward from the last byte instead.

4. **Race a mix of sizes.** Step 3 looked done: each fixed size cost 5 to 8 cycles. With `--dist 0-63:1` (a new random size per call) it cost 37, because the 16-byte loop and the size tests missed. Step 4 always does the work of 64 bytes and has no branch on the size: 0.6 cycles more at a fixed 15, 6.5 for the mix, 5.7x faster where real callers are.
5. **Does the caller wait for the answer?** Race also with `--serial`. A branch-free result arrives only when the whole chain is done; a predicted branch hands back `n` at once. For a search that almost never hits (`examples/json-escape/`), one test eval measured 38 cycles per dependent call branch-free against 6 to 11 with one "any hit?" branch. Branch on what is predictable (a hit is rare), never on the size.
6. **Is the call rare?** `mc race --cold` times one call after 1 MB of other code and data (`--cold 16384`: out of L2 too). The same kernel at n=15: 4.8x over clang warm, a tie cold (65 to 80 cycles against 69 to 86). At n=63 it wins cold too (63 to 81 against 120 to 142). Most of the cold price is the call itself: a 4-instruction function costs about 50 cycles there against 3 warm, and about 600 out of L2. A 64-byte constant table adds 0 to 5 cycles, 900 bytes more of straight code about 1 on top of its warm time, jumps over 3 far lines about 4 on top. So building the constants with `movi` in place of the table won nothing (tried, dropped). For a rare call the branch misses and the call decide, so do not tune the loop.

When to stop: the loop has 8 SIMD instructions per 64 bytes and the chip runs 4 per cycle (`mc insn "cmhs v0.16b, v1.16b, v2.16b"`: 0.25 cycles each). Floor = 2 cycles x 1024 blocks = 2,048. Measured 2,108, 3% above. No instruction order can win more. Only fewer instructions per byte could.

Two faults found on the way: step 0 first used `hi` for `>=`; the race printed the case `150 220 55` with k = 55 and the `mc step` line that replays it. Step 3 first compared with `#0x3ff0`, which no `cmp` can encode: `mc imm` says when a constant needs a register.
