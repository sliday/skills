"""mc race: is the hand code correct, ABI-clean, and faster than the compiler? One command, one verdict."""
import argparse
import hashlib
import json
import math
import os
import random
import re
import shlex
import shutil
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from . import cmd_words, crt, mutate
from .cmd_insn import chip
from .common import assemble_object, cache_dir, die, disassemble, find_tool, host, need_tool, read_object, sh, _ARM_MARCH
from .race_c import ARM_TRAMP, DRIVER, X86_TRAMP

HELP = "fuzz hand code against a C reference, check the ABI, time it against the compiler"

DOC = """sig language:  "RET (ARG, ARG, ...)"
  RET   void | u8 i8 u16 i16 u32 i32 u64 i64 f32 f64 | ptr (compared as an address)
  ARG   size n[=LO..HI[/STEP]]                a length; fuzzed over 0, 1, 2 ... and large values (default 0..1024)
        in|out|inout TYPE name[LEN][=LO..HI] [align N] [valid N]    LEN is a C expression over the size names; `valid ret`: only the
                                              first ret elements must match, the rest up to LEN is free (a decoder that stops at an error)
        TYPE name[=LO..HI]                    a scalar; LO..HI bounds it (floats too)
  examples
    "u64 (in u8 s[n], size n)"
    "void (out f32 c[n*n], in f32 a[n*n], in f32 b[n*n], size n=1..64)"
    "ptr (in u8 s[n]=1..255, i32 c=0..0, size n)"       time a search that scans to the end
    "void (inout i32 a[n], size n=8..4096/8)"           lengths that are multiples of 8
    "void (out u8 d[(h-1)*ds+4*w], in u8 s[(h-1)*ss+4*w], size w=1..64, size h=1..8, size ds=4*w..4*w+64, size ss=4*w..4*w+64)"
                                                        an image: a range may use other sizes. Timed at its low end; --n w=256,ds=1100,h=16 sets them

--asm takes .s .S .o .c, raw .bin (starts at the entry point), or an `mc words` listing (.lst .words).
The reference defines a C function with the same name and the same ABI signature.

what a PASS covers: equal results on every case (sizes 0..1024 or your range, plus each timed size), no byte touched outside a buffer (guard page on one
side, canary bytes on the other, sides swapped every case), `in` buffers unchanged, callee-saved
registers, sp, x18, FP control state and the caller's frame intact, garbage in unused argument bits tolerated.
timing: calls run back to back on independent inputs, so short calls overlap in the core (throughput);
--serial makes each call wait for the last result (latency). --use reads every out buffer with the core after each call, the same read for all,
inside the time: the real cost when the caller needs the array next. On by itself when a side enters SME (smstart). Cycles, random order inside each round, several link layouts, 95% bootstrap interval of the
time ratio hand/rival. A copy of the reference races the reference: that spread is the noise floor, and
a ratio closer to 1 than the floor is a TIE. The `tiny` line (n = 1, 2, 4, 8) does not count for --must-win. With --tol, sizes past 1024 get tol * n/1024, as rounding error grows with n."""

TYPES = {"u8": ("uint8_t", 1), "i8": ("int8_t", 1), "u16": ("uint16_t", 2), "i16": ("int16_t", 2), "u32": ("uint32_t", 4),
         "i32": ("int32_t", 4), "u64": ("uint64_t", 8), "i64": ("int64_t", 8), "f32": ("float", 4), "f64": ("double", 8)}
ORDER = ["u8", "i8", "u16", "i16", "u32", "i32", "u64", "i64", "f32", "f64"]
ALIAS = {"float": "f32", "double": "f64", "int": "i32", "unsigned": "u32", "char": "i8", "size_t": "u64", "ssize_t": "i64", "bool": "u8",
         **{"%sint%d_t" % (u, b): ("u" if u else "i") + str(b) for u in ("", "u") for b in (8, 16, 32, 64)}}


def num(s):
    s = s.strip()
    try:
        return int(s, 0)
    except ValueError:
        try:
            return float(s)
        except ValueError:
            die("bad number %r in --sig" % s)


def from_c(ret, parts):
    """A C parameter list in the sig language, as far as C tells it; None when it is not C."""
    out, n = [], next((p.split()[-1] for p in parts if re.match(r"size_t\s+\w+$", p)), "n")
    for p in parts:
        q = re.fullmatch(r"(const\s+)?(\w+)\s*(?:\*\s*(?:restrict\s+|__restrict\s+)?(\w+)|\s(\w+))", p)
        if not q or ALIAS.get(q[2], q[2]) not in TYPES:
            return None
        t = ALIAS.get(q[2], q[2])
        out.append("%s %s %s[%s]" % ("in" if q[1] else "out", t, q[3], n) if q[3] else "size " + q[4] if q[2] == "size_t" else t + " " + q[4])
    return '"%s (%s)"' % (ret, ", ".join(out))


def parse_sig(sig):
    m = re.fullmatch(r"\s*(\w+)(?:\s+\w+)?\s*\((.*)\)\s*;?\s*", sig, re.S)
    if not m:
        die('bad --sig %r. Shape: "u64 (in u8 s[n], size n)"' % sig)
    ret = ALIAS.get(m.group(1), m.group(1))
    if ret not in TYPES and ret not in ("void", "ptr"):
        die("unknown return type %r: use void, ptr or one of %s" % (ret, " ".join(ORDER)))
    args, depth, cur, parts = [], 0, "", []
    for c in m.group(2) + ",":
        depth += (c in "([") - (c in ")]")
        if c == "," and not depth:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += c
    for p in [x for x in parts if x and x != "void"]:
        q = re.fullmatch(r"(?:(in|out|inout)\s+)?(\w+)\s+(\w+)\s*(?:\[(.*?)\])?\s*(?:=\s*([^\s/]+?)\s*(?:\.\.\s*([^\s/]+))?\s*(?:/\s*(\d+))?)?\s*(?:align\s+(\d+))?\s*(?:\bvalid\s+(.+))?", p)
        if not q:
            c = from_c(ret, parts)
            die("cannot read argument %r. Shapes: size n | in u8 s[n] | u32 k=0..31" % p + (". From your C prototype, set the lengths, e.g. [2*n]: " + c if c else ""))
        d, t, name, ln, lo, hi, step, al, vl = q.groups()
        t = ALIAS.get(t, t)
        if t != "size" and t not in TYPES:
            die("unknown type %r in %r: use size or one of %s" % (t, p, " ".join(ORDER)))
        if (ln is None) != (d is None):
            die("argument %r: a buffer needs both a direction (in, out, inout) and [LEN]" % p)
        a = {"name": name, "type": "u64" if t == "size" else t, "buf": ln is not None, "dir": d, "len": ln, "size": t == "size",
             "lo": None if lo is None else expr(lo), "align": int(al or 1), "step": int(step or 1), "valid": vl}
        if vl and (d not in ("out", "inout") or not re.fullmatch(r"[\w\s+\-*/%()<>&|~?:=]+", vl)):
            die("%r: `valid` belongs to an out or inout buffer and takes an integer C expression over the size names and ret" % p)
        a["hi"] = a["lo"] if hi is None else expr(hi)
        if isinstance(a["lo"], str) or isinstance(a["hi"], str):
            if a["buf"] or a["type"][0] == "f":
                die("%r: a range may use other sizes only on an integer argument" % p)
            a.update(dep=(str(a["lo"]), str(a["hi"])), size=True, lo=0, hi=0)
        if a["lo"] is not None and a["hi"] < a["lo"]:
            die("empty range in %r" % p)
        if a["step"] < 1 or a["align"] & (a["align"] - 1) or a["align"] < 1:
            die("step must be >= 1 and align a power of two in %r" % p)
        args.append(a)
    names = [a["name"] for a in args]
    if len(set(names)) != len(names):
        die("argument names repeat in --sig")
    sc = {a["name"]: a for a in args if not a["buf"]}
    for a in args:
        if a["buf"]:
            if not re.fullmatch(r"[\w\s+\-*/%()<>&|~?:=]+", a["len"]):
                die("length %r: only integer C expressions over the size names" % a["len"])
            for w in re.findall(r"[A-Za-z_]\w*", a["len"]):
                if w not in sc:
                    die("length %r uses %r, which is not a scalar argument" % (a["len"], w))
                if sc[w]["type"][0] == "f":
                    die("length %r uses the float %r" % (a["len"], w))
                sc[w]["size"] = True
            for w in re.findall(r"[A-Za-z_]\w*", a["valid"] or ""):
                if w != "ret" and w not in sc or w == "ret" and ret[0] not in "ui":
                    die("valid %r uses %r: use size names, or ret of a function that returns an integer" % (a["valid"], w))
    for a in args:
        if a["size"]:
            if a["lo"] is None:
                a["lo"], a["hi"], a["deflt"] = 0, 1024, True
            if a["lo"] < 0:
                die("size %s cannot be negative" % a["name"])
    free = {a["name"] for a in args if a["size"] and "dep" not in a}
    for a in args:
        for w in re.findall(r"[A-Za-z_]\w*", " ".join(a.get("dep", ()))):
            if w not in free:
                die("the range of %s uses %r: only size arguments may stand there, and one with such a range must come first" % (a["name"], w))
        free.add(a["name"])
    derive(args)
    env = {a["name"]: a["hi"] for a in args if a["size"]}
    if any(a["buf"] and _len(a, env) > 1 << 16 for a in args):          # n*n buffers: unbounded n would fuzz for hours
        for a in args:
            if a.get("deflt"):
                a["hi"] = 64
                del a["deflt"]
                a["cut"] = True
        derive(args)
    return ret, args


