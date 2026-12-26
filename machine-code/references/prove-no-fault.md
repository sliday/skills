# Can you prove that the next instruction cannot fail?

For one routine, yes. No tool does it for a whole AppKit program. Tried on 2026-12-24 and 26, on an Apple M4 Max with macOS 26.7.4.

An instruction can fail in four ways, and a different check answers each:

| It fails because | Check | Strength |
|---|---|---|
| the word is no instruction, or this CPU lacks it | `mc words`, `mc audit --baseline apple-m1` | complete for the words that are there |
| control runs into data, off the end, or to a stripped atom | `mc lint` (`falls-off`, `split-atom`) | follows the code; `br` to an unknown target is not followed |
| it touches memory it does not own | `mc race` (guard pages) | each case it ran |
| one of these on a path that no case enters | `mc race --mutate` (NOT RUN) | names the path; does not check it |
| the same, for **all** inputs | NoCompiler, below | a proof, under the contract that you write |

## NoCompiler

https://github.com/nocompiler-dev/NoCompiler (Apache-2.0; tried: 0.1.6, commit `011cfde`). A checker for AArch64 assembly with typed contracts in comments, and an export that Lean 4 checks. It is young: 225 stars, and it changes often.

**What it proves:** each load and store is in bounds, loops end, x19-x29, sp and d8-d15 come back. **What it does not prove:** that the result is right, that a byte counter does not overflow, that the caller keeps the contract. A routine that writes x18 passes too. So it stands beside `mc race`, it does not replace it. The machine model is tested against QEMU and LLVM, not proved.

Planted bugs in a byte counter: a read one byte past the end, a changed x19 and a loop that never ends were refused, with the line. A count that starts wrong passed.

**Contract and loop invariant**, in comments that start with `#:`:

```asm
#: fn count_byte [s, n, c]
#:   in     x0: int(s), x1: u64(n), x2: int(c)
#:   borrow s ↦ bytes[n] ro
#:   out    x0: int
#:   stack  0
	.text
	.globl count_byte
	.p2align 2
	.type count_byte,@function
count_byte:
    mov  x3, #0
    and  w2, w2, #0xff
    cbz  x1, .Ldone
.Lloop:
    #: inv [k] x0: int(s + n − k), x1: int(k), x3: int where 1 ≤ k ≤ n decreases k
    ldrb w4, [x0], #1
    cmp  w4, w2
    cinc x3, x3, eq
    subs x1, x1, #1
    b.ne .Lloop
.Ldone:
    mov  x0, x3
    ret
	.size count_byte, .-count_byte
```

**A proof is worth its contract.** The condition on the input is a `where` line before `out`; after `out`, `where` is a promise about the result. Tried on the routine above, with a planted read of `[x0, #4000]`:

| Condition | Verdict on the wild read |
|---|---|
| none | rejected |
| `where 1 ≤ n, n ≤ 0` (no input can meet it) | **accepted**, exit 0, with a warning `the precondition ... is unsatisfiable` |
| `where 5000 ≤ n` (too narrow) | **accepted**, no warning |

So, for each proof: stop at any `unsatisfiable` warning. Compare each `where` with what the callers really pass, and say it in the report. Plant one bug inside the contract and see it refused. A `where` that you added to get a green line is a change of the task, not a fix.

**Run it.** Clone and build in an empty folder of its own (Rust, 43 s):

```
nocompiler safe check --target aarch64 f.s                       # under 1 ms. Enough for daily work
clang --target=aarch64-unknown-elf -c f.s -o f.o                 # an LLVM clang, not Apple's
ld.lld --no-relax -e count_byte f.o -o f.elf
nocompiler safe prove --target aarch64 --lean-dir R/lean f.s --image f.elf --export-lean f.lean    # 1 to 4 s
```

The Lean step needs elan and Lean 4.35, 4.4 GB of disk, and one library build of 8 minutes and 5.2 GB of memory. By default it trusts Lean's compiler (`native_decide`); `--kernel-only` trusts the kernel alone and took 2 s on this routine.

**It reads ELF, not Mach-O, and a small language.** Keep a proof copy of the routine: `.L` names in place of `1:` and `1b`, macros written out, tables outside `.text`, `:lo12:` in place of `@PAGEOFF`. Then prove that the copy is the code you ship: assemble both and compare the words. Only relocated `adr`/`adrp` words may differ (1 of 66 in `countge`, 1 of 156 in `prefix`). It refuses `ld2`/`ld3`, `ld1 {v0.16b-v3.16b}` as a range, lane `st1`, `br`, `prfm`, `mrs`, atomics, AES and SME.

**Of three NEON kernels here:** `countge` passed with a contract that owns the whole last page (its tail reads past `n` on purpose), `prefix` passed as it is, `lineclear` needed two added bounds checks, because its store offset comes from the data.

**When it pays:** a leaf that reads input from strangers (parser, decoder, codec) and has a masked tail or an offset that comes from data. Skip it for AppKit code and for a routine that still changes daily.

## Other sources

Read about, not run here:

- s2n-bignum (AWS): hand-written arm64 and x86-64 big-number code, proved correct in HOL Light. The best source of idioms with proof, for constant-time integer code.
- LNSym: a symbolic simulator for arm64 in Lean 4, for proofs about results.
- Islaris: proofs over the official Arm model in Coq, system registers included. A research tool.
- "From System F to Typed Assembly Language" (Morrisett and others): the idea that contracts on labels come from. `// lint: takes`, `returns` and `clobbers` are the small everyday form of it.
- https://github.com/stephanj/proof-driven-development: an experiment in Java, Lean and OpenJML that plants one defect at a time and records which check sees it, then attacks the specification itself. `mc race --mutate`, the yardstick note and the contract table above are our own versions of those ideas. Its licence (MITNC-1.1) is not open source: do not copy from it.
