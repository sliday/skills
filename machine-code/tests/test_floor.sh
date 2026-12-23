#!/bin/sh
# mc floor: decoding and verdicts (any host with clang), then prediction against measurement (Apple M4 only).
# Real loops with their back edge run through `mc insn --raw`; a case passes within 15%.
# KNOWN cases miss for a stated reason: they print the gap and only fail if they beat the floor by more than 5%.
here=$(cd "$(dirname "$0")/.." && pwd)
exec python3 -B - "$here" <<'PY'
import atexit, json, re, shutil, struct, subprocess, sys, tempfile
root = sys.argv[1]
MC = [sys.executable, "-B", root + "/scripts/mc"]
tmp = tempfile.mkdtemp(prefix="mc-floor-")
atexit.register(shutil.rmtree, tmp, True)
bad = 0

def mc(*a):
    r = subprocess.run(MC + list(a), capture_output=True, text=True, timeout=300)
    return r.returncode, r.stdout, r.stderr

def ok(name, cond, why=""):
    global bad
    bad += not cond
    print("%s %s%s" % ("PASS" if cond else "FAIL", name, "" if cond else ": " + str(why)[:300]))

def put(name, data):
    p = tmp + "/" + name
    with open(p, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode())
    return p

def floor(body, *opt, back="subs x25, x25, #1\nb.ne Ltop"):
    """body: instruction lines of one loop without counter; a counted back edge is added"""
    p = put("t.s", ".text\n.globl _f\n_f:\nLtop:\n" + body.replace(";", "\n") + "\n" + back + "\nret\n")
    rc, out, err = mc("floor", p, "--chip", "m4", "--json", *opt)
    if rc:
        raise SystemExit("FAIL floor does not run: " + err)
    return json.loads(out)["loops"][0]

# ------------------------------------------------------------ static
K = root + "/assets/kernels/"
l = floor("ldr q0, [x1], #16\nfadd v1.4s, v1.4s, v0.4s")
ok("verdict names chain, register, lever", l["bottleneck"] == "chain" and "fadd v1 -> v1, 2 cycles; use more accumulators" in l["verdict"], l["verdict"])
ok("cycles per byte", l["cycles_per_byte"] == 0.125 and l["advance"] == {"x1": 16}, l)
l = floor("fadd v1.4s, v2.4s, v0.4s; fadd v2.4s, v1.4s, v0.4s")
ok("chain through two registers", l["chain"]["cycles"] == 4 and len(l["chain"]["steps"]) == 2, l["chain"])
l = floor("fmla v2.4s, v0.4s, v5.4s; mov v0.16b, v1.16b; mov v1.16b, v2.16b; movi v2.2d, #0")
ok("chain that spans 2 iterations, free vector moves", l["chain"]["cycles"] == 1.5 and l["chain"]["iterations"] == 2, l["chain"])
l = floor("movi v0.2d, #0; fadd v0.4s, v0.4s, v1.4s; mov x3, #0; add x3, x3, x4")
ok("movi and mov #0 cut the chain", l["chain"]["cycles"] == 1 and l["chain"]["steps"][0]["reg"] == "x25", l["chain"])
l = floor("eor v0.16b, v0.16b, v0.16b; fadd v0.4s, v0.4s, v1.4s")
ok("eor v,v,v is not a zero idiom on M4", l["chain"]["cycles"] == 5, l["chain"])
l = floor("adc x3, x3, x4; cmp x3, x6", back="cbnz x3, Ltop")
ok("chain through flags", l["chain"]["cycles"] == 2 and "nzcv" in [s["reg"] for s in l["chain"]["steps"]], l["chain"])
l = floor("ldr x0, [x0]")
ok("pointer chase: 3", l["floor"] == 3 and "load address" in l["verdict"], l)
l = floor("add x3, x3, x4, lsl #3; eor x3, x5, x3, lsr #7")
ok("shifted operand: 1 + 2", l["chain"]["cycles"] == 3, l["chain"])
l = floor("ldr x3, [x21, #8]; add x3, x3, #1; str x3, [x21, #8]")
ok("chain through memory", "goes through memory" in l["verdict"] or any(s["reg"] == "[x21, #8]" for s in l["chain"]["steps"]), l)
l = floor("ldr q0, [x1]; ldr q1, [x1, #16]; ldr q2, [x1, #32]; ldr q3, [x1, #48]", "--width", "load=2")
ok("--width override", l["resources"]["load"]["cycles"] == 2 and l["bottleneck"] == "load", l)
ok("--lat override", floor("fadd v0.4s, v0.4s, v1.4s", "--lat", "fadd=4")["floor"] == 4)

