"""mc super: search all short A64 integer sequences for one that equals a C expression on your inputs."""
import argparse
import collections
import json
import os
import re
import sys
import tempfile

from . import crt
from .cmd_imm import logical
from .common import assemble, assemble_object, die, disassemble, host, read_object, sh

HELP = "search every short instruction sequence that equals a C expression, on the input range only you know"
DOC = r'''examples:
  mc super "x & -x"                                        x is u64 if you do not say more
  mc super "c<='9' ? c-'0' : (c|32)-'a'+10" --args "u8 c" --pre "isxdigit(c)"
  mc super "n ? 64-__builtin_clzll(n) : 0" --args "u64 n"
  mc super "x / 10" --args "u32 x=0..9999"                a range is knowledge clang does not have

complete up to --max instructions (3) over: add sub and orr eor bic orn eon with shifts, neg mvn mul madd msub umulh smulh udiv, all
shifts, extr, ubfx sbfx, clz cls rbit rev rev16, mov #imm, and cmp/tst/subs + csel csinc csinv csneg (2 instructions). Immediates come
from the expression (--const adds more). Values equal on 20 test inputs count as one. One extra last instruction is tried when it can be inverted (add sub eor ror mvn rbit rev).
The printed words then run against the C: on all inputs if there are at most 2^32, else on 2^26 (edges, small, sparse, random).
No memory. Arguments are assumed extended to the register width.

--neon: byte lanes, up to 3 instructions (complete to 2 with any constant, at 3 with constants near the expression, --const adds), a table
(tbl, 1 to 4 registers) as the last one (3 registers count as 2 vector ops, 4 as 3: that is what an M4 takes), and with --mask two halves of 1 or 2 instructions joined by orr or and. All inputs are run.
  mc super --neon --mask "c < 0x20 || c == '\"' || c == 92"
  mc super --neon "c < 10 ? c + '0' : c - 10 + 'a'" --args "u8 c=0..15"'''
T = {"u8": ("uint8_t", 8, 0), "i8": ("int8_t", 8, 1), "u16": ("uint16_t", 16, 0), "i16": ("int16_t", 16, 1), "u32": ("uint32_t", 32, 0),
     "i32": ("int32_t", 32, 1), "u64": ("uint64_t", 64, 0), "i64": ("int64_t", 64, 1)}


