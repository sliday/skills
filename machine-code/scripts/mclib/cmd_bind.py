"""mc bind: the kernel is done, now call it from the language the program is written in."""
import argparse
import os
import re
import shutil
import sys
import tempfile
from . import crt
from .cmd_race import TYPES, _len, hand_object, parse_sig
from .common import die, find_tool, host, sh

HELP = "call the kernel from C, Swift, Rust, Zig, Go or Python: object, header, a small program for each, --run to prove them"

DOC = """Writes NAME.o, NAME.h, a dynamic library (Python) and one small program per language into DIR. Copy the declaration from it.
--run builds and runs each one on the same input; all must print the same bits.
Rust and Swift also get a wrapper that takes slices, reads the length from them and checks
lengths and scalar ranges of SIG (not the values inside an array).
It proves the declarations against each other, not SIG against the code: `mc race` does that, so use the same SIG. Default languages: those whose tool is installed."""

#        C type       Rust    Zig     Go C type    Go cast    ctypes
T = {"u8": ("UInt8", "u8", "uint8_t", "uint8", "c_uint8"), "i8": ("Int8", "i8", "int8_t", "int8", "c_int8"),
     "u16": ("UInt16", "u16", "uint16_t", "uint16", "c_uint16"), "i16": ("Int16", "i16", "int16_t", "int16", "c_int16"),
     "u32": ("UInt32", "u32", "uint32_t", "uint32", "c_uint32"), "i32": ("Int32", "i32", "int32_t", "int32", "c_int32"),
     "u64": ("UInt64", "u64", "uint64_t", "uint64", "c_uint64"), "i64": ("Int64", "i64", "int64_t", "int64", "c_int64"),
     "f32": ("Float", "f32", "float", "float32", "c_float"), "f64": ("Double", "f64", "double", "float64", "c_double"),
     "size": ("Int", "usize", "size_t", "int", "c_size_t")}
TOOL = {"c": "clang", "swift": "swiftc", "rust": "rustc", "zig": "zig", "go": "go", "python": "python3"}
WORDS = set("""as async await break case catch class const continue def defer del do else enum extern false final fn for func go guard if impl import in
 init inout interface internal is lambda let loop map match mod move mut nil not operator or package pass private protocol pub public raise range ref
 repeat return select self static struct super switch test throw trait true try type typedef union unsafe use var where while with yield len print
 auto char default double float goto int long register short signed sizeof unsigned void volatile bool r u v i q b bits lib std os math fmt main memcpy printf
 puts struct addressof CDLL POINTER and anyerror align append box chan comptime crate dyn errdefer error goto inline noalias null orelse panic pass resume
 suspend undefined uint64 uintptr union unreachable usize isize where abstract final override become""".split())


def plan(args):
    """One small call that the signature allows: sizes near 16, other scalars at their low bound or 1."""
    env = {}
    for a in args:
        if not a["buf"]:
            lo, hi = a["lo"], a["hi"]
            v = 16 if a["size"] else 1
            if lo is not None:
                v = min(max(v, lo), hi)
                if a["step"] > 1:
                    v = lo + (v - lo + a["step"] - 1) // a["step"] * a["step"]
                    v = v if v <= hi else lo
            env[a["name"]] = a["val"] = float(v) if a["type"][0] == "f" else int(v)
    for a in args:
        if "dep" in a:
            env[a["name"]] = a["val"] = _len({"len": a["dep"][0]}, env)
    for a in args:
        if a["buf"]:
            a["cnt"] = _len(a, env)
            lo, hi = (0, 127) if a["lo"] is None else (a["lo"], a["hi"])
            if a["type"][0] != "f":         # the race casts a bound to the type; here it must be a literal of the type
                w, s = 8 * TYPES[a["type"]][1], a["type"][0] == "i"
                least, most = -(1 << w - 1) if s else 0, (1 << w - s) - 1
                lo, hi = max(int(lo), least), min(int(hi), most)
                if lo > hi:
                    die("the range of %s does not fit %s" % (a["name"], a["type"]))
            a["fill"] = [min(lo + (i * 37 + 11) % 128, hi) if a["dir"] != "out" else 0 for i in range(a["cnt"])]
            if not a["cnt"]:
                a["cnt"], a["fill"] = 1, [0]


