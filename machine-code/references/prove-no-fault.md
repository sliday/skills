# Can you prove that the next instruction cannot fail?

For one routine, yes. No tool does it for a whole AppKit program. Tried from 2026-12-24 to 27, on an Apple M4 Max with macOS 26.7.4.

An instruction can fail in four ways, and a different check answers each:

| It fails because | Check | Strength |
|---|---|---|
| the word is no instruction, or this CPU lacks it | `mc words`, `mc audit --baseline apple-m1` | complete for the words that are there |
| control runs into data, off the end, or to a stripped atom | `mc lint` (`falls-off`, `split-atom`) | follows the code; `br` to an unknown target is not followed |
| it touches memory it does not own | `mc race` (guard pages) | each case it ran |
| one of these on a path that no case enters | `mc race --mutate` (NOT RUN) | names the path; does not check it |
| the same, for **all** inputs | NoCompiler, below | a proof, under the contract that you write |

A fifth question, "is the **result** right for all inputs", has its own tool: zerolang, further below.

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

## zerolang: is the result right, for all inputs?

https://github.com/vercel-labs/zerolang (Apache-2.0; tried: 0.18.2, 2026-12-26). `zero prove` turns the words and a specification of the result into formulas, and z3 looks for an input that breaks them. It is marked experimental. It needs `brew install z3` and the release binary for this Mac (25 MB; compare its SHA-256 with `CHECKSUMS.txt`). It ran here without network.

It reads hex words, so the exact words you ship are what it proves, on a Mac too. The target name stays `linux-aarch64`. It models `w` and `x` registers, flags, memory and integer NEON. An instruction that it does not model is an error, never a pass.

Tried on 17 routines of `references/idioms.md`, and on a copy of 15 of them with one wrong word:

| Case | Verdict |
|---|---|
| `clamp` `subsat` `addsat` `both` `inrange` `poplow` `ispow2` `roundup` `field` `popcnt` `haszero` `bitflip8` `find16` `count16` `diff16` | PROVED, 1 to 15 s each on a busy Mac |
| the 15 wrong copies | REFUTED, each with an input that shows it |
| `inrange` without its condition "lo + len must not wrap" | REFUTED: it found the limit by itself |
| `find16` on 15 bytes | REFUTED: the load reads one byte too many |
| `div10`, `mod12` (divide by multiply) | UNKNOWN after 40 s. No proof. For 32-bit inputs run all 2^32 in C: `mod12` took 6 s of CPU, 0 wrong |
| a condition that no input meets | VACUOUS, not a pass. NoCompiler accepts this with a warning |
| a condition that is too narrow | PROVED. You must read the condition |
| **x19 or v8 destroyed, with `--smt-only`** | **PROVED.** It does not check saved registers in this mode: `mc race` does |

So use it beside `mc race`, for a short piece without a loop where a wrong answer hides in rare inputs: a mask, a lane map, a tail, a carry. Tables: put them in registers first. A loop needs an invariant in the hints file: 120 lines of JSON for the 13 instructions of their own `memchr`, which then proved in 2 s.

**Run it.** This writes the three files for `inrange`; change the words, the parameters and `ensures`:

```python
import json
words = "cb010008 eb02011f 1a9f27e0 d65f03c0".split()       # sub x8,x0,x1; cmp x8,x2; cset w0,lo; ret
P = lambda n: {"op": "param", "name": n}
L = lambda v: {"op": "lit", "sort": "u64", "v": v if v < 2**53 else str(v)}
op = lambda o, a, b: {"op": o, "a": a, "b": b}
end = op("add", P("lo"), P("len"))
want = {"op": "ite", "cond": {"op": "and", "args": [op("ule", P("lo"), P("x")), op("ult", P("x"), end)]}, "then": L(1), "else": L(0)}
names = ["x", "lo", "len"]                                  # in x0, x1, x2
spec = {"schema": "zerolang-spec-v1", "params": [{"name": n, "kind": "int", "sort": "u64"} for n in names],
        "returns": [{"name": "r", "sort": "u64"}], "requires": [op("ule", P("lo"), end)],
        "ensures": [{"op": "mem_unchanged_all"}, op("eq", {"op": "result", "name": "r"}, want)]}
hints = {"schema": "zerolang-proof-hints-v1", "target": "linux-aarch64", "reg_bindings": {n: "x%d" % i for i, n in enumerate(names)},
         "ret_bindings": {"r": "x0"}, "invariants": []}
open("f.hex", "w").write("".join("%04x: %s\n" % (4 * i, bytes.fromhex(w)[::-1].hex(" ")) for i, w in enumerate(words)))
json.dump(spec, open("spec.json", "w"))
json.dump(hints, open("hints.json", "w"))
```

```
zero --experimental=prove prove --target linux-aarch64 --hex f.hex --spec spec.json --hints hints.json --smt-only --solver z3 --timeout-ms 40000
```

Read `verdict`: only `PROVED` counts. `REFUTED` gives the registers that break it under `counterexample` (`s0_x0` is x0 at the start): feed them to `mc step`. A pointer to n bytes is `{"name": "p", "kind": "ptr", "access": "read", "span_param": "n"}` with `n` as one more parameter, and its bytes are `{"op": "load_u8", "mem": "pre", "ptr": "p", "off": L(i)}`. Other operators: `bitand bitor bitxor shl lshr sub mul ne uge ugt or zext`. There is no signed compare: flip bit 63 of both sides (`clamp` was proved so). Write a sum of many terms as a balanced tree, a long chain is refused.

Write `ensures` from the task, not from the code: a specification copied from the instructions proves nothing. Then break one word and see REFUTED before you believe PROVED.

## Other sources

Read about, not run here:

- s2n-bignum (AWS): hand-written arm64 and x86-64 big-number code, proved correct in HOL Light. The best source of idioms with proof, for constant-time integer code.
- LNSym: a symbolic simulator for arm64 in Lean 4, for proofs about results.
- Islaris: proofs over the official Arm model in Coq, system registers included. A research tool.
- "From System F to Typed Assembly Language" (Morrisett and others): the idea that contracts on labels come from. `// lint: takes`, `returns` and `clobbers` are the small everyday form of it.
- https://github.com/stephanj/proof-driven-development: an experiment in Java, Lean and OpenJML that plants one defect at a time and records which check sees it, then attacks the specification itself. `mc race --mutate`, the yardstick note and the contract table above are our own versions of those ideas. Its licence (MITNC-1.1) is not open source: do not copy from it.