def expr(s):
    """A number, or text when it names another argument."""
    return s if set(re.findall(r"\b[A-Za-z_]\w*", s)) - {"inf", "nan", "e"} else num(s)


def derive(args):
    """The widest values of each range that depends on other sizes."""
    ends = [{a["name"]: a[k] for a in args if a["size"] and "dep" not in a} for k in ("lo", "hi")]
    for a in args:
        if "dep" in a:
            v = [_len({"len": e}, env) for e in a["dep"] for env in ends]
            a["lo"], a["hi"] = min(v), max(v)
            ends[0][a["name"]], ends[1][a["name"]] = a["lo"], a["hi"]


def env_at(args, n, pin=()):
    """Every size of one timing row: --n, held inside each range, and the pinned ones."""
    pin = dict(pin)
    env = {a["name"]: pin.get(a["name"], n if a.get("deflt") else a["lo"] + (min(max(n, a["lo"]), a["hi"]) - a["lo"]) // a["step"] * a["step"]) for a in args if a["size"] and "dep" not in a}
    for a in args:
        if "dep" in a:
            env[a["name"]] = pin.get(a["name"], _len({"len": a["dep"][0]}, env))
    return env


def arg_regs(args):
    """Register (or "stack") that carries each argument on the host ABI."""
    arm, win = host()["arch"] == "arm64", host()["os"] == "windows"
    ints = ["x%d" % i for i in range(8)] if arm else ["rcx", "rdx", "r8", "r9"] if win else ["rdi", "rsi", "rdx", "rcx", "r8", "r9"]
    out, ni, nf = [], 0, 0
    for i, a in enumerate(args):
        fp = a["type"][0] == "f" and not a["buf"]
        k = i if win and not arm else nf if fp else ni
        if fp:
            r = "stack" if k > (7 if arm or not win else 3) else ("s%d" if a["type"] == "f32" else "d%d") % k if arm else "xmm%d" % k
        else:
            r = ints[k] if k < len(ints) else "stack"
            if arm and r != "stack" and not a["buf"] and a["type"] not in ("u64", "i64"):
                r = "w" + r[1:]
        nf, ni = nf + fp, ni + (not fp)
        out.append(r)
    return out


def repro(asm, sym, args, context):
    """The `mc step` command that replays the failing case, or None when the report does not hold all inputs."""
    got = {}
    for l in context:
        f = l.split()
        if f[:1] == ["dump"]:
            got["dump " + f[1]] = l.split(None, 2)[2]
            continue
        if len(f) > 1 and not f[0].endswith(":"):
            got.setdefault(f[0], f[1:])
    sets, bufs = [], []
    for a, r in zip(args, arg_regs(args)):
        n = a["name"]
        if r == "stack" or host()["arch"] != "arm64":
            return None
        if a["buf"]:
            size = [int(l.split()[1]) for l in context if l.startswith(n + ": ") and l.endswith(" bytes")]
            v = got.get(n, [])
            whole = a["dir"] == "out" or len(v) * TYPES[a["type"]][1] == size[0] if size else False
            if size and not whole and got.get("dump " + n):
                bufs.append("%s=file:%s" % (n, shlex.quote(got["dump " + n])))
                sets.append("%s=@%s" % (r, n))
                continue
            if not whole or size[0] > 1 << 16:
                return None
            bufs.append("%s=%s" % (n, "zero:%d" % size[0] if a["dir"] == "out" or not v else "%s:%s" % (a["type"], ",".join(v))))
            sets.append("%s=@%s" % (r, n))
        elif n in got:
            sets.append("%s=%s" % (r, got[n][0]))
        else:
            return None
    long = any("=file:" in b for b in bufs)
    return "mc step %s --sym %s%s --set %s%s" % (shlex.quote(asm), "_" if host()["os"] == "darwin" else "", sym, ",".join(sets),
                                                 "".join(" --buf " + b for b in bufs) + " --max 100000 --last 40" * long)


def _len(a, env):
    e = re.sub(r"\s", "", a["len"]).replace("/", "//").replace("&&", " and ").replace("||", " or ")
    if "?" in e:
        die("?: is not supported in length %r. Fix: use the larger length, or pass the length as a size argument" % a["len"])
    try:
        return max(0, int(eval(e, {"__builtins__": {}}, env)))
    except Exception as x:
        die("length %r fails: %s" % (a["len"], x))


def gen(ret, args, impls, o, times):
    """The per-signature part of the driver."""
    arm, mac = host()["arch"] == "arm64", host()["os"] == "darwin"
    bufs, scas = [a for a in args if a["buf"]], [a for a in args if not a["buf"]]
    si = {a["name"]: i for i, a in enumerate(scas)}
    bi = {a["name"]: i for i, a in enumerate(bufs)}
    g = ["#define NB %d" % len(bufs), "#define NS %d" % len(scas), "#define NI %d" % len(impls), "#define HAND %d" % (len(impls) - 1),
         "#define GENB %d" % (next((i for i, a in enumerate(bufs) if a["dir"] != "out"), -1) if o.gen else -1),
         "#define GENX %d" % int(o.gen_exact), "#define SPECIALS %d" % int(o.specials), "#define SERIAL %d" % int(o.serial), "#define COLD %d" % int(o.cold), "#define USE %d" % bool(o.use), "#define USEC %d" % isinstance(o.use, str), "#define TOL %r" % float(o.tol), "#define ATOL %r" % float(o.atol),
         "#define RET %d" % (-1 if ret == "void" else 100 if ret == "ptr" else ORDER.index(ret)),
         "#define SME %d" % int(arm and mac and sh(["sysctl", "-n", "hw.optional.arm.FEAT_SME"]).stdout.strip() == "1"),
         "static const char *IMPL[] = { %s };" % ", ".join('"%s"' % i for i in impls)]
    ext = [{a["name"]: a["hi"] for a in scas if a["size"]}] + [{a["name"]: max(a["hi"], t) for a in scas if a["size"]} for t in times]
    ext += [{a["name"]: a["lo"] for a in scas if a["size"]}] + [env_at(args, t, o.pin) for t in times if t >= 0]
    B, S = [], []
    for i, a in enumerate(bufs):
        e = re.sub(r"[A-Za-z_]\w*", lambda m: "((int64_t)s[%d])" % si[m.group(0)], a["len"])
        g.append("static u64 len%d(const u64 *s) { (void)s; int64_t n = (int64_t)(%s); return n < 0 ? 0 : (u64)n; }" % (i, e))
        if a["valid"]:
            e = re.sub(r"[A-Za-z_]\w*", lambda m: "(int64_t)ret" if m.group(0) == "ret" else "((int64_t)s[%d])" % si[m.group(0)], a["valid"])
            g.append("static u64 vlen%d(const u64 *s, u64 ret) { (void)s; (void)ret; int64_t n = (int64_t)(%s); return n < 0 ? 0 : (u64)n; }" % (i, e))
        cap = max(_len(a, env) for env in ext) * TYPES[a["type"]][1] + 64
        if cap > 1 << 30:
            die("buffer %s reaches %d bytes: bound the sizes, e.g. size n=0..4096" % (a["name"], cap))
        hasr = a["lo"] is not None
        B.append('{"%s", %d, %d, %d, %d, %d, %r, %r, len%d, %d, %s}' % (a["name"], ORDER.index(a["type"]), TYPES[a["type"]][1], {"in": 1, "out": 2, "inout": 3}[a["dir"]],
                                                                   a["align"], hasr, float(a["lo"] or 0), float(a["hi"] or 0), i, cap, "vlen%d" % i if a["valid"] else "0"))
    for a in scas:
        hasr, fl = a["lo"] is not None, a["type"][0] == "f"
        lo, hi = (a["lo"], a["hi"]) if hasr else (0, 0)
        iv = lambda v: "(int64_t)%dull" % (int(v) & (2 ** 64 - 1))
        S.append('{"%s", %d, %d, %d, %d, %d, %s, %s, %d, %r, %r}' % (a["name"], ORDER.index(a["type"]), TYPES[a["type"]][1], a["size"], hasr, a.get("deflt", False),
                                                               "0" if fl else iv(lo), "0" if fl else iv(hi), a["step"], float(lo), float(hi)))
    g.append("static Buf B[] = { %s };" % ", ".join(B + ["{0}"]))
    g.append("static Sca S[] = { %s };" % ", ".join(S + ["{0}"]))
    ce = lambda e: re.sub(r"[A-Za-z_]\w*", lambda m: "((int64_t)sv[%d])" % si[m.group(0)], e)
    g.append("static u64 sv[NS + 1], rnd(void);\nstatic void derive(int timed) { (void)timed; int64_t l, h; (void)l; (void)h; %s\n  if (timed) { %s } }" % (
        " ".join("l = %s; h = %s; sv[%d] = (u64)(l + (timed || h < l ? 0 : (int64_t)(rnd() %% (u64)((h - l) / %d + 1)) * %d));" % (ce(a["dep"][0]), ce(a["dep"][1]), si[a["name"]], a["step"], a["step"])
                 for a in scas if "dep" in a),
        " ".join("sv[%d] = %d;" % (si[k], v) for k, v in o.pin.items())))
    al = [bi[x] for x in o.alias] or [-1, -1]
    g.append("#define ADST %d\n#define ASRC %d" % tuple(al))
    # argument placement: AAPCS64 (Darwin packs stack arguments), or SysV x86-64
    ni = nf = 0
    off, mar = 0, []
    maxi = 8 if arm else 6
    for a in args:
        c, sz = TYPES[a["type"]] if not a["buf"] else ("ptr", 8)
        v = "(u64)(uintptr_t)R[%d].p" % bi[a["name"]] if a["buf"] else "sv[%d]" % si[a["name"]]
        fl = not a["buf"] and a["type"][0] == "f"
        bits = sz * 8
        keep = bits if bits >= 32 or (arm and not mac) else 32          # bits the ABI defines; the rest is garbage
        if keep < 64:
            v = "((%s & 0x%xull) | (rnd() << %d))" % (v, (1 << keep) - 1, keep)
        if fl and nf < 8:
            mar.append("t->v[%d] = %s;" % (2 * nf, v))
            nf += 1
        elif not fl and ni < maxi:
            mar.append("t->x[%d] = %s;" % (ni, v))
            ni += 1
        else:
            s2 = sz if arm and mac else 8
            off = (off + s2 - 1) // s2 * s2
            mar.append("{ u64 q = %s; memcpy((char *)t->stk + %d, &q, %d); }" % (v, off, s2))
            off += s2
    if off > 200:
        die("too many stack arguments (%d bytes): pass a struct pointer" % off)
    tot, upto = sum(w for _, _, w in o.mix), 0
    M = []
    for a, b, w in o.mix:
        upto += w / (tot or 1)
        M.append("{%d, %d, %r}" % (a, b, upto))
    g.append("static const struct { int64_t lo, hi; double upto; } MIX[] = { %s };\n#define NMIX %d\n#define MIXHI %d" % (", ".join(M or ["{0, 0, 1.0}"]), max(1, len(M)), max([b for _, b, _ in o.mix] or [0])))
    g.append("typedef struct Tf Tf;")
    tc = []
    ct = lambda a: ("const " if a["dir"] == "in" else "") + TYPES[a["type"]][0] + " *" if a["buf"] else TYPES[a["type"]][0]
    for a in args:
        if a["buf"]:
            tc.append("(%s)(tp[%d] + v * tstride[%d])" % (ct(a), bi[a["name"]], bi[a["name"]]))
        elif a["type"][0] == "f":
            tc.append("*(const %s *)&s[%d]" % (TYPES[a["type"]][0], si[a["name"]]))
        else:
            tc.append("(%s)s[%d]" % (TYPES[a["type"]][0], si[a["name"]]))
    rt = {"void": "void", "ptr": "void *"}.get(ret) or TYPES[ret][0]
    call = "((%s (*)(%s))f)(%s)" % (rt, ", ".join(ct(a) for a in args) or "void", ", ".join(tc))
    if ret == "void":
        call += ";"
    elif ret[0] == "f":
        call = "{ %s q = %s; u64 z = 0; memcpy(&z, &q, sizeof q); acc += z; }" % (rt, call)
    else:
        call = "acc += (u64)%s%s;" % ("(uintptr_t)" if ret == "ptr" else "", call)
    rst = " ".join("memcpy(tp[%d] + v * tstride[%d], tm_[%d] + v * tstride[%d], tbytes[%d]);" % ((i,) * 5) for i, a in enumerate(bufs) if a["dir"] == "inout")
    d = DRIVER.replace("@RESTORE@", rst).replace("@TCALL@", call)
    m = "static void marshal(T *t) { t->nstk = %d; %s }" % ((off + 15) // 16 * 16, " ".join(mar))
    return d.replace("static T t;", m + "\nstatic T t;").replace("@GEN@", "\n".join(g[:-1]))


def run_cc(cmd, what):
    r = sh(cmd)
    if r.returncode:
        die("%s failed:\n$ %s\n%s" % (what, " ".join(cmd), r.stderr.strip()[:3000]))


def hand_object(path, symname, d):
    """Any accepted input -> (object path, text bytes, offset of the function)."""
    out, ext = d + "/hand.o", os.path.splitext(path)[1].lower()
    if not os.path.isfile(path):
        die("no such file: " + path)
    if ext in (".lst", ".words", ".hex"):
        r = cmd_words.load(path, host()["arch"])
        lines, bad = cmd_words.failures(r, path)
        if bad:
            die("the listing does not verify:\n" + "\n".join(lines), 1)
        at = {k: r["syms"][k] for k in cmd_words.LABELS}
        own = next((k for k in (crt.sym(symname), symname) if k in at), None)
        if own:                                         # a whole program holds more functions: start at the label, not at the first word
            cmd_words.GLOBALS.add(own)
            end = min([v for k, v in at.items() if v > at[own] and k in cmd_words.GLOBALS] or [1 << 63])
            lines = {i.line for i in r["items"] if at[own] <= i.addr < end}
            stuck = ["%s:%d: %s" % (path, n, m) for n, m in cmd_words.immovable(r) if n in lines]
            cmd_words.GLOBALS.add(own)                  # the second parse in there clears it
            if stuck:
                die("%s cannot run at another address:\n%s" % (own, "\n".join(stuck[:4])), 1)
        with open(d + ("/hand.s" if own else "/hand.bin"), "wb") as f:
            f.write(cmd_words.to_asm(r["items"], r["syms"], r["arch"], r["base"]).replace(".p2align 2", ".p2align 6", 1).encode() if own else r["code"])
        path, ext = d + ("/hand.s" if own else "/hand.bin"), ".s" if own else ".bin"
    if ext == ".bin":
        with open(path, "rb") as f:
            b = f.read()
        s = crt.sym(symname)
        obj = assemble_object(".text\n.globl %s\n.p2align 6\n%s:\n%s\n" % (s, s, "\n".join(
            (".inst 0x%08x" % int.from_bytes(b[i:i + 4], "little")) if host()["arch"] == "arm64" and i + 4 <= len(b)
            else ".byte " + ",".join(map(str, b[i:i + 4])) for i in range(0, len(b), 4))), None, None, path)
        with open(out, "wb") as f:
            f.write(obj)
    elif ext == ".o":
        shutil.copy(path, out)
    elif ext == ".s":
        with open(path) as f:
            txt = f.read()
        if host()["arch"] == "x86_64" or ".include" not in txt and ".incbin" not in txt:
            with open(out, "wb") as f:
                f.write(assemble_object(txt, None, None, path))
        else:
            run_cc([crt.cc()] + crt.cc_flags() + [_ARM_MARCH[0], "-I", os.path.dirname(os.path.abspath(path)), "-c", os.path.abspath(path), "-o", out], "assembling " + path)
    else:
        run_cc([crt.cc()] + crt.cc_flags() + ["-O3"] + crt.native_flag() + ["-I", os.path.dirname(os.path.abspath(path)), "-c", path, "-o", out], "compiling " + path)
    with open(out, "rb") as f:
        o = read_object(f.read())
    want = crt.sym(symname)
    if want not in o["syms"]:
        if symname in o["syms"] and host()["os"] == "darwin":
            want = symname
        else:
            die("%s does not define %s in .text. It has: %s" % (path, want, ", ".join(sorted(o["syms"])[:12]) or "no symbols"))
    if want not in o["globals"]:
        die("%s is a local label in %s. Fix: add `.globl %s`" % (want, path, want))
    return out, o, o["syms"][want], want


def x18_scan(text, start):
    """x18 uses on any path from the entry, following branches, so constants stored in .text do not count."""
    rows = {a: t for a, _, t in disassemble(text, "arm64")}
    todo, seen, hits = [start], set(), []
    while todo:
        a = todo.pop()
        while a in rows and a not in seen:
            seen.add(a)
            t = rows[a]
            if re.search(r"\b[xw]18\b", t):
                hits.append((a - start, t))
            m = re.match(r"(b|bl|b\.\w+|bc\.\w+|cbn?z|tbn?z)\s.*?(0x[0-9a-f]+)$", t)
            if m:
                todo.append(int(m.group(2), 16))
            if t.startswith(("b ", "br", "ret", ".inst", "udf")):
                break
            a += 4
    return sorted(hits)


def locate(o, start, pc):
    """Crash pc (relative to the function) -> offset and instruction text."""
    if not -len(o["text"]) <= pc < len(o["text"]) - start:
        return "pc outside the hand code: a wild branch or a lost return address"
    arch = host()["arch"]
    rows = disassemble(o["text"], arch)
    for a, b, t in rows:
        if a <= start + pc < a + len(b):
            return "at +0x%x: %s" % (pc, t)
    return "at +0x%x" % pc


def explain(out, o, start):
    """Driver failure output -> short list of findings."""
    L, F, bufs, ctx = out.splitlines(), [], [], []
    for l in L:
        f = l.split()
        if f and f[0] == "buf":
            bufs.append((f[1], int(f[2], 16), int(f[3]), int(f[4])))
    for l in L:
        f = l.split()
        if not f:
            continue
        if f[0] == "CRASH":
            who, sig, addr, pc, wr = " ".join(f[1:-7]), f[-7], int(f[-5], 16), int(f[-3]), int(f[-1])       # "clang -O3" holds a space
            if who != "hand":
                F.append(("sig", "%s crashed with %s inside %s: the sig or the reference is wrong, not the hand code" % ("the reference" if who != "harness" else "the harness", sig, who)))
                continue
            t = "%s %s" % (sig, locate(o, start, pc))
            if sig == "HANG":
                t = "hang (10 s on one case), " + locate(o, start, pc)
            elif sig in ("SIGSEGV", "SIGBUS"):
                if wr < 0 and ": " in t:            # Linux arm64 gives no direction: the instruction tells it
                    wr = int(t.split(": ", 1)[1].startswith("st"))
                best = None
                for n, p, b, e in bufs:
                    dist = addr - (p + b) if addr >= p + b else p - addr if addr < p else 0
                    if best is None or dist < best[0]:
                        best = (dist, n, p, b)
                if best and best[0] < 1 << 14:
                    n, p, b = best[1:]
                    side = "%d bytes past the end" % (addr - p - b) if addr >= p + b else "%d bytes before the start" % (p - addr) if addr < p else "inside"
                    if addr >= p + b:
                        side = "past the end (first bad byte is +%d)" % (addr - p - b)
                    t += ": %s %s of %s (%d bytes long)" % ({1: "write", 0: "read"}.get(wr, "access"), side, n, b)
                else:
                    t += ": address 0x%x is near no buffer" % addr
            elif sig == "SIGILL":
                t += ": this CPU or mode lacks the instruction (SVE needs smstart on Apple)"
            F.append(("crash", t))
        elif f[0] == "ABI":
            F.append(("abi", l.split("|", 1)[1].strip().replace(" | ", "; ")))
        elif f[0] == "OOB":
            off, n = int(f[2]), int(f[3])
            F.append(("bounds", "%s: wrote outside the buffer at byte %+d (length %d bytes)" % (f[1], off, n)))
        elif f[0] == "INWRITE":
            F.append(("bounds", "%s is an `in` buffer and was modified" % f[1]))
        elif f[0] == "DIFF":
            F.append(("result", l[5:]))
        elif f[0] == "PTR":
            F.append(("result", l[4:]))
        elif f[0] == "REFBAD":
            F.append(("sig", "the reference itself writes outside %s: fix its length in --sig" % f[1]))
        elif f[0] == "REFREAD":
            F.insert(0, ("sig", "the reference reads outside its buffers: the sig or the reference is wrong, not the hand code"))
        elif f[0] == "READSOUT":
            F.append(("bounds", "the hand code's answer depends on bytes outside its buffers (or on registers it never set)"))
        elif f[0] == "REFIN":
            F.append(("sig", "the reference modifies %s, declared `in`: declare it inout" % f[1]))
        elif f[0] in ("HARNESS", "LOAD"):
            F.append(("harness", l))
        elif f[0] == "dump":
            ctx.append(l)
        elif f[0] in ("case", "arg", "input"):
            ctx.append(" ".join(f[1:]) if f[0] != "case" else l)
        elif f[0] == "buf":
            ctx.append("%s: %s bytes" % (f[1], f[3]))
    return F, ctx


# ------------------------------------------------------------ statistics
def med(v):
    v = sorted(v)
    n = len(v)
    return v[n // 2] if n & 1 else (v[n // 2 - 1] + v[n // 2]) / 2


def boot(layouts, rng, B=600):
    """layouts: list of lists of paired log ratios. Resample layouts, then rounds inside each.
    -> point, low, high of the ratio (95%)."""
    point = sum(med(x) for x in layouts) / len(layouts)
    xs = []
    for _ in range(B):
        t = 0
        for _ in layouts:
            x = layouts[rng.randrange(len(layouts))]
            t += med(rng.choices(x, k=len(x)))
        xs.append(t / len(layouts))
    xs.sort()
    return math.exp(point), math.exp(xs[int(0.025 * B)]), math.exp(xs[int(0.975 * B) - 1])


HCOPY = "hand copy"


def analyse(runs, impls, has_inout, hands=()):
    """runs: raw TIME outputs, one per layout -> per implementation numbers and ratios."""
    lay, pmc, reps, cold = [], 1, [], {}
    for out in runs:
        rows = {}
        for l in out.splitlines():
            f = l.split()
            if f[0] == "TIME":
                pmc &= int(f[4])
                rep = int(f[6])
            elif f[0] == "c":
                cold.setdefault(int(f[1]), []).append(float(f[2]))
            elif f[0] == "s":
                rows.setdefault(int(f[1]), {})[int(f[2])] = tuple(int(x) / rep for x in f[3:])
        lay.append(rows)
        reps.append(rep)
    k = 1 if pmc else 0
    hand = len(impls) - 1
    per, ratios, loop_cost = {i: [] for i in range(len(impls))}, {i: [] for i in range(len(impls))}, []
    ns, ins = {i: [] for i in per}, {i: [] for i in per}
    for rows in lay:
        base = med([r[-1][k] for r in rows.values() if -1 in r] or [0]) if has_inout else 0.0
        loop_cost.append(base)
        lr = {i: [] for i in per}
        for r in rows.values():
            for i in per:
                if i in r:
                    per[i].append(r[i][k] - base)
                    ns[i].append(r[i][0])
                    ins[i].append(r[i][2])
            for i in per:
                a, b = (1, 0) if i == 1 else (hand, i)     # impl 1 is the copy of impl 0: the null race
                if a in r and b in r and r[a][k] > base and r[b][k] > base:
                    lr[i].append(math.log((r[a][k] - base) / (r[b][k] - base)))
        for i in per:
            if len(lr[i]) >= 5:
                ratios[i].append(lr[i])
    if any(len(ratios[i]) < 2 for i in per if i != hand):
        die("too few clean samples: the machine kept this thread off the performance cores. Retry when it is less busy", 1)
    rng = random.Random(1)
    nul = boot(ratios[1], rng)
    floor = max(0.01, abs(nul[1] - 1), abs(nul[2] - 1))
    nvs = boot(ratios[impls.index(HCOPY)], rng) if HCOPY in impls else None
    res = {"unit": "cycles" if pmc else "ns", "noise_floor": round(floor, 4), "reps": med(reps), "impl": {}, "vs": {}}
    if has_inout:
        res["restore_cost"] = round(med(loop_cost), 1)
    for i, n in enumerate(impls):
        if i == 1 or n == HCOPY:
            continue
        res["impl"][n] = {"min": round(min(per[i]), 2), "median": round(med(per[i]), 2), "ns": round(med(ns[i]), 2)}
        if pmc:
            res["impl"][n]["instructions"] = round(min(ins[i]), 1)
    if cold:                                         # ns by the counter, to cycles by the clock rate of the warm runs
        ghz = med([r[hand][1] / r[hand][0] for rows in lay for r in rows.values() if hand in r and r[hand][0]]) if pmc else 1.0
        z = med(cold[-1])
        res["cold"] = {n: round((med(cold[i]) - z) * ghz, 1) for i, n in enumerate(impls) if i != 1 and n != HCOPY}
        res["cold_noise"] = round(abs(med(cold[0]) - med(cold[1])) * ghz, 1)
    if has_inout and med(per[hand]) < .02 * res["restore_cost"]:
        res["too_small"] = True
    for i, n in enumerate(impls):
        if i in (1, hand) or n == HCOPY:
            continue
        if "too_small" in res:
            res["vs"][n] = {"ratio": 1.0, "lo": 0.0, "hi": 9.99, "verdict": "TIE", "noise": round(floor, 4)}
            continue
        p, lo, hi = boot(ratios[i], rng)
        fl = max(0.01, abs(nvs[1] - 1), abs(nvs[2] - 1)) if nvs and n in hands else floor
        v = "WIN" if hi < 1 - fl else "LOSS" if lo > 1 + fl else "TIE"
        res["vs"][n] = {"ratio": round(p, 4), "lo": round(lo, 4), "hi": round(hi, 4), "verdict": v, "noise": round(fl, 4)}
    return res


def main(argv):
    p = argparse.ArgumentParser(prog="mc race", description=HELP, epilog=DOC, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--asm", required=True)
    p.add_argument("--ref", required=True)
    p.add_argument("--sym", required=True, help="function name as C sees it (no leading underscore)")
    p.add_argument("--sig", required=True)
    p.add_argument("--n", help="sizes to time, comma separated (default 16,256,4096,65536 inside the size range). Each size argument takes the number, held inside its range; NAME=NUMBER fixes one: --n h=8,16,64")
    p.add_argument("--alias", metavar="OUT=IN", help="both pointers are the same: in-place calls. Correctness only; the reference must not say restrict")
    p.add_argument("--dist", help="size:weight or LO-HI:weight,... (e.g. 0-63:90,4096:10): sizes drawn in random order, weight = number of calls; branch misses count. @FILE: a log of real sizes, one per line. Single sizes get their own row too")
    p.add_argument("--steps", action="store_true", help="time the sizes round every power of 2 and every constant the code compares with; names each size where one more byte costs a jump")
    p.add_argument("--gen", metavar="G.c", help="void gen(uint8_t *p, size_t bytes, uint64_t seed) fills the first input buffer: valid text, JSON, sorted keys. The fuzz flips one bit in some of them")
    p.add_argument("--gen-exact", action="store_true", help="no flipped bits and no random data: every input is what --gen wrote")
    p.add_argument("--vs", action="append", default=[], metavar="B", help="one more rival, repeatable: another hand version of the same function (timed, not fuzzed: race it alone for that)")
    p.add_argument("--ecore", action="store_true", help="macOS: time on the efficiency cores")
    p.add_argument("--cases", type=int, default=3000, help="random cases after the exhaustive small sizes")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--tol", type=float, default=0.0, help="relative error allowed on floats (default: bit exact, NaN equals NaN)")
    p.add_argument("--atol", type=float, default=0.0, help="absolute error allowed, with --tol")
    p.add_argument("--specials", action="store_true", help="feed NaN, infinities, -0 and denormals to float inputs")
    p.add_argument("--layouts", type=int, help="link layouts to average over (default 15, --steps 4)")
    p.add_argument("--rounds", type=int, help="default 40, --steps 12")
    p.add_argument("--cflags", default="", help="extra flags for the reference")
    p.add_argument("--serial", action="store_true", help="each timed call waits for the previous result (latency of the function)")
    p.add_argument("--use", nargs="?", const=True, default=False, metavar="U.c", help="the caller reads every out buffer after each timed call; with --serial the next call waits for it. On by itself for SME code. U.c: your real reader, uint64_t use(const void *p, size_t bytes)")
    p.add_argument("--cold", nargs="?", type=int, const=1024, default=0, metavar="KB", help="one more line per size: the cost of one call after KB of other code and data ran (1024: out of L1, 16384: out of L2 too)")
    p.add_argument("--no-time", action="store_true", help="correctness and ABI only")
    p.add_argument("--mutate", nargs="?", type=int, const=120, default=0, metavar="SECONDS", help="test the test: break one instruction at a time and run the same fuzz; names each one that no case runs or notices. Correctness only")
    p.add_argument("--must-win", action="store_true", help="exit 1 unless the hand code beats every rival at every size")
    p.add_argument("--json", action="store_true")
    p.add_argument("--report", action="store_true", help="add one line to quote: each size with its 95%% interval")
    p.add_argument("--md", action="store_true", help="print the result as one Markdown table, losses and ties included, for a README")
    o = p.parse_args(argv)
    crt.posix_only("race")
    o.no_time = o.no_time or bool(o.mutate)
    o.asked = {"--n": o.n, "--dist": o.dist}              # as given: a timed run fills in its own
    o.layouts = o.layouts if o.layouts is not None else 4 if o.steps else 15
    o.rounds = o.rounds or (12 if o.steps else 40)
    if o.ecore:
        if host()["os"] != "darwin":
            die("--ecore is macOS only. On Linux pin the run: taskset -c CPU mc race ...")
        os.environ["MC_ECORE"] = "1"
    if not re.fullmatch(r"[A-Za-z_]\w*", o.sym):
        die("--sym takes a plain C name")
    if not os.path.isfile(o.ref):
        die("no such file: " + o.ref)
    ret, args = parse_sig(o.sig)
    outb = any(a["buf"] and a["dir"] != "in" for a in args)
    if isinstance(o.use, str) and not os.path.isfile(o.use):
        die("no such file: " + o.use)
    if o.use and not outb:
        die("--use reads out and inout buffers, and --sig has none")
    if o.serial and ret == "void" and not o.use:
        die("--serial needs a return value to wait for. For a void function add --use: the next call then waits for the array")
    if ret == "void" and not any(a["buf"] and a["dir"] != "in" for a in args):
        die("nothing to compare: a void function needs an out or inout buffer in --sig. If the function writes one, declare it inout")
    if o.cases < 0 or o.rounds < 5 or o.layouts < 2:
        die("--cases must be >= 0, --rounds >= 5, --layouts >= 2")
    cut = [a["name"] for a in args if a.get("cut")]
    isf = ret[0] == "f" or any(a["type"][0] == "f" for a in args)
    sizes = [a for a in args if a["size"] and "dep" not in a]
    lo, hi = (min(a["lo"] for a in sizes), max(a["hi"] for a in sizes)) if sizes else (0, 0)
    if any(a.get("deflt") for a in sizes):
        hi = max(hi, 65536)
    if o.steps and (o.dist or o.n):
        die("--steps finds its own sizes: use it without --n and --dist")
    o.pin = {}
    for x in o.n.split(",") if o.n else []:
        k, eq, v = x.partition("=")
        if not eq:
            continue
        a = next((a for a in args if a["size"] and a["name"] == k.strip()), None)
        if not a or not v.strip().isdigit():
            die("--n %s: want SIZE=NUMBER, sizes are %s" % (x, " ".join(a["name"] for a in args if a["size"]) or "none"))
        if "dep" not in a and not a.get("deflt") and not a["lo"] <= int(v) <= a["hi"]:
            die("--n %s is outside %d..%d of --sig" % (x, a["lo"], a["hi"]))
        o.pin[a["name"]] = int(v)
    o.alias = o.alias.split("=") if o.alias else []
    if o.alias:
        d, s = [next((a for a in args if a["buf"] and a["name"] == x), None) for x in (o.alias + [""])[:2]]
        if not d or not s or d is s or d["dir"] == "in" or s["dir"] != "in" or d["type"] != s["type"]:
            die("--alias wants OUT=IN: an out or inout buffer, then an in buffer of the same type and length")
        o.no_time = True
    try:
        asked = [int(x, 0) for x in o.n.split(",") if "=" not in x] if o.n else []
        if o.pin and not asked:
            asked = [next((v for k, v in o.pin.items() if k in [a["name"] for a in sizes]), lo)]
        o.mix = []
        if o.dist and o.dist[0] == "@":         # a log of real sizes, one per line
            try:
                with open(o.dist[1:], encoding="utf-8", errors="replace") as f:
                    log = [int(x, 0) for x in f.read().split()]
            except OSError as e:
                die("cannot read %s: %s" % (o.dist[1:], e.strerror))
            if not log:
                raise ValueError
            log.sort()
            edges = [log[k * (len(log) - 1) // 48] for k in range(49)]        # 48 slices with the same number of calls
            o.mix = [(a, b, 1.0) for a, b in zip(edges, edges[1:])]
        for x in o.dist.split(",") if o.dist and not o.mix else []:
            k, w = x.split(":")
            a, _, b = k.partition("-")
            o.mix.append((int(a, 0), int(b or a, 0), float(w)))
        if any(w <= 0 or a > b for a, b, w in o.mix):
            raise ValueError
    except ValueError:
        die("--n takes numbers separated by commas, --dist takes size:weight or LO-HI:weight, or @FILE with one size per line")
    bad = [n for n in asked + [x for m in o.mix for x in m[:2]] if sizes and not any(a.get("deflt") for a in sizes) and not lo <= n <= hi]
    bad = bad or [n for n in asked if n < 0]
    off = [n for n in asked if sizes and not o.pin and not any(a.get("deflt") or a["lo"] <= n <= a["hi"] and (n - a["lo"]) % a["step"] == 0 for a in sizes)]
    if off and not bad:
        die("--n %d is not a size --sig allows: check the /STEP and the ranges" % off[0])
    if bad:
        die("size %s is outside the size range %d..%d of --sig" % (bad[0], lo, hi))
    if (asked or o.mix or o.steps) and not sizes:
        die("sizes given, but the sig has no size argument")
    auto = not (asked or o.mix or o.steps or o.no_time or o.ecore) and len(sizes) == 1 and sizes[0]["step"] == 1 and lo <= 1 and hi >= 63
    if o.mix:
        asked = sorted({a for a, b, _ in o.mix if a == b} | set(asked)) + [-1]
    times = asked or [n for n in ((16, 256, 4096, 65536) if hi >= 256 else (16, 64)) if lo <= n <= hi] or [hi]
    if not asked and sizes:
        fit = lambda n: all(_len(a, {s["name"]: n if s.get("deflt") else min(n, s["hi"]) for s in args if s["size"]}) * TYPES[a["type"]][1] <= 1 << 28 for a in args if a["buf"])
        s0 = next((a for a in sizes if not a.get("deflt")), None)
        snap = lambda n: s0["lo"] + (n - s0["lo"]) // s0["step"] * s0["step"] if s0 and s0["lo"] <= n <= s0["hi"] else n
        times = sorted({snap(n) for n in times if fit(n)}) or [min(hi, 64)]
    tiny = []
    if auto:            # fixed sizes let the branch predictor learn the path: always show one mix too
        o.mix, o.dist, times = [(lo, 63, 1.0)], "%d-63:1" % lo, times + [-1]
        tiny = [n for n in (1, 2, 4, 8) if lo <= n]
    if not sizes:
        times = [0]
    nat, cc = crt.native_flag(), crt.cc()
    rivals = [("clang -O3" if "clang" in cc else "gcc -O3", cc, ["-O3"] + nat)]
    g = find_tool("gcc")
    if host()["os"] == "linux" and g and "clang" in cc:
        rivals.append(("gcc -O3", g, ["-O3"] + nat))
    if isf:
        rivals.append((rivals[0][0].replace("-O3", "-Ofast"), cc, ["-O3", "-ffast-math"] + nat))
    vs = [os.path.basename(v) for v in o.vs]
    vs = [v if vs.count(v) == 1 else p for v, p in zip(vs, o.vs)]
    if len(set(vs)) < len(vs):
        die("--vs names one file twice")
    impls = [rivals[0][0], "copy"] + [r[0] for r in rivals[1:]] + vs + [HCOPY] * bool(vs) + ["hand"]
    if o.cold and not 64 <= o.cold <= 65536:
        die("--cold takes 64 to 65536 KB")
    R = {"sym": o.sym, "sig": o.sig, "rivals": {r[0]: " ".join(r[2] + o.cflags.split()) for r in rivals}, "notes": [], "report": o.report, "chip": chip()}
    with tempfile.TemporaryDirectory(prefix="mc-race-") as d:
        hobj, hinfo, hstart, hsym = hand_object(o.asm, o.sym, d)
        if o.steps:
            times = step_sizes(hinfo, hstart, lo, hi, max(a["step"] for a in sizes))
        objs = []
        for i, (n, c, fl) in enumerate(rivals):
            run_cc([c] + (crt.cc_flags()) + fl + ["-fPIC", "-w"] + o.cflags.split() + ["-c", o.ref, "-o", d + "/r%d.o" % i], "compiling the reference")
            objs.append(d + "/r%d.o" % i)
        def extent(ob, at):
            return min([v for v in ob["syms"].values() if v > at] or [len(ob["text"])]) - at

        with open(objs[0], "rb") as f:
            ro = read_object(f.read())
        s_ref = crt.sym(o.sym)
        rs = ro["syms"].get(s_ref)
        if rs is None or s_ref not in ro["globals"]:
            die("%s does not define a global C function %s (static, misspelt, or C++ without extern \"C\")" % (o.ref, o.sym))
        R["bytes"] = {"hand": min([v for n, v in hinfo["syms"].items() if v > hstart and n in hinfo["globals"]] or [len(hinfo["text"])]) - hstart,
                      rivals[0][0]: extent(ro, rs) if rs is not None else None}
        vsym, vinfo = {}, []
        for j, v in enumerate(o.vs):
            os.mkdir(d + "/b%d" % j)
            vobj, info, _, vsym[impls.index(vs[j])] = hand_object(v, o.sym, d + "/b%d" % j)
            objs.append(vobj)
            vinfo.append(info)
        if outb and not o.use and host()["arch"] == "arm64" and any(enters_sme(h["text"]) for h in [hinfo] + vinfo):
            o.use = True
            R["notes"].append("SME code: each timed call also reads the result with the core (--use). The SME unit writes the array in its own cache, and the first core "
                              "read pays to bring it back; a time without that read flatters SME")
        R["use"], R["cold_kb"] = bool(o.use), o.cold
        objs = [objs[0], objs[0]] + objs[1:] + [hobj] * (1 + bool(vs))          # with --vs, a copy of the hand code too: two fast sides need their own noise floor
        big = big_sizes(hinfo, hstart) if sizes and not o.pin else []
        fits = lambda n: all(_len(a, {s["name"]: max(s["hi"], n) for s in args if s["size"]}) * TYPES[a["type"]][1] <= 1 << 26 for a in args if a["buf"])
        big = [n for n in big if (any(a.get("deflt") for a in sizes) or lo <= n <= hi) and fits(n)]
        # driver
        s = crt.sym
        tv = {"tramp": s("mc_tramp"), "save": s("mc_save") }
        if host()["arch"] == "arm64":
            tv["adr16"] = ("adrp x16, _mc_save@PAGE\n  add x16, x16, _mc_save@PAGEOFF" if host()["os"] == "darwin"
                           else "adrp x16, mc_save\n  add x16, x16, :lo12:mc_save")
            tr = ARM_TRAMP % tv
        else:
            tr = X86_TRAMP % tv
        if host()["os"] == "linux":
            tr += '\n.section .note.GNU-stack,"",%progbits\n'
        with open(d + "/t.o", "wb") as f:
            f.write(assemble_object(tr, what="the ABI trampoline"))
        with open(d + "/d.c", "w") as f:
            f.write(crt.RT + gen(ret, args, impls, o, times + big + [b for _, b, _ in o.mix]))
        mac = host()["os"] == "darwin"

        def link(job):
            """One implementation at its own code offset -> "library|symbol"."""
            lay, i = job
            pad = random.Random(lay * 97 + i * 13 + o.seed).randrange(0, 256) * 16 if lay else 0
            ps, u = d + "/p%d_%d.s" % (lay, i), "mc_i%d_l%d" % (i, lay)
            with open(ps, "w") as f:
                f.write(".text\n.space %d\n" % pad + ("" if mac else '.section .note.GNU-stack,"",%progbits\n'))
            if mac:     # one private object each, all in one program: macOS scans every new binary (0.4 s a file)
                run_cc([cc] + crt.cc_flags() + ["-c", ps, "-o", ps + ".o"], "assembling padding")
                run_cc([need_tool("ld"), "-r", "-arch", host()["arch"], ps + ".o", objs[i], "-alias", hsym if impls[i] in (HCOPY, "hand") else vsym.get(i, s(o.sym)), s(u),
                        "-exported_symbol", s(u), "-o", d + "/%s.o" % u], "isolating " + impls[i])
                return "|" + u
            lib = d + "/%s.so" % u
            run_cc([cc, "-shared", ps, objs[i], "-o", lib, "-lm"], "linking " + impls[i])
            return lib + "|" + o.sym

        nlay = 0 if o.no_time else o.layouts
        with ThreadPoolExecutor(8) as ex:
            drv = ex.submit(run_cc, [cc] + crt.cc_flags() + ["-O2", "-w", "-c", d + "/d.c", "-o", d + "/d.o"], "building the driver")
            flat = list(ex.map(link, [(lay, i) for lay in range(nlay + 1) for i in range(len(objs))]))
            drv.result()
        if o.gen:
            run_cc([cc] + crt.cc_flags() + ["-O2", "-w", "-c", o.gen, "-o", d + "/gen.o"], "compiling --gen")
        if isinstance(o.use, str):
            run_cc([cc] + crt.cc_flags() + ["-O3", "-w", "-c", o.use, "-o", d + "/use.o"], "compiling --use")
        alll = [flat[k:k + len(objs)] for k in range(0, len(flat), len(objs))]
        run_cc([cc] + crt.cc_flags() + [d + "/d.o", d + "/t.o"] + ([d + "/gen.o"] if o.gen else []) + ([d + "/use.o"] if isinstance(o.use, str) else []) + ["-o", d + "/drv"] +
               ([d + "/%s.o" % x[1:] for x in flat] + ["-Wl,-export_dynamic"] if mac else ["-ldl", "-lm"]), "building the driver")
        L0 = alll.pop(0)
        os.environ["MC_DUMP"] = os.path.join(cache_dir(), "replay-" + o.sym)
        r = sh([d + "/drv", "fuzz", str(o.seed)] + L0 + [str(o.cases), ",".join(map(str, times + big)) if sizes else ""], timeout=600)
        ok = r.returncode == 0 and "OKFUZZ" in r.stdout
        F, ctx = ([], []) if ok else explain(r.stdout, hinfo, hstart)
        if ok:
            R["cases"], R["sample"] = int(r.stdout.split()[-1]), isf
        elif not F:
            F = [("harness", "driver exit %d: %s %s" % (r.returncode, r.stdout[-500:], r.stderr[-500:]))]
        if host()["arch"] == "arm64" and host()["os"] == "darwin":
            F += [("abi", "x18 used at +0x%x: %s (reserved by the OS, zeroed at any context switch)" % (a, t)) for a, t in x18_scan(hinfo["text"], hstart)[:3]]
        R.update(ok=not F, failures=[{"kind": k, "what": w} for k, w in F], context=ctx,
                 repro=repro(o.asm, o.sym, args, ctx) if F else None)
        if F and any(k in ("sig", "harness") for k, _ in F):
            R["setup_error"] = True
        if big and not F:
            R["big"] = big
        spec_change(R, o, hinfo["text"])
        if o.mutate and not F:
            mutate.run(o, R, d, hinfo, hstart, hsym, L0, [cc] + crt.cc_flags() + [d + "/d.o", d + "/t.o"] + ([d + "/gen.o"] if o.gen else []) + ([d + "/use.o"] if isinstance(o.use, str) else []) +
                       ([d + "/%s.o" % x[1:] for x in L0[:-1]] if mac else []), times + big if sizes else [], explain, host()["arch"] == "arm64" and enters_sme(hinfo["text"]))
        if isf and any(k == "result" for k, _ in F) and not o.tol:
            R["notes"].append("floats compare bit for bit. If the hand code reorders a reduction on purpose, pass --tol 1e-5")
        if cut:
            R["notes"].append("buffers grow faster than %s, so it ran over 0..64. For more: size %s=0..256" % (", ".join(cut), cut[0]))
        fixed = [a["name"] for a in args if a["type"][0] == "f" and a["lo"] is not None]
        if o.specials and fixed:
            R["notes"].append("--specials does not reach %s: a =LO..HI range wins" % ", ".join(fixed))
        if isf and not o.specials:
            R["notes"].append("floats fuzzed with finite values only; add --specials for NaN, inf, -0, denormals")
        R["timing"] = []
        if not F and not o.no_time:
            inout = any(a["buf"] and a["dir"] == "inout" for a in args)
            times = times[:-1] + tiny + [48] * auto + times[-1:]
            outs = {n: [] for n in times}
            for i, L in enumerate(alll):
                q = sh([d + "/drv", "time", str(o.seed + i)] + L + [",".join(map(str, times)), str(o.rounds), "20000"], timeout=900)
                if q.returncode:
                    die("timing run failed: " + q.stdout[-600:] + q.stderr[-300:], 1)
                for n, part in zip(times, re.split(r"(?m)^(?=TIME )", q.stdout)[1:]):
                    outs[n].append(part)
            for n in times:
                q = analyse(outs[n], impls, inout, vs)
                for v in q["impl"].values() if n < 0 else []:
                    v["min"] = v["median"]          # the fastest round of a mix had the easiest order
                if n in tiny or auto and n == 48:
                    R.setdefault("tiny" if n in tiny else "probe", []).append({"n": n, **q})
                    continue
                e = env_at(args, n, o.pin) if n >= 0 and sum(a["size"] for a in args) > 1 else None
                R["timing"].append({"n": n if sizes and n >= 0 else None, **({"sizes": e} if e else {}), **({"mix": o.dist} if n < 0 else {}), **q})
            if o.steps:
                R["steps"] = jumps(R["timing"])
            if not o.use:
                floor_of(R, args, hobj, hstart, o.ecore)
            history(R, o)
    T = sorted((t for t in R["timing"] if t["n"]), key=lambda t: t["n"])
    if len(T) > 1 and T[-1]["n"] >= 4 * T[0]["n"] and T[-1]["n"] >= 256:
        a, b = (t["impl"][rivals[0][0]]["min"] for t in (T[0], T[-1]))
        if b < 2 * max(a, 10):
            R["notes"].append("TIME DOES NOT GROW WITH n (%.0f cycles at %d, %.0f at %d): the loop leaves early on random data, so the big rows mean nothing "
                              "and the fuzz hardly saw a full pass. Give data that runs to the end: a range (in u8 s[n]=97..122) or --gen G.c" % (a, T[0]["n"], b, T[-1]["n"]))
    if host()["os"] == "darwin" and os.environ.get("MC_ARCH") == "x86_64":
        R["notes"].append("ran under Rosetta: correctness counts, timing does not")
    V = [v["verdict"] for t in R["timing"] if not (auto and t.get("mix")) for v in t["vs"].values()]
    mix, near = next((t for t in R["timing"] if t.get("mix")), None), next((t for t in R["timing"] if t["n"] and t["n"] <= 64), None)
    if auto and mix and near and mix["unit"] == "cycles":
        a, b = near["impl"]["hand"]["median"], mix["impl"]["hand"]["median"]
        if b > 1.6 * a + 4:
            w = mean_work(R["tiny"] + R["probe"] + R["timing"], lo)
            miss = (b - w) / MISS
            if miss >= 0.5:
                R["notes"].append("of the %.0f cycles of the size mix about %.0f are work; the rest is about %.1f branch misses per call (%d cycles each). Each loop whose count "
                                  "depends on n costs one: cut a ladder step, or use one masked or overlapping tail (references/layouts.md, examples/countge)" % (b, w, miss, MISS))
            else:
                R["notes"].append("the size mix costs %.0f cycles and nearly all of it is work, not branch misses: a tail that runs item by item. "
                                  "Use a masked or overlapping load (references/layouts.md, examples/countge)" % b)
    R["won"] = bool(V) and all(v == "WIN" for v in V)
    if o.json:
        print(json.dumps(R))
    elif o.md and R["ok"] and R["timing"]:
        markdown(R)
    else:
        show(R)
    if R.get("setup_error"):
        return 2
    return 1 if F or (o.must_win and not R["won"]) else 0


def big_sizes(h, start):
    """Sizes past the fuzzed 1024 next to constants in the code: a path for 3072 bytes and up needs cases of its own, odd tails included."""
    end = min([v for n, v in h["syms"].items() if v > start and n in h["globals"]] or [len(h["text"])])
    c = set()
    for _, _, t in disassemble(h["text"][start:end], host()["arch"]):
        m = re.match(r"(?:cmp|subs|mov)\b.*?#?(0x[0-9a-f]+|\d+)(, lsl #12)?(?:\s*(?://|;|#).*)?$", t)
        if m:
            v = int(m.group(1), 0) << (12 if m.group(2) else 0)
            if 1024 < v <= 1 << 20:
                c.add(v)
    return sorted({n for v in sorted(c)[:6] for n in (v - 1, v, v + 1, v + 29, 2 * v + 13)})


def spec_change(R, o, text):
    """A race that failed and now passes with another reference or looser limits: say so, a green line must not hide it."""
    def digest(p):
        with open(p, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()[:10]
    now = {"reference": digest(o.ref), "--sig": o.sig, "--tol": o.tol, "--atol": o.atol, "--gen": digest(o.gen) if o.gen else None, "--gen-exact": o.gen_exact,
           "--specials": o.specials, "--alias": "=".join(o.alias) or None, "--cases": o.cases, "--cflags": o.cflags, **o.asked}
    key, path = os.path.abspath(o.asm) + "\0" + o.sym, os.path.join(cache_dir(), "race-spec.json")
    try:
        with open(path) as f:
            H = json.load(f)
    except (OSError, ValueError):
        H = {}
    old, code = H.get(key), hashlib.sha256(text).hexdigest()[:10]
    if old and time.time() - old["time"] > 86400:
        old = None
    if not R["ok"]:
        if old or R.get("setup_error"):
            return
        H[key] = {"spec": now, "code": code, "time": time.time()}
    elif not old:
        return
    else:
        diff = [k + ("" if k in ("reference", "--gen") else ": %s -> %s" % (old["spec"].get(k), v)) for k, v in now.items() if v != old["spec"].get(k)]
        if diff:
            R["notes"].append("THE YARDSTICK CHANGED since this race failed: %s. %s Put the change and its reason in the report" % (
                "; ".join(diff), "The code is the same, so nothing in it was fixed." if code == old["code"] else "Run it once with the old one too."))
            return
        del H[key]
    for k in list(H)[:-300]:
        del H[k]
    tmp = "%s.%d" % (path, os.getpid())
    with open(tmp, "w") as f:
        json.dump(H, f)
    os.replace(tmp, path)


def enters_sme(text):
    """smstart, smstart sm or smstart za anywhere."""
    return any(int.from_bytes(text[i:i + 4], "little") & 0xfffff9ff == 0xd503417f for i in range(0, len(text) - 3, 4))


def markdown(R):
    print("`%s` on %s. %d fuzz cases equal to the reference, bounds and ABI clean.\n" % (R["sym"], R["chip"], R["cases"]))
    u = "cycles" if R["timing"][0]["unit"] == "cycles" else "ns"
    print("| size | hand, median %s | rival | rival, median %s | speed, 95%% interval | verdict |\n|---|---|---|---|---|---|" % (u, u))
    for t in R["timing"][:-1] + R.get("tiny", []) + R["timing"][-1:]:
        for n, v in t["vs"].items():
            print("| %s | %.1f | %s | %.1f | %.2fx [%.2f, %.2f] | %s |" % (name_of(t).replace("n=", ""), t["impl"]["hand"]["median"], n, t["impl"][n]["median"],
                                                                          1 / v["ratio"], 1 / v["hi"], 1 / v["lo"], v["verdict"].lower()))
    print("\nSpeed is measured in pairs inside each round, so it can differ from the quotient of the two medians.")


def step_sizes(h, start, lo, hi, step):
    """Sizes next to each place where a size ladder can change path."""
    end = min([v for n, v in h["syms"].items() if v > start and n in h["globals"]] or [len(h["text"])])
    edge = {2 ** k for k in range(3, 9)}
    for l in disassemble(h["text"][start:end], host()["arch"]):
        m = re.match(r"(?:cmp|subs?|adds?|ccmp)\b.*?#?(0x[0-9a-f]+|\d+)(?:, \w+)*$", l[2])
        if m and 2 <= int(m.group(1), 0) <= 512:
            edge.add(int(m.group(1), 0))
    v = {n for e in edge for n in (e - step, e, e + step) if lo <= n <= hi and not (n - lo) % step}
    if not v:
        die("--steps finds no size to time inside %d..%d" % (lo, hi))
    return sorted(v)


def jumps(T):
    """Neighbour sizes where the hand code gets slower by more than 2 cycles (0.5 ns) and 20%."""
    out, near = [], 2 * min([b["n"] - a["n"] for a, b in zip(T, T[1:])] or [1])
    for a, b in zip(T, T[1:]):
        x, y = a["impl"]["hand"]["median"], b["impl"]["hand"]["median"]
        if b["n"] - a["n"] <= near and y > x + (2 if b["unit"] == "cycles" else 0.5) and y > x * 1.2:
            out.append({"from": a["n"], "to": b["n"], "before": x, "after": y})
    return out


def history(R, o):
    """Best and last cycles of this kernel, per size, so that an edit shows its own effect."""
    from .cmd_insn import chip
    key = "\0".join([os.path.abspath(o.asm), o.sym, o.sig, str(o.serial) + ("use" * bool(o.use) + (os.path.abspath(o.use) if isinstance(o.use, str) else "")), str(o.ecore), chip(), o.gen or ""])
    path = os.path.join(cache_dir(), "race.json")
    try:
        with open(path) as f:
            H = json.load(f)
    except (OSError, ValueError):
        H = {}
    h = H.pop(key, {})
    for t in R["timing"]:
        if t["unit"] != "cycles":
            return
        k, now = t.get("mix") or str(t["n"]), t["impl"]["hand"]["median"]
        if k in h:
            t["last"], t["best"] = h[k]
        h[k] = [now, min(now, h[k][1]) if k in h else now]
    H[key] = h
    for k in list(H)[:-300]:
        del H[k]
    tmp = "%s.%d" % (path, os.getpid())
    with open(tmp, "w") as f:
        json.dump(H, f)
    os.replace(tmp, path)


def floor_of(R, args, hobj, hstart, ecore=False):
    """How near the port limit is the largest size? Only where one size counts the elements of the first buffer."""
    sizes, bufs, t = [a for a in args if a["size"]], [a for a in args if a.get("len")], next((t for t in reversed(R["timing"]) if t["n"]), None)
    if ecore:
        from .cmd_floor import own_chip
        ecore = own_chip("-e") or ("m4-e" if "M4" in R["chip"] else None)
        if not ecore:
            return
    if bufs:                                            # past L1 the cache is the limit, not the loop
        width = sum(int(a["type"][1:]) // 8 for a in bufs)
        t = next((x for x in reversed(R["timing"]) if (x["n"] or 0) >= 4096 and x["n"] * width <= (65536 if ecore else 131072)), t)
    if not t or t["unit"] != "cycles" or len(sizes) != 1 or not bufs or (t["n"] or 0) < 4096:
        return
    r = sh([sys.executable, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "mc"), "floor", hobj, "--json"] + (["--chip", ecore] if ecore else []))
    try:
        L = [l for l in json.loads(r.stdout)["loops"] if l.get("cycles_per_byte") and l["start"] >= hstart]
    except (ValueError, KeyError):
        return
    if L:
        got, env = t["impl"]["hand"]["min"], {sizes[0]["name"]: t["n"]}
        size = {r: _len(a, env) * TYPES[a["type"]][1] for a, r in zip(args, arg_regs(args)) if a["buf"]}
        if len(set(size.values())) > 1:             # cycles per byte of which buffer? the loop must step the argument register itself
            L = [l for l in L if l.get("per_byte_of") in size]
        size = [(l, size.get(l.get("per_byte_of"), next(iter(size.values())))) for l in L]
        ran = t["impl"]["hand"].get("instructions") or 1e30
        # a loop that needs more cycles or more instructions than the run took did not do this work
        L = [(l, b) for l, b in size if l["cycles_per_byte"] * b <= got * 1.05 and l["instructions"] * l["cycles_per_byte"] * b / l["floor"] <= ran * 1.05]
        if not L:
            return
        l, b = max(L, key=lambda x: x[0]["cycles_per_byte"] * x[1])
        R["floor"] = {"n": t["n"], "loop": l["start"] - hstart, "limit": l["bottleneck"], "cycles": round(l["cycles_per_byte"] * b, 1),
                      "measured_over_floor": round(got / (l["cycles_per_byte"] * b), 2)}


MISS = 16           # cycles per mispredicted branch, M4 P core (references/apple-silicon-tuning.md)


def mean_work(T, lo):
    """Mean cycles of sizes lo..63 when each size is predicted: straight lines between the fixed sizes."""
    P, c = sorted((t["n"], t["impl"]["hand"]["median"]) for t in T if t["n"]), 0
    for n in range(lo, 64):
        a, b = next(((a, b) for a, b in zip(P, P[1:]) if n <= b[0]), P[-2:])
        c += a[1] + max(n - a[0], 0) * (b[1] - a[1]) / (b[0] - a[0])
    return c / (64 - lo)


def crossing(R):
    """', even or better from n=4' when the losses stop at one size and stay away."""
    T = sorted(R["tiny"] + [t for t in R["timing"] if t["n"]], key=lambda t: t["n"])
    bad = [any(v["verdict"] == "LOSS" for v in t["vs"].values()) for t in T]
    last = max(i for i, x in enumerate(bad) if x)
    return "; even or better from n=%d up" % T[last + 1]["n"] if last + 1 < len(T) else ""


def name_of(t):
    return "mix" if t.get("mix") else " ".join("%s=%d" % kv for kv in t["sizes"].items()) if t.get("sizes") else "per call" if t["n"] is None else "n=%d" % t["n"]


def show_steps(R):
    """One line per size."""
    T = R["timing"]
    riv = list(T[0]["vs"])
    print("  %6s %9s %s" % ("n", "hand", " ".join("%22s" % r for r in riv)) + "   cycles, median" * (T[0]["unit"] == "cycles"))
    for t in T:
        j = next((j for j in R["steps"] if j["to"] == t["n"]), None)
        print("  %6d %9.1f %s%s" % (t["n"], t["impl"]["hand"]["median"], " ".join("%9.1f %-4s %.2fx" % (t["impl"][r]["median"], t["vs"][r]["verdict"], 1 / t["vs"][r]["ratio"]) + "  " for r in riv),
                                    "   <- STEP: +%.1f for %d more" % (j["after"] - j["before"], j["to"] - j["from"]) if j else ""))
    if R["steps"]:
        print("  next: a step means one size falls to a slower path. Cover it with overlapping loads (references/layouts.md, size ladder)")


def show(R):
    print("race %s  %s    [%s]" % (R["sym"], R["sig"], R["chip"]))
    if R["ok"]:
        print("  PASS  %d cases equal to the reference; bounds and ABI clean%s" % (R["cases"], ". Floats are a sample: prove the rounding by itself (layouts.md)" if R.get("sample") else ""))
    else:
        for f in R["failures"]:
            print("  FAIL  %-7s %s" % (f["kind"], f["what"]))
        for c in [c for c in R["context"] if not c.startswith("dump ")][:16]:
            print("        " + c[:300])
        if R.get("repro"):
            print("  watch it fail: " + R["repro"])
        print("  not timed: wrong code has no speed")
    if R.get("mutate"):
        mutate.show(R["mutate"])
    if "steps" in R:
        show_steps(R)
    for t in R["timing"] if "steps" not in R else []:
        u = "cyc" if t["unit"] == "cycles" else "ns"
        h = t["impl"]["hand"]
        if "too_small" in t:
            print("  %-9s no time: one call costs under 2%% of putting the inout buffer back (%.0f %s). Give a bigger n" % (name_of(t), t["restore_cost"], u))
            continue
        print("  %-9s hand %.1f %s (median %.1f%s)   noise floor %.1f%%%s" % (
            name_of(t), h["min"], u, h["median"],
            ", %.0f instr, %.1f per cycle" % (h["instructions"], h["instructions"] / max(h["min"], .01)) if "instructions" in h else "", 100 * t["noise_floor"],
            ", input restore %.1f subtracted" % t["restore_cost"] if "restore_cost" in t else ""))
        if "last" in t and abs(h["median"] / max(t["last"], .01) - 1) > t["noise_floor"]:
            print("            last run %.1f, best %.1f: this edit is %.2fx %s" % (t["last"], t["best"], max(h["median"], t["last"]) / max(min(h["median"], t["last"]), .01),
                                                                                  "faster" if h["median"] < t["last"] else "SLOWER"))
        if "cold" in t:
            c = dict(t["cold"])
            print("            first call after %d KB of other code and data: hand %.0f %s, %s   (+-%.0f)" % (
                R["cold_kb"], c.pop("hand"), u, ", ".join("%s %.0f" % kv for kv in c.items()), max(t["cold_noise"], 4)))
        for n, v in t["vs"].items():
            x = v["ratio"]
            say = {"WIN": "WIN  %.2fx faster" % (1 / x), "LOSS": "LOSS %.2fx slower" % x, "TIE": "TIE  no claim"}[v["verdict"]] + ("   (its noise %.1f%%)" % (100 * v["noise"]) if v["noise"] != t["noise_floor"] else "")
            print("            vs %-13s %9.1f %s   time ratio %.3f [%.3f, %.3f]  %s" % (n, t["impl"][n]["min"], u, x, v["lo"], v["hi"], say))
        two = ["%s %.0f to %.0f" % (n, v["min"], v["median"]) for n, v in t["impl"].items() if v["median"] > 1.2 * v["min"] and v["min"] > 8]
        if two:
            print("            two speeds (best to median): %s. The ratio compares run by run, not these bests" % ", ".join(two))
    if R["ok"] and R["timing"] and R.get("report") and "steps" not in R:
        say = []
        for t in R["timing"]:
            n, v = max(t["vs"].items(), key=lambda kv: kv[1]["ratio"])         # the strongest rival, not the easiest
            say.append("%s%s %.2fx [%.2f, %.2f]" % ("" if name_of(t) == "per call" else name_of(t) + " ", "tie with " + n if v["verdict"] == "TIE" else "vs " + n,
                                                    1 / v["ratio"], 1 / v["hi"], 1 / v["lo"]))
        say += ["n=%d %.2fx SLOWER" % (t["n"], max(v["ratio"] for v in t["vs"].values())) for t in R.get("tiny", []) if any(v["verdict"] == "LOSS" for v in t["vs"].values())]
        print("  report: %s on %s, %d fuzz cases; speed (95%% interval): %s" % (R["sym"], R["chip"], R["cases"], "; ".join(say)))
    if R.get("use") and R["timing"]:
        print("  use: every time includes one read of the result by the core, the same for all sides")
    if any(t.get("mix") for t in R["timing"]):
        print("  size mix: random sizes from %s, a new order each round, so branch misses are in it" % R["timing"][-1]["mix"])
    if R.get("tiny"):
        lost = [(t["n"],) + max(((v["ratio"], r) for r, v in t["vs"].items() if v["verdict"] == "LOSS"), default=(0, "")) for t in R["tiny"]]
        lost = ["n=%d %.2fx slower than %s" % x for x in lost if x[1]]
        print("  tiny: " + ("LOSS " + ", ".join(lost) + crossing(R) + ". Give the smallest sizes their own path, or say it in the report" if lost else
                            "no loss at n=" + ", ".join(str(t["n"]) for t in R["tiny"])))
    if R.get("floor"):
        f = R["floor"]
        print("  floor: n=%d runs at %.2fx the limit (%s) of the loop at +0x%x%s" % (f["n"], f["measured_over_floor"], f["limit"], f["loop"],
              ": done, only another layout or algorithm is faster" if f["measured_over_floor"] < 1.1 else ""))
    if R["ok"] and all(R.get("bytes", {}).values()):
        print("  size: " + ", ".join("%s %d bytes" % kv for kv in R["bytes"].items()))
    if any(v["verdict"] != "WIN" for t in R["timing"] for v in t["vs"].values()):
        print("  next: `mc floor` says if latency or width limits you. Small n loses on the tail, large n on the loop, n past L2 on memory.\n"
              "        `mc rival` shows the code you race. If both sit at the floor, only another layout can win.")
    for n in R["notes"]:
        print("  note: " + n)