def derive(args):
    """{size name: buffer whose length is that size}, for a wrapper that takes slices. Empty when a wrapper cannot check the call."""
    own = {}
    for a in args:
        if a["buf"]:
            e = a["len"].strip()
            if a["align"] > 1 or not re.fullmatch(r"[\w\s+\-*/%()]+", e):
                return {}
            z = next((b for b in args if b["name"] == e and b["ctype"] == "size"), None)
            if z and e not in own and z["val"] == a["cnt"]:
                own[e] = a
    return own


def checks(args, own, count, cast):
    """One condition for each promise of the signature that can be tested before the call."""
    for a in args:
        if a["buf"] and own.get(a["len"].strip()) is not a:
            yield "%s >= %s" % (count % a["name"], re.sub(r"[A-Za-z_]\w*", lambda m: cast % m[0], a["len"]))
        elif not a["buf"] and a["lo"] is not None and not a.get("deflt") and not a.get("cut"):
            lit = float if a["type"][0] == "f" else int
            if a["lo"] != 0 or a["type"][0] != "u":
                yield "%s >= %s" % (a["name"], lit(a["lo"]))
            yield "%s <= %s" % (a["name"], lit(a["hi"]))
            if a["step"] > 1:
                yield "(%s - %s) %% %d == 0" % (a["name"], a["lo"], a["step"])
        elif not a["buf"] and a["size"] and a["type"][0] == "i":
            yield "%s >= 0" % a["name"]


