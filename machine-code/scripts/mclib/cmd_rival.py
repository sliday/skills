"""mc rival: the loop you have to beat. Compiles C at -O3 for this CPU and prints only the loops."""
import argparse
import collections
import json
import os
import re
import sys
import tempfile
from .common import cache_dir, die, disassemble, host, need_tool, read_object, sh

HELP = "show the loops clang -O3 makes from C: what your hand code must beat"
BR = re.compile(r"^(?:b|b\.\w+|bc\.\w+|cbn?z|tbn?z|j\w+|loop)\s")


def target(t):
    if not BR.match(t):
        return None
    m = re.search(r"(0x[0-9a-f]+)\s*(?:<.*>)?$", t)
    return int(m.group(1), 16) if m else None


def kind(t, arch):
    op, _, rest = t.partition(" ")
    if BR.match(t + " ") or op in ("ret", "bl", "blr", "br", "call", "jmp"):
        return "branch"
    if arch == "arm64":
        if re.match(r"(ld|prfm|prfum)", op):
            return "load"
        if re.match(r"(st[rpuln1-4]|stz|stg)", op):
            return "store"
        if re.search(r"\b[vz]\d+\.|\bza\b|\b[qdsh]\d+\b", rest):
            return "simd/fp"
        return "int"
    if "xmm" in rest or "ymm" in rest or "zmm" in rest:
        return "simd/fp"
    return "memory" if "[" in rest and op != "lea" else "int"


def loops(rows):
    """Innermost loops as lists of row indexes. A backward branch is a loop only if its target can reach it."""
    at = {a: i for i, (a, _, _) in enumerate(rows)}
    n = len(rows)
    succ, pred = [[] for _ in rows], [[] for _ in rows]
    for i, (_, _, t) in enumerate(rows):
        d, op = target(t), t.split(" ")[0]
        nxt = [] if op in ("b", "jmp", "ret", "br", "brk", "ud2", "hlt") else [i + 1]
        succ[i] = [k for k in nxt + ([at[d]] if d in at else []) if k < n]
        for k in succ[i]:
            pred[k].append(i)

    def walk(start, edges, stop):
        seen, todo = {start}, [start]
        while todo:
            x = todo.pop()
            for k in edges[x] if x != stop else []:
                if k not in seen:
                    seen.add(k)
                    todo.append(k)
        return seen

    body = {}
    for i in range(n):
        for h in succ[i]:
            if h <= i:
                fwd = walk(h, succ, None)
                if i in fwd:
                    body.setdefault(h, set()).update(fwd & walk(i, pred, h))
    return [sorted(b) for h, b in sorted(body.items()) if not any(k != h and k in b and body[k] < b for k in body)]


def main(argv):
    p = argparse.ArgumentParser(prog="mc rival", description=HELP)
    p.add_argument("src", help=".c file")
    p.add_argument("--sym", help="only this function (C name)")
    p.add_argument("--all", action="store_true", help="print whole functions, not only the loops")
    p.add_argument("--cflags", default="", help="extra flags, with =: --cflags=\"-O2 -mcpu=apple-m1\" wins over the defaults")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    if not os.path.isfile(a.src):
        die("no such file: %s" % a.src)
    arch = host()["arch"]
    cc = need_tool("clang", "cc")
    with tempfile.TemporaryDirectory(dir=cache_dir()) as d:
        o = os.path.join(d, "r.o")
        cpu = "-mcpu=native" if arch == "arm64" else "-march=native"
        r = sh([cc, "-O3", cpu, "-arch", arch, "-c", a.src, "-o", o] + a.cflags.split() if host()["os"] == "darwin"
               else [cc, "-O3", cpu, "-c", a.src, "-o", o] + a.cflags.split())
        if r.returncode:
            die("the C does not compile:\n" + r.stderr.strip())
        with open(o, "rb") as f:
            obj = read_object(f.read())
        floor = {}
        if arch == "arm64":
            r = sh([sys.executable, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "mc"), "floor", o, "--json"])
            try:
                floor = {l["start"]: l for l in json.loads(r.stdout)["loops"]}
            except (ValueError, KeyError):
                pass                                # no loops, or no table: the listing is still worth printing
    pre = "_" if host()["os"] == "darwin" else ""
    syms = sorted((v, n[len(pre):]) for n, v in obj["syms"].items() if n.startswith(pre) and not n.startswith("ltmp"))
    if not syms:
        die("no functions in %s (all static?)" % a.src)
    if a.sym and a.sym not in [n for _, n in syms]:
        die("no function %s in %s. It has: %s" % (a.sym, a.src, " ".join(n for _, n in syms)))
    rows = disassemble(obj["text"], arch)
    out = []
    for i, (start, name) in enumerate(syms):
        end = min([v for v, _ in syms if v > start] or [len(obj["text"])])
        if a.sym and name != a.sym:
            continue
        fn = [x for x in rows if start <= x[0] < end]
        ls = []
        for idx in loops(fn):
            body = [fn[i] for i in idx]
            ls.append({"gaps": [k for k in range(1, len(idx)) if idx[k] != idx[k - 1] + 1], "at": body[0][0] - start, "floor": {k: floor[body[0][0]].get(k) for k in ("floor", "bottleneck", "cycles_per_byte", "per_byte_of")} if body[0][0] in floor else None, "insns": len(body),
                       "mix": dict(collections.Counter(kind(t, arch) for _, _, t in body)), "asm": [t for _, _, t in body]})
        out.append({"sym": name, "insns": len(fn), "bytes": end - start, "loops": ls, "asm": [t for _, _, t in fn] if a.all or not ls else []})
    if a.json:
        print(json.dumps(out))
        return 0
    for f in out:
        n = len(f["loops"])
        print("%s: %d instructions, %d bytes, %s" % (f["sym"], f["insns"], f["bytes"],
              "no loop" if not n else "%d innermost loop%s" % (n, "s" if n > 1 else "")))
        for l in ([] if a.all else f["loops"]):
            print("\n  loop at +0x%x: %d instructions (%s)" % (l["at"], l["insns"], ", ".join("%d %s" % (v, k) for k, v in l["mix"].items())))
            if l["floor"]:
                f1 = l["floor"]
                print("  floor %.2f cycles per pass%s, limit: %s" % (f1["floor"], ", %.3f per byte of %s" % (f1["cycles_per_byte"], f1["per_byte_of"])
                                                                      if f1["cycles_per_byte"] else "", f1["bottleneck"]))
            for k, t in enumerate(l["asm"]):
                print(("    ...\n" if k in l["gaps"] else "") + "    " + t)
        if len(f["asm"]) > 64 and not a.all:
            print("  straight-line code; --all prints it")
            continue
        for t in f["asm"]:
            print("    " + t)
        if arch == "arm64" and not n and 3 < f["insns"] <= 9 and not any(re.match(r"(ld|st|b)", t) for t in f["asm"]):
            print("  integer only and short: `mc super \"EXPR\" --args \"TYPE x=LO..HI\"` searches for fewer, with your input range")
    return 0