rc, out, _ = mc("floor", K + "dotf32.s", "--sym", "dot_f32", "--json")
d = json.loads(out)
ok("--sym limits to one function, labels kept", rc == 0 and len(d["loops"]) == 3 and d["loops"][0]["label"] == "Lloop", out)
src = "_f:\nadd x1, x1, #4\nldr w2, [x1]\nadd w0, w0, w2\nsubs x3, x3, #1\nb.ne _f\nret\n"
words = [0x91001021, 0xB9400022, 0x0B020000, 0xF1000463, 0x54FFFF81, 0xD65F03C0]
raw = put("t.bin", struct.pack("<6I", *words))
lst = put("t.words", "top:\n91001021 ; add x1, x1, #4\nb9400022 ; ldr w2, [x1]\n0b020000 ; add w0, w0, w2\nf1000463 ; subs x3, x3, #1\n54ffff81 ; b.ne top\nd65f03c0 ; ret\n")
s = put("u.s", src)
subprocess.run(["clang", "-target", "arm64-linux-gnu" if sys.platform != "darwin" else "arm64-apple-macos13", "-c", s, "-o", tmp + "/u.o"])
got = []
for p in (raw, lst, s, tmp + "/u.o"):
    rc, out, err = mc("floor", p, "--chip", "m4", "--json")
    got.append((rc, [(x["floor"], x["instructions"], x["advance"]) for x in json.loads(out)["loops"]] if out else err))
ok(".bin .words .s .o agree", all(g == got[0] for g in got) and got[0][0] == 0 and got[0][1][0][1] == 5, got)
for name, args, want, text in (
        ("x86-64 refused", [put("x.s", ".intel_syntax noprefix\nf: dec rax\njnz f\n")], 2, "not supported"),
        ("--arch x86_64 refused", [raw, "--arch", "x86_64"], 2, "not supported"),
        ("no loop exits 1", [K + "lineclear.s"], 1, ""),
        ("unknown symbol exits 2", [K + "dotf32.s", "--sym", "nope"], 2, "no symbol"),
        ("bad --width exits 2", [raw, "--width", "ports=3"], 2, "bad --width"),
        ("zero --width exits 2", [raw, "--width", "load=0"], 2, "bad --width"),
        ("missing file exits 2", [tmp + "/none.s"], 2, "cannot read"),
        ("wrong word refused", [put("w.words", "91001021 ; add x1, x1, #8\n")], 1, "wrong words")):
    rc, out, err = mc("floor", *args)
    ok(name, rc == want and text in err, (rc, err))
rc, out, _ = mc("floor", raw, "--chip", "m1")
ok("other chips are marked assumed", "ASSUMED" in out, out)

# ------------------------------------------------------------ against the machine
brand = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout if sys.platform == "darwin" else ""
if "Apple M4" not in brand:
    print("SKIP prediction against measurement: needs an Apple M4")
    sys.exit(bad > 0)

def cut(path, first, last):
    """loop text between label `first` and the branch `last`"""
    t = re.sub(r"//.*", "", open(path).read())
    body = re.search(r"(?ms)^%s:(.*?)^\s*%s\s+%s\s*$" % (first, last[0], last[1]), t).group(1)
    return [x.strip() for x in body.splitlines() if x.strip() and not x.strip().endswith(":")]

N = 500
def measure(body, pre, post):
    """cycles per iteration of the real loop; 118 nops keep the harness from unrolling it 60 times"""
    asm = ";".join(pre + ["7:"] + body + post + ["nop"] * 118)
    best = None
    for _ in range(3):
        rc, out, err = mc("insn", "--raw", asm, "--rounds", "40", "--json")
        if rc == 0:
            v = json.loads(out)["cycles_per_block"] / N
            best = v if best is None else min(best, v)
    return best

def simple(t, reset=()):
    b = [x.strip() for x in t.split(";")]
    return b, ["mov x25, #%d" % N], ["subs x25, x25, #1", "b.ne 7b"] + list(reset), None

def rewind(**k):
    out = []
    for r, n in k.items():
        out += ["mov x24, #%d" % (N * n), "sub %s, %s, x24" % (r, r)]
    return out