def sources(name, ret, args, langs):
    own = derive(args)
    free = [a for a in args if a["name"] not in own]          # what a slice wrapper still asks for
    bits = {a["name"]: 8 * TYPES[a["type"]][1] for a in args}
    rb = 0 if ret in ("void", "ptr") else 8 * TYPES[ret][1]
    ty = lambda a: "size" if a["ctype"] == "size" else a["type"]
    bufs, outs = [a for a in args if a["buf"]], [a for a in args if a["buf"] and a["dir"] != "in"]
    fl = lambda t: t[0] == "f"
    lst = lambda a: ", ".join(map(str, a["fill"]))
    S = {}
    cp = ", ".join(("const " if a["dir"] == "in" else "") + T[ty(a)][2] + (" *" if a["buf"] else " ") + a["name"] for a in args) or "void"
    cret = {"void": "void ", "ptr": "const void *"}.get(ret) or T[ret][2] + " "
    note = "".join(" *   %s: %s, %s elements%s%s\n" % (a["name"], {"in": "read", "out": "written", "inout": "read and written"}[a["dir"]], a["len"],
                   "" if a["lo"] is None else ", values %s to %s" % (a["lo"], a["hi"]), ", %d-byte aligned" % a["align"] if a["align"] > 1 else "")
                   if a["buf"] else " *   %s: %s to %s%s\n" % (a["name"], a["lo"], a["hi"], ", multiple of %d from there" % a["step"] if a["step"] > 1 else "")
                   if a["lo"] is not None and not a.get("deflt") and not a.get("cut") else "" for a in args)
    S[name + ".h"] = "#pragma once\n#include <stddef.h>\n#include <stdint.h>\n#ifdef __cplusplus\nextern \"C\" {\n#endif\n%s%s%s(%s);\n#ifdef __cplusplus\n}\n#endif\n" % (
        "/*\n" + note + " */\n" if note else "", cret, name, cp)

    def c():
        pr = lambda e, t, b: "{ %s v = %s; uint64_t u = 0; memcpy(&u, &v, sizeof v); printf(\"%%llx \", (unsigned long long)u); }" % (T[t][2], e)
        b = ["  %s%s %s[] = {%s};" % ("_Alignas(%d) " % a["align"] if a["align"] > 1 else "", T[a["type"]][2], a["name"], lst(a)) for a in bufs]
        call = "%s(%s)" % (name, ", ".join(a["name"] if a["buf"] else str(a["val"]) for a in args))
        b.append("  " + ("%s;" % call if ret == "void" else "%sr = %s;" % (cret, call)))
        if rb:
            b.append("  " + pr("r", ret, rb))
        if ret == "ptr":
            b.append('  printf("%%llx ", r ? (unsigned long long)((const char *)r - (const char *)%s) : ~0ull);' % bufs[0]["name"])
        b += ["  for (int i = 0; i < %d; i++) %s" % (a["cnt"], pr(a["name"] + "[i]", a["type"], 0)) for a in outs]
        return "#include <stdio.h>\n#include <string.h>\n#include \"%s.h\"\nint main(void) {\n%s\n  puts(\"\");\n}\n" % (name, "\n".join(b))

    def swift():
        un = lambda e, t, b: ("UInt64(%s.bitPattern)" if fl(t) else "UInt64(UInt%d(truncatingIfNeeded: %%s))" % b) % e
        b = ["%s %s: [%s] = [%s]" % ("let" if a["dir"] == "in" else "var", a["name"], T[a["type"]][0], lst(a)) for a in bufs] + ["var bits: [UInt64] = []"]
        call = "%s(%s)" % (name, ", ".join(("" if a["dir"] == "in" else "&") + a["name"] if a["buf"] else str(a["val"]) for a in args))
        if ret == "ptr":        # an array argument lives only during its call: take the address for the whole block
            b0 = bufs[0]
            call = "%s(%s)" % (name, ", ".join("q.baseAddress!" if a is b0 else ("" if a["dir"] == "in" else "&") + a["name"] if a["buf"] else str(a["val"]) for a in args))
            b.append("%s.with%sBufferPointer { q in\n  let r = %s\n  bits.append(r == nil ? ~0 : UInt64(r! - UnsafeRawPointer(q.baseAddress!)))\n}" % (
                b0["name"], "Unsafe" if b0["dir"] == "in" else "UnsafeMutable", call))
        else:
            w = []
            if own:
                w = ["/// %s for arrays: lengths come from the arrays, a broken promise of the signature traps." % name,
                     "func %s(%s)%s {" % (name, ", ".join("_ %s: %s" % (a["name"], ("" if a["dir"] == "in" else "inout ") + "[%s]" % T[a["type"]][0] if a["buf"] else T[ty(a)][0]) for a in free),
                                          "" if ret == "void" else " -> " + T[ret][0])]
                w += ["    let %s = %s.count" % (z, a["name"]) for z, a in own.items()] + ["    precondition(%s)" % c for c in checks(args, own, "%s.count", "Int(%s)")]
                w += ["    return %s(%s)" % (name, ", ".join(("" if not a["buf"] or a["dir"] == "in" else "&") + a["name"] for a in args)), "}", ""]
                call = "%s(%s)" % (name, ", ".join(("" if a["dir"] == "in" else "&") + a["name"] if a["buf"] else str(a["val"]) for a in free))
            b = w + b + [call if ret == "void" else "let r = " + call]
        if rb:
            b.append("bits.append(%s)" % un("r", ret, rb))
        b += ["bits += %s.map { %s }" % (a["name"], un("$0", a["type"], bits[a["name"]])) for a in outs]
        return "// %s.h holds the declaration; an app target puts it in its bridging header or a module map\n%s\nprint(bits.map { String($0, radix: 16) }.joined(separator: \" \"))\n" % (name, "\n".join(b))

    def rust():
        un = lambda e, t, b: ("%s.to_bits() as u64" if fl(t) else "%%s as u%d as u64" % b) % e
        p = ", ".join("%s: %s%s" % (a["name"], "" if not a["buf"] else "*const " if a["dir"] == "in" else "*mut ", T[ty(a)][1]) for a in args)
        rt = "" if ret == "void" else " -> " + ("*const u8" if ret == "ptr" else T[ret][1])
        b = ["    let %s%s: [%s; %d] = [%s];" % ("" if a["dir"] == "in" else "mut ", a["name"], T[a["type"]][1], a["cnt"],
             ", ".join(map(str, map(float, a["fill"]) if fl(a["type"]) else a["fill"]))) for a in bufs]
        call = "unsafe { %s(%s) }" % (name, ", ".join(a["name"] + (".as_ptr()" if a["dir"] == "in" else ".as_mut_ptr()") if a["buf"] else str(a["val"]) for a in args))
        w = ""
        if own and ret != "ptr":
            w = "/// `%s` for slices: lengths come from the slices, a broken promise of the signature panics.\npub fn %s_checked(%s)%s {\n" % (
                name, name, ", ".join("%s: %s" % (a["name"], ("&" if a["dir"] == "in" else "&mut ") + "[%s]" % T[a["type"]][1] if a["buf"] else T[ty(a)][1]) for a in free), rt)
            w += "".join("    let %s = %s.len();\n" % (z, a["name"]) for z, a in own.items()) + "".join("    assert!(%s);\n" % c for c in checks(args, own, "%s.len() as i128", "(%s as i128)"))
            w += "    unsafe { %s(%s) }\n}\n\n" % (name, ", ".join(a["name"] + (".as_ptr()" if a["dir"] == "in" else ".as_mut_ptr()") if a["buf"] else a["name"] for a in args))
            call = "%s_checked(%s)" % (name, ", ".join(("&" if a["dir"] == "in" else "&mut ") + a["name"] if a["buf"] else str(a["val"]) for a in free))
        b += ["    let mut bits: Vec<u64> = Vec::new();", "    " + (call + ";" if ret == "void" else "let r = %s;" % call)]
        if rb:
            b.append("    bits.push(%s);" % un("r", ret, rb))
        if ret == "ptr":
            b.append("    bits.push(if r.is_null() { !0 } else { r as u64 - %s.as_ptr() as u64 });" % bufs[0]["name"])
        b += ["    bits.extend(%s.iter().map(|&v| %s));" % (a["name"], un("v", a["type"], bits[a["name"]])) for a in outs]
        return "unsafe extern \"C\" {\n    fn %s(%s)%s;\n}\n\n%sfn main() {\n%s\n    println!(\"{}\", bits.iter().map(|b| format!(\"{b:x}\")).collect::<Vec<_>>().join(\" \"));\n}\n" % (name, p, rt, w, "\n".join(b))

    def zig():
        un = lambda e, b: "@as(u%d, @bitCast(%s))" % (b, e)
        p = ", ".join("%s: %s%s" % (a["name"], "" if not a["buf"] else "[*]const " if a["dir"] == "in" else "[*]", T[ty(a)][1]) for a in args)
        rt = {"void": "void", "ptr": "?*const u8"}.get(ret) or T[ret][1]
        b = ["    %s %s = [_]%s{ %s };" % ("const" if a["dir"] == "in" else "var", a["name"], T[a["type"]][1], lst(a)) for a in bufs]
        call = "%s(%s)" % (name, ", ".join("&" + a["name"] if a["buf"] else str(a["val"]) for a in args))
        b.append("    " + (call + ";" if ret == "void" else "const r = %s;" % call))
        if rb:
            b.append('    std.debug.print("{x} ", .{%s});' % un("r", rb))
        if ret == "ptr":
            b.append('    std.debug.print("{x} ", .{if (r) |q| @as(u64, @intFromPtr(q) - @intFromPtr(&%s)) else ~@as(u64, 0)});' % bufs[0]["name"])
        b += ['    for (%s) |v| std.debug.print("{x} ", .{%s});' % (a["name"], un("v", bits[a["name"]])) for a in outs]
        return "const std = @import(\"std\");\nextern fn %s(%s) %s;\n\npub fn main() void {\n%s\n    std.debug.print(\"\\n\", .{});\n}\n" % (name, p, rt, "\n".join(b))

    def go():
        un = lambda e, t, b: ("uint64(math.Float%dbits(%%s(%%s)))" % b % (T[t][3], e)) if fl(t) else "uint64(uint%d(%s))" % (b, e)
        b = ["\t%s := []%s{%s}" % (a["name"], T[a["type"]][3], lst(a)) for a in bufs]
        call = "C.%s(%s)" % (name, ", ".join("(*C.%s)(&%s[0])" % (T[a["type"]][2], a["name"]) if a["buf"] else str(a["val"]) for a in args))
        b += ["\tvar bits []uint64", "\t" + (call if ret == "void" else "r := " + call)]
        if rb:
            b.append("\tbits = append(bits, %s)" % un("r", ret, rb))
        if ret == "ptr":
            b.append("\tif r == nil {\n\t\tbits = append(bits, ^uint64(0))\n\t} else {\n\t\tbits = append(bits, uint64(uintptr(r)-uintptr(unsafe.Pointer(&%s[0]))))\n\t}" % bufs[0]["name"])
        b += ["\tfor _, v := range %s {\n\t\tbits = append(bits, %s)\n\t}" % (a["name"], un("v", a["type"], bits[a["name"]])) for a in outs]
        body = "\n".join(b)
        imp = ["fmt"] + (["math"] if "math." in body else []) + (["unsafe"] if "unsafe." in body else [])
        return "package main\n\n// #cgo LDFLAGS: ${SRCDIR}/%s.o\n// #include \"%s.h\"\nimport \"C\"\n\nimport (\n%s\n)\n\nfunc main() {\n%s\n\tfor _, b := range bits {\n\t\tfmt.Printf(\"%%x \", b)\n\t}\n\tfmt.Println()\n}\n" % (
            name, name, "\n".join('\t"%s"' % i for i in imp), body)

    def python():
        at = ", ".join("POINTER(%s)" % T[a["type"]][4] if a["buf"] else T[ty(a)][4] for a in args)
        b = ["import os", "import struct", "from ctypes import *", "", 'lib = CDLL(os.path.join(os.path.dirname(os.path.abspath(__file__)), "%s"))' % dylib(name),
             "lib.%s.argtypes = [%s]" % (name, at), "lib.%s.restype = %s" % (name, {"void": "None", "ptr": "c_void_p"}.get(ret) or T[ret][4]), ""]
        b += ["%s = (%s * %d)(%s)" % (a["name"], T[a["type"]][4], a["cnt"], lst(a)) for a in bufs]
        b.append("r = lib.%s(%s)" % (name, ", ".join(a["name"] if a["buf"] else str(a["val"]) for a in args)))
        b.append("bits = []")
        F = {"u": {8: "B", 16: "H", 32: "I", 64: "Q"}}["u"]
        un = lambda e, t, w: 'struct.unpack("%s", struct.pack("%s", %s))[0]' % (F[w], {"f32": "f", "f64": "d"}[t], e) if fl(t) else "%s & %#x" % (e, (1 << w) - 1)
        if rb:
            b.append("bits.append(%s)" % un("r", ret, rb))
        if ret == "ptr":
            b.append("bits.append(2**64 - 1 if r is None else r - addressof(%s))" % bufs[0]["name"])
        b += ["bits += [%s for v in %s]" % (un("v", a["type"], bits[a["name"]]), a["name"]) for a in outs]
        return "\n".join(b) + "\nprint(*[\"%x\" % b for b in bits])\n"

    for l, f, w in (("c", c, "main.c"), ("swift", swift, "main.swift"), ("rust", rust, "main.rs"), ("zig", zig, "main.zig"), ("go", go, "main.go"), ("python", python, "main.py")):
        if l in langs:
            S[w] = f()
    return S