def constants(expr, extra, w):
    """Immediates worth a try: small ones, masks, and everything near a number of the expression."""
    m = (1 << w) - 1
    lit = [int(x, 0) for x in re.findall(r"(?<![\w.])(0[xX][0-9a-fA-F]+|\d+)(?=[uUlL]*(?![\w.]))", re.sub(r"'.'", " ", expr)) if not re.match(r"0\d", x)]
    lit += [ord(c) for c in re.findall(r"'(.)'", expr)] + extra
    near = {v for x in lit for v in (x - 1, x, x + 1, -x, ~x, x ^ 32)} | {a - b for a in lit for b in lit} | {a - b + c for a in lit for b in lit for c in lit if len(lit) <= 6}
    near |= {(1 << k) // x + d for x in lit if 1 < x < 1 << 16 for k in (8, 10, 11, 12, 13, 16, 17, 18, 19, 20, 32) for d in (0, 1) if k < w}
    rep = [0x0101010101010101 * b for b in (1, 0x0f, 0x33, 0x55, 0x7f, 0x80, 0xfe, 0xf0, 0xaa, 0xcc)] + [0x00ff00ff00ff00ff, 0x0000ffff0000ffff]
    base = set(range(1, 10)) | {10, 15, 16, 31, 32, 48, 63, 64, 127, 128, 255, 256}
    allc = {v & m for v in near | base | set(rep) | {(1 << k) - 1 for k in range(1, w)} | {1 << k for k in range(w)}}
    lits = {v & m for v in near}
    add = sorted(v for v in allc if 0 < v < 4096 and (v in lits or v in base or v & (v - 1) == 0))
    log = sorted(v for v in allc if logical(v, w))
    hw = lambda v: any(v >> s << s == v and v >> s < 65536 or (v ^ m) >> s << s == v ^ m and (v ^ m) >> s < 65536 for s in range(0, w, 16))
    mov = sorted(v for v in allc if (v in lits or v in (1, 9, 10, 16, 32, m) or v in [r & m for r in rep]) and (hw(v) or logical(v, w)))
    cmp_ = sorted(v for v in lits | {0, 1} if v < 4096)
    tst = sorted(v for v in lits | {1, 1 << (w - 1)} if logical(v, w))
    sh_ = sorted({k for k in {1, 2, 3, 4, 5, 6, 7, 8, 16, 24, 31, 32, 48, 63} | {v for v in lits} if 0 < k < w})
    return add, log, mov, cmp_[:24], tst[:12], sh_


def free_names(expr):
    t = re.sub(r"'(?:\\.|.)'|0[xX]\w+|\d+[uUlL]*", " ", expr)
    return [n for n in dict.fromkeys(re.findall(r"(?<![\w.])([A-Za-z_]\w*)\b(?!\s*\()", t)) if not re.fullmatch(r"u?int\d*(_t)?|unsigned|signed|long|short|char|sizeof", n)]


def neon(o):
    from . import super_c
    from .cmd_imm import options
    a = re.findall(r"([ui]8)\s+([A-Za-z_]\w*)\s*(?:=\s*(-?\w+)\s*\.\.\s*(-?\w+))?\s*(?:,|$)", o.args) if o.args is not None else [("u8", n, "", "") for n in free_names(o.expr)]
    if not 1 <= len(a) <= 2 or o.args is not None and len(a) != len(o.args.split(",")):
        die("--neon takes one or two u8 or i8 arguments, e.g. --args \"u8 c=0..63\"")
    if o.max > 3:
        o.max = 3
    decl = "".join("%s %s = (%s)v[%d]; (void)%s; " % (T[t][0], n, T[t][0], i, n) for i, (t, n, _, _) in enumerate(a))
    rng = " && ".join(["(%s)" % o.pre] + ["%s >= %s && %s <= %s" % (n, lo, n, hi) for _, n, lo, hi in a if lo])
    try:
        ks = [int(x, 0) for x in o.const.split(",") if x]
    except ValueError:
        die("--const takes numbers")
    t = o.expr + " " + o.pre
    esc = {"n": 10, "t": 9, "r": 13, "0": 0, "a": 7, "b": 8, "f": 12, "v": 11}
    lit = ks + [esc.get(c[-1], ord(c[-1])) if len(c) > 1 else ord(c) for c in re.findall(r"'(\\.|[^\\])'", t)] + [int(x, 0) for x in re.findall(r"(?<![\w.])(0[xX][0-9a-fA-F]+|[1-9]\d*|0)(?![\w.])", re.sub(r"'(?:\\.|.)'", " ", t))]
    near = {v & 255 for x in lit for v in (x - 1, x, x + 1, -x, ~x)} | {(x - y) & 255 for x in lit for y in lit} | {0, 1, 2, 3, 4, 7, 8, 15, 16, 31, 32, 63, 64, 127, 128, 192, 223, 224, 240, 254, 255}
    ks = sorted(near)
    gen = "\n".join(["enum { NA = %d, MASKS = %d, NCONST = %d, ALLK = 0 };" % (len(a), o.mask, len(ks)), "static const int CONST[] = { %s };" % ", ".join(map(str, ks)),
                     "static inline uint8_t spec(const uint8_t *v) { %sreturn %s; }" % (decl, "(%s) ? 255 : 0" % o.expr if o.mask else "(uint8_t)(%s)" % o.expr),
                     "static inline int pre(const uint8_t *v) { %sreturn %s; }" % (decl, rng)])
    cc, flags, nt = crt.cc(), crt.cc_flags(), min(64, os.cpu_count() or 4)
    R = {"expr": o.expr, "mask": o.mask, "solutions": []}
    with tempfile.TemporaryDirectory(prefix="mc-super-") as d:
        def build(text, name, more=()):
            with open(d + "/%s.c" % name, "w") as f:
                f.write(text.replace("@GEN@", gen))
            r = sh([cc] + flags + ["-O3", "-w", "-mcpu=native", d + "/%s.c" % name, *more, "-o", d + "/" + name, "-lpthread"])
            if r.returncode:
                e = re.search(r"error: (.*)", r.stderr)
                die("the expression does not compile: %s" % (e.group(1) if e else r.stderr[:600]))
        build(super_c.NEON, "s")
        r = sh([d + "/s", str(o.max), str(o.secs), str(nt), str(int(o.fast))], timeout=o.secs + 60)
        if "NOINPUT" in r.stdout:
            die("no input meets the range and --pre")
        m = re.search(r"DONE (\d+) (\d+) (\S+) (\d+)", r.stdout)
        if not m:
            die("the search stopped: exit %d %s" % (r.returncode, r.stderr[-300:]))
        R.update(complete_to=int(m[1]), timed_out=m[2] == "1", seconds=float(m[3]), tried=int(m[4]))
        S = [(int(c), int(l), [x for x in t.split(";") if x], dict(x.split("=") for x in k.split())) for c, l, t, k in re.findall(r"SOL (\d+) (\d+) (.*)\|(.*)", r.stdout)]
        twins = collections.Counter(tuple(t) for _, _, t, _ in S)           # the same words with other constants: one idea, shown once
        first = {}
        for x in S:                                 # sorted by cost already
            first.setdefault(tuple(x[2]), x)
        S = list(first.values())[:max(8, o.top)]
        if S:
            g, text = crt.sym, ".text\n"
            for i, (_, _, t, k) in enumerate(S):
                L = []
                for rg, v in k.items():
                    b = bytes.fromhex(v) if len(v) == 32 else bytes([int(v)]) * 16
                    for h, w in enumerate((int.from_bytes(b[:8], "little"), int.from_bytes(b[8:], "little"))):
                        L += ["movz x9, #%d" % (w & 65535)] + ["movk x9, #%d, lsl #%d" % (w >> s & 65535, s) for s in (16, 32, 48)] + ["fmov d%s, x9" % rg[1:] if not h else "mov %s.d[1], x9" % rg]
                text += ".globl %s\n.p2align 4\n%s:\n  %s\n  ret\n" % (g("s%d" % i), g("s%d" % i), "\n  ".join(["ldp q0, q1, [x0]"] + L + t + ["str q0, [x1]"]))
            with open(d + "/w.o", "wb") as f:
                f.write(assemble_object(text, what="the sequences found"))
            build("#define NF %d\n" % len(S) + super_c.NCHECK.replace("@PROTO@", "".join("void s%d(const uint8_t *, uint8_t *);" % i for i in range(len(S)))).replace("@FNS@", ", ".join("s%d" % i for i in range(len(S)))), "v", [d + "/w.o"])
            q = sh([d + "/v"], timeout=60).stdout
            bad = re.findall(r"F (\d)", q)
            R["checked"], R["proven"], R["wrong"] = int(re.search(r"N (\d+)", q)[1]), True, bad.count("1")
            for (c, l, t, k), b in zip(S, bad):
                if b == "0" and len(R["solutions"]) < o.top:
                    w = assemble("\n".join(t), "arm64", "darwin")
                    R["solutions"].append({"instructions": len(t), "ops": c, "latency": l, "twins": twins[tuple(t)] - 1, "words": [["%08x" % int.from_bytes(w[4 * i:4 * i + 4], "little"), x] for i, x in enumerate(t)],
                                           "constants": {a: "bytes " + " ".join(v[i:i + 2] for i in range(0, 32, 2)) if len(v) == 32 else "16 x 0x%02x" % int(v) for a, v in k.items()}})
    if R.get("wrong"):
        print("mc: %d candidates failed on the real words and were dropped: the model of an instruction in super_c.py is wrong" % R["wrong"], file=sys.stderr)
    if o.json:
        print(json.dumps(R))
        return 0 if R["solutions"] else 1
    print("super --neon %s%s    in: %s" % ("--mask " * o.mask, o.expr, ", ".join("v%d = 16 x %s" % (i, x[1]) for i, x in enumerate(a))))
    for s in R["solutions"]:
        print("  %d instruction%s, %d vector op%s, %d cycles latency" % (s["instructions"], "s" * (s["instructions"] != 1), s["ops"], "s" * (s["ops"] != 1), s["latency"]) + "    (%d more with other constants)" % s["twins"] * (s["twins"] > 0))
        for k, v in s["constants"].items():
            print("    %-8s ; %s = %s" % ("", k, v))
        for w, t in s["words"]:
            print("    %s ; %s" % (w, t))
    if R["solutions"]:
        print("  PROVEN: the words ran on all %d inputs and equal the C" % R["checked"])
    else:
        print("  nothing found%s. Next: a tighter range or --pre, or --const" % (": out of time, --secs N gives more" if R["timed_out"] else " up to %d instructions" % o.max))
    print("  %.1f s, %.1e candidates" % (R["seconds"], R["tried"]))
    return 0 if R["solutions"] else 1


def main(argv):
    p = argparse.ArgumentParser(prog="mc super", description=HELP, epilog=DOC, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("expr", help="C expression of the arguments")
    p.add_argument("--args", help='"u8 c, u32 n=1..64": up to 4 (default: each free name is a u64)')
    p.add_argument("--ret", choices=sorted(T), help="result type (default: the register width)")
    p.add_argument("--pre", default="1", help="C condition that every input meets, e.g. \"isdigit(c)\"")
    p.add_argument("--care", default="-1", help="mask of the result bits that matter")
    p.add_argument("--const", default="", help="more immediates to try: 9,0x1999")
    p.add_argument("--max", type=int, default=3, help="instructions, 1 to 4 (4 takes minutes with two arguments)")
    p.add_argument("--fast", action="store_true", help="lowest latency first: search on to --max after the shortest is found")
    p.add_argument("--top", type=int, default=3)
    p.add_argument("--secs", type=float, default=60, help="stop the search after this time")
    p.add_argument("--neon", action="store_true", help="byte lanes: one or two u8/i8 arguments, 16 at a time")
    p.add_argument("--mask", action="store_true", help="with --neon: the expression is a condition, the lane becomes 0xff or 0")
    p.add_argument("--json", action="store_true")
    o = p.parse_args(argv)
    crt.posix_only("super")
    if host()["arch"] != "arm64":
        die("super searches AArch64 and runs what it finds: it needs an arm64 host")
    if o.neon or o.mask:
        return neon(o)
    if not 1 <= o.max <= 4:
        die("--max is 1 to 4")
    if o.args is None:
        names = free_names(o.expr)
        o.args = ", ".join("u64 " + n for n in names)
    args = []
    for a in o.args.split(",") if o.args.strip() else []:
        m = re.fullmatch(r"\s*([ui]\d+)\s+([A-Za-z_]\w*)\s*(?:=\s*(-?\w+)\s*\.\.\s*(-?\w+))?\s*", a)
        if not m or m[1] not in T:
            die("--args: cannot read %r. Form: \"u8 c, u32 n=1..64\", types %s" % (a.strip(), " ".join(T)))
        w, sg = T[m[1]][1:]
        try:
            lo, hi = (int(m[3], 0), int(m[4], 0)) if m[3] else (-(1 << w - 1), (1 << w - 1) - 1) if sg else (0, (1 << w) - 1)
        except ValueError:
            die("--args: the range of %s needs numbers" % m[2])
        if lo > hi or lo < (-(1 << w - 1) if sg else 0) or hi >= 1 << (w - sg):
            die("--args: the range of %s does not fit %s" % (m[2], m[1]))
        args.append((m[1], m[2], lo, hi, bool(m[3])))
    if not 1 <= len(args) <= 4:
        die("the expression needs 1 to 4 arguments, I see %d" % len(args))
    W = 64 if any(T[a[0]][1] == 64 for a in args) or o.ret and T[o.ret][1] == 64 else 32
    ret = o.ret or "u%d" % W
    try:
        care, extra = int(o.care, 0) & (1 << W) - 1 & (1 << T[ret][1]) - 1 if o.ret else int(o.care, 0) & (1 << W) - 1, [int(x, 0) for x in o.const.split(",") if x]
    except ValueError:
        die("--care and --const take numbers")
    lists = constants(o.expr + " " + (o.pre if o.pre != "1" else ""), extra, W)
    arr = lambda n, c, v: "static const u64 %s[] = { %s }; enum { %s = %d };" % (c, ", ".join("%dull" % x for x in v) or "0", n, len(v))
    decl = "".join("%s %s = (%s)v[%d]; (void)%s; " % (T[t][0], n, T[t][0], i, n) for i, (t, n, *_) in enumerate(args))
    k = len(args)
    gen = "\n".join(["#include <ctype.h>", "enum { W = %d, NA = %d };" % (W, k), "#define CARE 0x%xull" % care,
                     "static const int AW[] = { %s }, AS[] = { %s }, AR[] = { %s };" % tuple(", ".join(str(int(f(a))) for a in args) for f in (lambda a: T[a[0]][1], lambda a: T[a[0]][2], lambda a: a[4])),
                     "static const u64 ALO[] = { %s }, AHI[] = { %s };" % tuple(", ".join("%dull" % (a[j] & (1 << 64) - 1) for a in args) for j in (2, 3)),
                     arr("NADD", "CADD", lists[0]), arr("NLOG", "CLOG", lists[1]), arr("NMOV", "CMOV", lists[2]), arr("NCMP", "CCMP", lists[3]), arr("NTST", "CTST", lists[4]), arr("NSH", "SH", lists[5]),
                     "static inline u64 spec(const u64 *v) { %sreturn (u64)(%s)(%s)%s; }" % (decl, T[ret][0], o.expr, " & 0xffffffffull" if W == 32 else ""),
                     "static inline int pre(const u64 *v) { %sreturn (int)!!(%s); }" % (decl, o.pre)])
    from . import super_c
    cc, flags, nt = crt.cc(), crt.cc_flags(), min(64, os.cpu_count() or 4)
    R = {"expr": o.expr, "args": o.args, "width": W, "solutions": []}
    with tempfile.TemporaryDirectory(prefix="mc-super-") as d:
        def build(text, name, more=()):
            with open(d + "/%s.c" % name, "w") as f:
                f.write(text.replace("@GEN@", gen))
            r = sh([cc] + flags + ["-O3", "-w", "-mcpu=native", d + "/%s.c" % name, *more, "-o", d + "/" + name, "-lpthread"])
            if r.returncode:
                e = re.search(r"error: (.*)", r.stderr)
                die("the expression does not compile: %s" % (e.group(1) if e else r.stderr[:600]))
        build(super_c.SEARCH, "s")
        r = sh([d + "/s", str(o.max), str(o.secs), str(nt), str(int(o.fast))], timeout=o.secs + 60)
        if "NOINPUT" in r.stdout:
            die("no input meets --pre %r" % o.pre)
        m = re.search(r"DONE (\d+) (\d+) (\S+) (\d+)", r.stdout)
        if not m:
            die("the search stopped: exit %d %s" % (r.returncode, r.stderr[-300:]))
        R.update(complete_to=int(m[1]), timed_out=m[2] == "1", seconds=float(m[3]), tried=int(m[4]))
        S = [(int(c), int(l), [x for x in t.split(";") if x]) for c, l, t in re.findall(r"SOL (\d+) (\d+) (.*)", r.stdout)]
        # the rival: clang with the same knowledge
        ct = ", ".join("%s %s" % (T[t][0], n) for t, n, *_ in args)
        know = [o.pre] if o.pre != "1" else []
        know += ["%s >= %d && %s <= %d" % (n, lo, n, hi) for t, n, lo, hi, g in args if g]
        with open(d + "/c.c", "w") as f:
            f.write("#include <stdint.h>\n#include <ctype.h>\n%s rival(%s) { %sreturn %s; }\n" % (T[ret][0], ct, "".join("__builtin_assume(%s); " % x for x in know if "(" not in x), o.expr))
        c = sh([cc] + flags + ["-O3", "-w", "-mcpu=native", "-c", d + "/c.c", "-o", d + "/c.o"])
        if c.returncode == 0:
            with open(d + "/c.o", "rb") as f:
                R["clang"] = [t for _, _, t in disassemble(read_object(f.read())["text"], "arm64") if t != "ret"]
        if S:
            S, n = S[:max(8, o.top)], 1
            for a in args:
                n *= a[3] - a[2] + 1
            full = n <= 1 << 32
            g = crt.sym
            asm = ".text\n" + "".join(".globl %s\n.p2align 4\n%s:\n  %s\n  ret\n" % (g("s%d" % i), g("s%d" % i), "\n  ".join(t)) for i, (_, _, t) in enumerate(S))
            with open(d + "/w.o", "wb") as f:
                f.write(assemble_object(asm, what="the sequences found"))
            build("#define NF %d\n" % len(S) + super_c.CHECK.replace("@PROTO@", "".join("u64 s%d(u64, u64, u64, u64);" % i for i in range(len(S)))).replace("@FNS@", ", ".join("s%d" % i for i in range(len(S)))), "v", [d + "/w.o"])
            q = sh([d + "/v", str(n if full else 1 << 26), str(int(full)), str(nt)], timeout=600)
            bad = re.findall(r"F (\d)(.*)", q.stdout)
            if len(bad) != len(S):
                die("the check stopped: exit %d %s" % (q.returncode, q.stderr[-300:]))
            R["checked"], R["proven"] = n if full else 1 << 26, full
            R["wrong"] = sum(b == "1" for b, _ in bad)
            for (c, l, t), (b, _) in zip(S, bad):
                if b == "0" and len(R["solutions"]) < o.top:
                    words = assemble("\n".join(t), "arm64", "darwin")
                    R["solutions"].append({"instructions": c, "latency": l, "words": [["%08x" % int.from_bytes(words[4 * i:4 * i + 4], "little"), x] for i, x in enumerate(t)]})
    if R.get("wrong"):
        print("mc: %d candidates failed on the real words and were dropped: the model of an instruction in super_c.py is wrong" % R["wrong"], file=sys.stderr)
    if o.json:
        print(json.dumps(R))
        return 0 if R["solutions"] else 1
    print("super %s    args: %s%s" % (o.expr, o.args, "    when " + o.pre if o.pre != "1" else ""))
    for s in R["solutions"]:
        print("  %d instruction%s, %d cycle%s latency" % (s["instructions"], "s" * (s["instructions"] != 1), s["latency"], "s" * (s["latency"] != 1)))
        for w, t in s["words"]:
            print("    %s ; %s" % (w, t))
    if R["solutions"]:
        print("  %s" % ("PROVEN: the words ran on all %d inputs and equal the C" % R["checked"] if R["proven"] else
                        "the words equal the C on %d inputs (edges and random): strong evidence, not a proof" % R["checked"]))
        if not o.fast and R["solutions"][0]["instructions"] <= R["complete_to"] + 1:
            print("  no shorter one exists in the searched set")
    else:
        print("  nothing up to %d instructions%s" % (R["complete_to"], ": out of time, --secs N gives more" if R["timed_out"] else
              ". Next: --max %d, --const for an immediate it cannot guess, or a tighter --args range or --pre" % min(4, o.max + 1)))
    if "clang" in R:
        print("  clang -O3 with the same facts: %d%s" % (len(R["clang"]), ": " + "; ".join(R["clang"]) if len(R["clang"]) <= 8 else ""))
    print("  %.1f s, %.1e candidates" % (R["seconds"], R["tried"]))
    if any(T[a[0]][1] < W for a in args):
        print("  note: a narrow argument must arrive extended to %d bits (ldrb, uxtb, sxtw do it)" % W)
    return 0 if R["solutions"] else 1
