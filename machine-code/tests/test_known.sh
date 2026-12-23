#!/bin/sh
# The ruler itself: mc race against kernels whose cost is known. A number outside the limits means the tool is wrong, not the kernel.
[ "$(uname -sm)" = "Darwin arm64" ] || { echo "SKIP needs cycle counters on an Apple chip"; exit 0; }
cd "$(dirname "$0")" || exit 1
t=$(mktemp -d) || exit 1
python3 - "$t" ../scripts/mc <<'P'
import json, re, subprocess, sys
T, mc = sys.argv[1] + "/", sys.argv[2]
bad = 0

def kernel(n, body, c):
    open(T + n + ".s", "w").write(".text\n.globl _f\n.p2align 7\n_f:\n%s    ret\n" % body)
    open(T + n + ".c", "w").write("#include <stdint.h>\n#include <stddef.h>\n" + c)

def race(n, sig, *o):
    r = subprocess.run([mc, "race", "--asm", T + n + ".s", "--ref", T + n + ".c", "--sym", "f", "--sig", sig, "--json", *o], capture_output=True, text=True)
    return json.loads(r.stdout)["steps" if "--steps" in o else "timing"]

def check(what, v, lo, hi):
    global bad
    ok = lo <= v <= hi
    bad += not ok
    print("%s %s: %.1f, known %.0f to %.0f" % ("PASS" if ok else "FAIL", what, v, lo, hi))

kernel("chain", "    eor x0, x0, #1\n" * 200, "uint64_t f(uint64_t x) { return x; }\n")
kernel("mul", "    mul x0, x0, x1\n" * 100, "uint64_t f(uint64_t x, uint64_t y) { for (int i = 0; i < 100; i++) x *= y; return x; }\n")
size = "uint64_t f(const uint8_t *s, size_t n) { return n; }\n"
kernel("branch", "    tbz x1, #0, 1f\n    nop\n1:  mov x0, x1\n", size)
kernel("flat", "    nop\n    nop\n    mov x0, x1\n", size)
lat = float(re.search(r"latency\s+([\d.]+)", subprocess.run([mc, "insn", "mul x0, x0, x1"], capture_output=True, text=True).stdout)[1])

h = race("chain", "u64 (u64 x)", "--serial")[0]["impl"]["hand"]
check("--serial, 200 chained eor, cycles", h["min"], 200, 225)
check("--serial, 200 chained eor, instructions", h["instructions"], 201, 230)
# the fastest sample too: a broken chain (the load address predictor did that once) shows only there
check("--serial, 100 chained mul, cycles", race("mul", "u64 (u64 x, u64 y)", "--serial")[0]["impl"]["hand"]["min"], 100 * lat, 100 * lat + 30)
check("back to back, 200 chained eor, cycles", race("chain", "u64 (u64 x)")[0]["impl"]["hand"]["min"], 50, 200)
sig = "u64 (in u8 s[n], size n)"
b, f = (race(k, sig, "--n", "2", "--dist", "0-63:1") for k in ("branch", "flat"))
mix = lambda r: next(x for x in r if x.get("mix"))["impl"]["hand"]["median"]
check("size mix, a branch on a random bit, half a miss", mix(b) - mix(f), 5, 12)
check("size mix, no branch", mix(f), 2, 6)
# 8 loads in a chain, 8 lines in no regular order: an evicted line costs a trip to L2, a line the walk left alive does not
order = [0, 5, 2, 7, 1, 6, 3, 4, 0]
hop = dict(zip(order, order[1:]))
kernel("chase", "    adr x9, 9f\n" + "    ldr x10, [x9]\n    add x9, x9, x10\n" * 8 + "    lsr x10, x10, #63\n    and x10, x10, x9, lsr #63\n    add x0, x1, x10\n    ret\n.p2align 7\n9:\n"
       + "".join("    .quad %d\n    .space 1144\n" % (1152 * (hop[i] - i)) for i in range(8)), size)
c = {k: next(x for x in race(k, sig, "--n", "2", "--cold") if x["n"] == 2) for k in ("chase", "flat")}
over = lambda r: r["cold"]["hand"] - r["impl"]["hand"]["median"]
check("--cold, 8 chained lines, cycles over an empty call", over(c["chase"]) - over(c["flat"]), 110, 300)
# --steps must name the one size where this kernel gets 100 eor longer
kernel("step", "    cmp x1, #40\n    b.lo 2f\n" + "    eor x1, x1, #1\n" * 100 + "2:  mov x0, x1\n", size)
s = race("step", sig, "--steps")
print("%s --steps finds one step, 39 to 40: %s" % (("FAIL", "PASS")[[(x["from"], x["to"]) for x in s] == [(39, 40)]], [(x["from"], x["to"]) for x in s]))
bad += [(x["from"], x["to"]) for x in s] != [(39, 40)]
# --use with --serial: the next call waits for the array, so 100 mul + store + read show in full
kernel("out", "    mul x1, x1, x2\n" * 100 + "    str x1, [x0]\n", "void f(uint64_t *d, uint64_t x, uint64_t y) { for (int i = 0; i < 100; i++) x *= y; *d = x; }\n")
o = "void (out u64 d[1], u64 x, u64 y)"
check("--serial --use, 100 chained mul and a store, cycles", race("out", o, "--serial", "--use")[0]["impl"]["hand"]["min"], 100 * lat + 4, 100 * lat + 40)
check("--use alone, the same calls overlap", race("out", o, "--use")[0]["impl"]["hand"]["min"], 100, 100 * lat - 50)
print("test_known: %d wrong" % bad)
sys.exit(bad > 0)
P