rep = lambda n, t, a=0: "; ".join(t.replace("%", str(a + i)) for i in range(n))
def kernel(f, label, br, cnt, step, pre, reset):
    b = cut(f, label[0], br)
    return b, ["mov %s, #%d" % (cnt, step)] + pre, ["%s 7b" % br[0]] + reset, (f, label[1])

CASES = [
    ("int chain add/eor (latency)", simple("add x0, x0, x1; eor x0, x0, x2; add x0, x0, x3; eor x0, x0, x4"), 0),
    ("shifted operand chain (latency)", simple("add x0, x0, x1, lsl #3; eor x0, x2, x0, lsr #7"), 0),
    ("mul chain (latency)", simple("mul x0, x0, x1"), 0),
    ("fmla chain (latency)", simple("fmla v0.4s, v1.4s, v2.4s"), 0),
    ("fcmp + fcsel (flags)", simple("fcmp d0, d1; fcsel d0, d2, d3, gt"), 0),
    ("fmov x,d + fmov d,x (crossing)", simple("fmov x0, d0; add x0, x0, #1; fmov d0, x0"), 0),
    ("12 loads (load bound)", simple(rep(12, "ldr x%, [x21]")), 0),
    ("4 stores (store bound)", simple("str q0, [x21]; str q0, [x21, #16]; str q0, [x21, #32]; str q0, [x21, #48]"), 0),
    ("16 NEON adds (NEON bound)", simple(rep(16, "add v%.4s, v20.4s, v21.4s")), 0),
    ("4 shifted + 12 plain adds (int bound)", simple(rep(4, "add x%, x20, x21, lsl #3") + "; " + rep(12, "eor x%, x22, x23", 4)), 0),
    ("27 nops (issue bound)", simple(rep(27, "nop")), 0),
    ("dotf32 Lloop", kernel(K + "dotf32.s", ("Lloop", "Lloop"), ("b.hs", "Lloop"), "x2", 32 * (N - 1), [], rewind(x0=128, x1=128)), 0),
    ("b64enc Lloop", kernel(K + "b64enc.s", ("Lloop", "Lloop"), ("b.hs", "Lloop"), "x2", 48 * (N - 1),
                            ["add x0, x0, #128, lsl #12"], rewind(x1=48, x0=64) + ["sub x0, x0, #128, lsl #12"]), 0),
    ("jsonscan Lloop", kernel(K + "jsonscan.s", ("Lloop", "Lloop"), ("b.hs", "Lloop"), "x4", 64 * (N - 1),
                              ["movi v29.16b, #0", "movi v30.16b, #0x5c"], rewind(x0=64)), 0),
    ("sgemm Lk (SME)", kernel(K + "sgemm.s", ("Lk", "Lk"), ("b.ne", "Lk"), "x10", N, ["mov x20, #64", "mov x5, #64"], rewind(x15=64, x11=64)), 0),
    ("fadd chain (latency)", simple("ldr q2, [x21]; fadd v0.4s, v0.4s, v2.4s"), "2-cycle bypass not hit every time"),
    ("int chain through memory", simple("ldr x0, [x21]; mul x0, x0, x1; str x0, [x21]"), "forwarding modelled as free"),
]
print("%-40s %9s %9s %7s" % ("loop", "floor", "measured", "gap"))
hits = 0
for name, (body, pre, post, src), known in CASES:
    if src:
        rc, out, _ = mc("floor", src[0], "--chip", "m4", "--json")
        l = next(x for x in json.loads(out)["loops"] if x["label"] == src[1])
    else:
        l = floor("\n".join(body))
    body = [re.sub(r"\bLhit\b", "9f", b) for b in body]
    if any(" 9f" in b for b in body):
        post = post + ["9:"]
    m = measure(body, pre, post)
    if m is None:
        ok(name, False, "mc insn gave no valid number")
        continue
    gap = m / l["floor"] - 1
    print("%-40s %9.2f %9.2f %+6.0f%%" % (name, l["floor"], m, 100 * gap))
    if known:
        ok("known miss: %s (%s)" % (name, known), gap > -0.05, "ran below the floor")
    else:
        hits += abs(gap) <= 0.15
        ok(name, abs(gap) <= 0.15, "outside 15%")
    if name.startswith("12 loads"):
        wrong = floor("\n".join(body), "--width", "load=6")["floor"]
        ok("must fail: a wrong load width is caught", abs(m / wrong - 1) > 0.15, (m, wrong))
print("%d loops within 15%%" % hits)
sys.exit(bad > 0)
PY