def dylib(name):
    return "lib%s.%s" % (name, "dylib" if host()["os"] == "darwin" else "so")


def builds(name):
    """Commands run inside DIR, as a person would type them."""
    return {"c": "clang -O2 main.c %s.o -o c.out && ./c.out" % name,
            "swift": "swiftc -O -import-objc-header %s.h main.swift %s.o -o swift.out && ./swift.out" % (name, name),
            "rust": "rustc -O -C link-arg=%s.o main.rs -o rust.out && ./rust.out" % name,
            "zig": "zig build-exe -O ReleaseFast main.zig %s.o -femit-bin=zig.out && ./zig.out" % name,
            "go": "go build -o go.out main.go && ./go.out",
            "python": "python3 main.py"}


def main(argv):
    p = argparse.ArgumentParser(prog="mc bind", description=HELP + "\n\n" + DOC, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", help=".s, .words, .bin or .o")
    p.add_argument("sig", help='as in mc race: "u64 (in u64 p[n], size n)"')
    p.add_argument("--sym", help="function name (default: the file name)")
    p.add_argument("--lang", help="comma list of " + ",".join(TOOL))
    p.add_argument("-d", metavar="DIR", help="default: NAME-bind")
    p.add_argument("--run", action="store_true", help="build and run each program; exit 1 unless all print the same")
    o = p.parse_args(argv)
    name = o.sym or os.path.splitext(os.path.basename(o.file))[0]
    if not re.fullmatch(r"[A-Za-z_]\w*", name):
        die("%r is no C name. Fix: --sym NAME" % name)
    langs = o.lang.split(",") if o.lang else [l for l, t in TOOL.items() if find_tool(t)]
    for l in langs:
        if l not in TOOL:
            die("no language %r. Known: %s" % (l, " ".join(TOOL)))
    ret, args = parse_sig(o.sig)
    sizes = set(re.findall(r"\bsize(?:_t)?\s+(\w+)", o.sig))
    for a in args:
        a["ctype"] = "size" if a["name"] in sizes and not a["buf"] else a["type"]
        if a["name"] in WORDS or a["name"] in TYPES or a["name"] == name:
            old, new = a["name"], a["name"] + "_"
            while any(b["name"] == new for b in args):
                new += "_"
            a["name"] = new
            for b in args:
                if b["buf"]:
                    b["len"] = re.sub(r"\b%s\b" % old, a["name"], b["len"])
    if ret == "ptr" and not any(a["buf"] for a in args):
        die("a ptr return needs a buffer it can point into")
    plan(args)
    d = o.d or name + "-bind"
    os.makedirs(d, exist_ok=True)
    with tempfile.TemporaryDirectory() as t:
        obj, _, _, want = hand_object(o.file, name, t)
        shutil.copy(obj, os.path.join(d, name + ".o"))
    S = sources(name, ret, args, langs)
    for f, txt in S.items():
        with open(os.path.join(d, f), "w") as h:
            h.write(txt)
    if "python" in langs:
        r = sh([crt.cc(), "-shared", "-o", dylib(name), name + ".o"], cwd=d)
        if r.returncode:
            die("the dynamic library does not link:\n" + r.stderr.strip()[:2000])
    al = [a for a in args if a["buf"] and a["align"] > 1]
    print("%s/: %s.o %s%s" % (d, name, " ".join(S), " " + dylib(name) if "python" in langs else ""))
    print("  " + [l for l in S[name + ".h"].splitlines() if l.endswith(");")][0])
    for a in al:
        print("  %s must be %d-byte aligned: only the C program here gives that, other languages need an aligned allocation" % (a["name"], a["align"]))
    B, seen, bad = builds(name), {}, 0
    for l in langs:
        if not o.run:
            print("  %-7s %s" % (l, B[l]))
            continue
        r = sh(B[l], cwd=d, timeout=300)
        out = " ".join(((r.stdout or "") + (r.stderr if l == "zig" and not r.returncode else "")).split())
        if r.returncode:
            bad += 1
            print("  %-7s FAIL  $ %s\n%s" % (l, B[l], (r.stderr or r.stdout).strip()[:1500]))
        else:
            seen.setdefault(out, []).append(l)
    if o.run:
        for out, ls in seen.items():
            print("  %-30s %s" % (" ".join(ls), out if len(out) < 100 else out[:97] + "..."))
        if len(seen) > 1 or bad:
            print("  DIFFERENT: the languages do not agree" if len(seen) > 1 else "  %d did not build or run" % bad, file=sys.stderr)
            return 1
        print("  PASS  %d languages, the same bits" % sum(map(len, seen.values())))
    return 0
