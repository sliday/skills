#!/bin/sh
# Lane C: every word in references/encoding-*.md is checked three ways:
# recipe (base + fields) == word == what clang's assembler produces. No args. Exit 0 ok, 1 failed, 2 no tool.
here=$(cd "$(dirname "$0")" && pwd)
exec python3 -I - "$here/../references" <<'PY'
import os, re, struct, subprocess, sys, tempfile, shutil, glob, platform

REF = sys.argv[1] if len(sys.argv) > 1 else "."
TMP = tempfile.mkdtemp(prefix="mc-c-")
A64F = ["-march=armv8.7-a+sme+crypto+sha3+i8mm+crc+lse+dotprod+fp16",
        "-march=armv8.5-a+crypto+dotprod+fp16"]
X86F = ["-mavx512f", "-mavx2", "-mfma", "-mbmi", "-mbmi2", "-mlzcnt", "-mpopcnt"]

def tool(*names):
    dirs = ["/opt/homebrew/opt/llvm/bin", "/usr/local/opt/llvm/bin"] + sorted(glob.glob("/usr/lib/llvm*/bin"), reverse=True)
    for n in names:
        p = shutil.which(n)
        if p: return p
        for d in dirs:
            if os.access(d + "/" + n, os.X_OK): return d + "/" + n
    return None
CLANG = tool("clang")
OBJDUMP = tool("llvm-objdump") or ("/Library/Developer/CommandLineTools/usr/bin/objdump"
          if os.path.exists("/Library/Developer/CommandLineTools/usr/bin/objdump") else None)

def sections(path):
    b = open(path, "rb").read()
    off = struct.unpack_from("<Q", b, 40)[0]; n, si = struct.unpack_from("<HH", b, 60)
    hs = [struct.unpack_from("<IIQQQQIIQQ", b, off + 64*i) for i in range(n)]
    st = hs[si][4]; out = {}
    for h in hs:
        e = b.index(b"\0", st + h[0]); out[b[st + h[0]:e].decode()] = b[h[4]:h[4] + h[5]] if h[1] != 8 else b""
    return out

def clang_o(src, arch, flags):
    s, o = TMP + "/t.s", TMP + "/t.o"
    open(s, "w").write(src)
    r = subprocess.run([CLANG, "-target", {"a64": "aarch64-linux-gnu", "x86": "x86_64-linux-gnu"}[arch],
                        "-c", s, "-o", o] + flags, capture_output=True, text=True)
    return (sections(o) if r.returncode == 0 else None), r.stderr

def asm_many(texts, arch):
    """text -> bytes, or None if the assembler rejects it. One section each, so lengths are exact."""
    texts = list(dict.fromkeys(texts)); res = {}
    head = "" if arch == "a64" else ".intel_syntax noprefix\n"
    fl = A64F if arch == "a64" else None
    while True:
        live = [t for t in texts if t not in res]
        src = head; line = {}
        for i, t in enumerate(live):
            a = re.sub(r"(^|\s)\.([+-]\d+)", r"\1#\2", t) if arch == "a64" else t
            src += '.section .t%d,"ax"\n' % i
            if arch == "x86" and re.search(r" \.[+-]\d", t): a = ".att_syntax\n%s\n.intel_syntax noprefix" % t
            src += a + "\n"; line[src.count("\n")] = t
        sec, err = clang_o(src, arch, fl[:1] if fl else X86F)
        if sec is not None:
            for i, t in enumerate(live):
                res[t] = None if ".rela.t%d" % i in sec else sec[".t%d" % i]
            return res
        bad = {line[int(m)] for m in re.findall(r"t\.s:(\d+):\d+: error", err) if int(m) in line}
        if not bad:
            if fl and len(fl) > 1: fl = fl[1:]; continue
            sys.exit("clang failed: " + err[:500])
        for t in bad: res[t] = None

def disasm(chunks, arch):
    """bytes list -> text list ('UNALLOCATED' when undefined); None without llvm-objdump."""
    if not OBJDUMP: return None
    raw = lambda c: ".inst 0x" + c[::-1].hex() if arch == "a64" else ".byte " + ",".join(map(str, c))
    src = "".join('.section .t%d,"ax"\n%s\n' % (i, raw(c)) for i, c in enumerate(chunks))
    clang_o(src, arch, [])
    fl = ["--mattr=+all"] if arch == "a64" else ["--x86-asm-syntax=intel"]
    r = subprocess.run([OBJDUMP, "-d", "--no-show-raw-insn"] + fl + [TMP + "/t.o"], capture_output=True, text=True)
    out = {}; cur = None
    for l in r.stdout.splitlines():
        m = re.match(r"Disassembly of section \.t(\d+):", l)
        if m: cur = int(m.group(1)); out[cur] = []; continue
        m = re.match(r"\s*([0-9a-f]+):\s*(.*)", l)
        if m and cur is not None and not l.endswith(">:"): out[cur].append(m.group(2))
    return ["UNALLOCATED" if "unknown" in " ".join(out.get(i, ["unknown"])) else " / ".join(out[i]) for i in range(len(chunks))]

def norm(t):
    t = re.sub(r"\s*(//|<|#\s).*$", "", t.replace("\t", " ").lower())
    t = re.sub(r"0x[0-9a-f]+", lambda m: str(int(m.group(0), 16)), t)
    return re.sub(r"\s+", "", t)

num = lambda s: int(s, 0)

def blocks(md):
    """-> (kind, line number, body line)"""
    k = None
    for n, l in enumerate(md.splitlines(), 1):
        if l.startswith("```"): k = None if k is not None else l[3:].strip(); continue
        if k and l.strip(): yield k, n, l.rstrip()

def layout(s):
    _, name, base, *fs = s.split(); d = {}
    for f in fs:
        m = re.fullmatch(r"(\w+)\[(\d+)(?::(\d+))?\]", f); hi = int(m[2]); lo = int(m[3] or hi); d[m[1]] = (hi, lo)
    return name, int(base, 16), d

def put(lay, vals):
    _, w, fs = lay
    for k, v in vals.items():
        hi, lo = fs[k]; wd = hi - lo + 1
        assert -(1 << (wd - 1)) <= v < (1 << wd), "%s=%d does not fit" % (k, v)
        w |= (v & ((1 << wd) - 1)) << lo
    return w

def kv(s): return {a: num(b) for a, b in (x.split("=") for x in s.split())}

def build(recipe):
    out = b""
    i1 = lambda v: 1 - v
    for t in recipe.split():
        if re.fullmatch("[0-9A-F]{2}", t): out += bytes([int(t, 16)])
        elif re.fullmatch(r"[0-9A-F]{2}\+\d", t): out += bytes([int(t[:2], 16) + int(t[3])])
        elif t.startswith("REX"): out += bytes([0x40 | sum({"W": 8, "R": 4, "X": 2, "B": 1}[c] for c in t[4:])])
        elif re.fullmatch(r"[MS]\d\.\d\.\d", t): out += bytes([int(t[1]) << 6 | int(t[3]) << 3 | int(t[5])])
        elif re.fullmatch(r"[di]\d+=.*", t):
            n, v = t[1:].split("="); n = int(n); out += (num(v) & ((1 << n) - 1)).to_bytes(n // 8, "little")
        else:
            m = re.fullmatch(r"(VEX2|VEX3|EVEX)\((.*)\)", t); g = dict.fromkeys("R X B m W v L pp R2 V2 LL z b a".split(), 0)
            g.update({a: num(b) for a, b in (x.split("=") for x in m[2].split(",") if x)})
            nv = 15 - g["v"]
            if m[1] == "VEX2": out += bytes([0xC5, i1(g["R"]) << 7 | nv << 3 | g["L"] << 2 | g["pp"]])
            elif m[1] == "VEX3": out += bytes([0xC4, i1(g["R"]) << 7 | i1(g["X"]) << 6 | i1(g["B"]) << 5 | g["m"], g["W"] << 7 | nv << 3 | g["L"] << 2 | g["pp"]])
            else: out += bytes([0x62, i1(g["R"]) << 7 | i1(g["X"]) << 6 | i1(g["B"]) << 5 | i1(g["R2"]) << 4 | g["m"],
                                g["W"] << 7 | nv << 3 | 4 | g["pp"], g["z"] << 7 | g["LL"] << 5 | g["b"] << 4 | i1(g["V2"]) << 3 | g["a"]])
    return out

def check(md, arch):
    """-> list of (ok, label, detail). ok None = skipped."""
    want, dis, res, used, lay, lays = [], [], [], {}, None, {}
    le = lambda w: struct.pack("<I", w)
    for k, n, l in blocks(md):
        try:
            if k == "enc":
                if l[0] == "@":
                    lay = layout(l); used.setdefault(lay[0], set()); lays[lay[0]] = lay; seen = 0
                    for hi, lo in lay[2].values():
                        m = ((1 << (hi - lo + 1)) - 1) << lo
                        if m & (seen | lay[1]): res.append((False, "L%d %s" % (n, lay[0]), "field overlaps base or another field"))
                        seen |= m
                elif l[0] == "~":
                    t, fixed, ops = [x.strip() for x in l[1:].split(" ; ", 2)] if l.count(" ; ") >= 2 else [x.strip() for x in l[1:].split(";")]
                    names, lst = ops.split(":", 1); names = names.split(".")
                    for o in lst.split():
                        nm, v = o.rsplit("=", 1); vals = kv(fixed); vals.update(zip(names, map(num, v.split("."))))
                        used[lay[0]] |= {f for f, x in vals.items() if x}
                        want.append((n, t.replace("{op}", nm), le(put(lay, vals))))
                else:
                    for p in l.split(" | "):
                        w, t, f = [x.strip() for x in p.split(" ; ")]; vals = kv(f); used[lay[0]] |= {a for a, x in vals.items() if x}
                        if put(lay, vals) != int(w, 16): res.append((False, "L%d %s" % (n, t), "fields give %08x, text says %s" % (put(lay, vals), w)))
                        want.append((n, t, le(int(w, 16))))
            elif k == "words":
                for p in l.split(" | "):
                    w, t = [x.strip() for x in p.split(" ; ")]; want.append((n, t, le(int(w, 16))))
            elif k == "alias":
                for p in l.split(" | "): want.append((n,) + tuple(x.strip() for x in p.split(" = ")))
            elif k == "drill":
                t, r, w, wt = [x.strip() for x in l.split(" ; ")]; want.append((n, t, le(int(r, 16))))
                if r == w: res.append((False, "L%d" % n, "right == wrong"))
                if wt == "UNALLOCATED": dis.append((n, wt, le(int(w, 16))))
                else: want.append((n, wt, le(int(w, 16))))
            elif k in ("x86", "x86-alt"):
                w, t, r = [x.strip() for x in l.split(" ; ")]; b = bytes.fromhex(w)
                if build(r) != b: res.append((False, "L%d %s" % (n, t), "recipe gives %s, text says %s" % (build(r).hex(" "), w)))
                (want if k == "x86" else dis).append((n, t, b))
            elif k == "x86-drill":
                t, r, w, wt = [x.strip() for x in l.split(" ; ")]; want.append((n, t, bytes.fromhex(r))); dis.append((n, wt, bytes.fromhex(w)))
            elif k.endswith("run-sum"):
                a, t = [x.strip() for x in l.split(" ; ")]; at, h = a.split(" ", 1); b = bytes.fromhex(h)
                pos = used.setdefault("#pos", 0)
                if int(at, 16) != pos: res.append((False, "L%d" % n, "address %s should be %02x" % (at, pos)))
                used["#pos"] = pos + len(b); want.append((n, t, b[::-1] if arch == "a64" else b))
        except (ValueError, KeyError, AssertionError, TypeError) as e:
            res.append((False, "L%d" % n, "cannot parse or encode: %r: %s" % (e, l)))
    got = asm_many([x for w in want for x in w[1:] if isinstance(x, str)], arch)
    fmt = lambda b: "rejected" if b is None else (b[::-1].hex() if arch == "a64" else b.hex(" "))
    for n, t, b in want:
        e = got[b] if isinstance(b, str) else b
        res.append((e is not None and got[t] == e, "L%d %s" % (n, t), "text %s, assembler %s" % (fmt(e), fmt(got[t]))))
    d = disasm([b for _, _, b in dis], arch) if dis else []
    for i, (n, t, b) in enumerate(dis):
        if d is None: res.append((None, "L%d %s" % (n, t), "no llvm-objdump")); continue
        x = d[i]; m = re.match(r"(j\w+)\s+0x([0-9a-f]+)", x)
        if m: v = int(m[2], 16); v -= (1 << 64) if v >> 63 else 0; x = "%s .%+d" % (m[1], v)
        ok = norm(x).replace("mvdq", "movq") == norm(t)
        res.append((ok, "L%d %s" % (n, t), "%s disassembles to %s" % (b.hex(" "), x)))
    for nm, la in lays.items():
        miss = set(la[2]) - used[nm]
        if miss: res.append((False, "@ " + nm, "no example sets %s" % sorted(miss)))
    return res

def pyblock(md, name):
    for b in re.findall(r"```python\n(.*?)```", md, re.S):
        if "def " + name in b: ns = {}; exec(b, ns); return ns[name]

def prose(a, s, x):
    """Numbers written in running text, read back out of the text. -> list of (ok, name, detail)"""
    res = []; W = lambda w: struct.pack("<I", w); KINDS = "python enc words alias drill run-sum x86 x86-alt x86-drill x86-run-sum".split()
    for md in (a, s, x):
        for k in re.findall(r"^```(\S+)", md, re.M):
            if k not in KINDS: res.append((False, "block kind " + k, "nothing checks it"))
    def grab(md, pat):
        m = re.search(pat, md, re.M); assert m, "text not found: " + pat; return m[1]
    def pairs(t, base=10): return [(n, int(v, base)) for ns, v in re.findall(r"([\w./-]+)=(\w+)", t) for n in ns.split("/")]
    def cmp(name, least, f, arch="a64"):
        try:
            rows = f(); g = asm_many([r[0] for r in rows], arch); bad = [r[0] for r in rows if g[r[0]] != r[1]]
            res.append((len(rows) >= least and not bad, "prose: %s (%d)" % (name, len(rows)), "; ".join(bad[:3])))
        except Exception as e: res.append((False, "prose: " + name, repr(e)))
    cmp("cond", 16, lambda: [("b.%s .+8" % n, W(0x54000040 | v)) for n, v in pairs(grab(a, r"^- `cond`: (.*?)\. Invert"))])
    cmp("option", 8, lambda: [("add x3, x5, %s7, %s" % ("x" if n[-1] == "x" else "w", n), W(0x8b2000a3 | 7 << 16 | v << 13)) for n, v in pairs(grab(a, r"^- `option`: (.*?)\. `lsl`"))])
    def bitfield():
        rows = []
        for names, form, r, i in re.findall(r"`([a-z/]+) (#s|#lsb,#w)`:[^=`]*immr=(\S+) imms=([^\s.]+)", grab(a, r"^(`lsl #s`.*)$")):
            for o in names.split("/"):
                opc = {"a": 0, "s": 0, "b": 1}.get(o[0], 2)
                for R, c in ((64, "x"), (32, "w")):
                    for v in ([dict(s=q) for q in range(R)] if form == "#s" else [dict(lsb=l, w=w) for l in range(0, R, 5) for w in range(1, R - l + 1, 3)]):
                        e = dict(v, R=R); arg = ", ".join("#%d" % q for q in v.values())
                        rows.append(("%s %s3, %s5, %s" % (o, c, c, arg), W(0x130000a3 | (R == 64) * 0x80400000 | opc << 29 | eval(r, e) << 16 | eval(i, e) << 10)))
        return rows
    cmp("bitfield aliases", 1000, bitfield)
    def masks():
        rows = []; rf = grab(a, r"\(no wrap\), r = (\S+?)\. ")
        for e, N, i in re.findall(r"^\| (\d+) \| ([01]) \| ([^|]+) \|$", a, re.M):
            e = int(e)
            for k in range(1, e):
                for p in range(e - k + 1):
                    v = sum(((1 << k) - 1) << p + q for q in range(0, 64, e))
                    rows.append(("and x0, x1, #%d" % v, W(0x92000020 | int(N) << 22 | eval(rf, dict(e=e, p=p)) << 16 | eval(i, dict(k=k)) << 10)))
        return rows
    cmp("logical immediate table", 2600, masks)
    def shifts():
        lf, rt = [grab(s, p).replace("2e", "2*e") for p in (r"left `immhb = ([^`]+)`", r"narrowing `immhb = ([^`]+)`")]; rows = []
        for v, n, e in (("16b", None, 8), ("8h", "8b", 8), ("4s", "4h", 16), ("2d", "2s", 32)):
            full = {"16b": 8, "8h": 16, "4s": 32, "2d": 64}[v]
            for q in range(full): rows.append(("shl v3.%s, v5.%s, #%d" % (v, v, q), W(0x4f0054a3 | eval(lf, dict(e=full, n=q)) << 16)))
            for q in range(1, full + 1): rows.append(("sshr v3.%s, v5.%s, #%d" % (v, v, q), W(0x4f0004a3 | eval(rt, dict(e=full, n=q)) << 16)))
            for q in range(e if n else 0): rows += [("shrn v3.%s, v5.%s, #%d" % (n, v, q + 1), W(0x0f0084a3 | eval(rt, dict(e=e, n=q + 1)) << 16)),
                                                   ("ushll v3.%s, v5.%s, #%d" % (v, n, q), W(0x2f00a4a3 | eval(lf, dict(e=e, n=q)) << 16))]
        return rows
    cmp("NEON shift immhb", 300, shifts)
    def copies():
        f5, f4 = grab(s, r"`imm5 = ([^`]+)`"), grab(s, r"`imm4 = (src_index[^`]+)`"); rows = []
        for z, c in enumerate("bhsd"):
            for i in range(16 >> z):
                for j in range(16 >> z): rows.append(("mov v3.%s[%d], v5.%s[%d]" % (c, i, c, j), W(0x6e0004a3 | eval(f5, dict(index=i, size=z)) << 16 | eval(f4, dict(src_index=j, size=z)) << 11)))
        return rows
    cmp("NEON copy imm5 imm4", 340, copies)
    def element():
        rows = [("fmla v3.8h, v5.8h, v%d.h[%d]" % (m, i), W(0x4f0010a3 | m << 16 | (i >> 2) << 11 | (i >> 1 & 1) << 21 | (i & 1) << 20)) for i in range(8) for m in (0, 15)]
        rows += [("fmla v3.2d, v5.2d, v%d.d[%d]" % (m, i), W(0x4fc010a3 | m << 16 | i << 11)) for i in range(2) for m in (0, 31)]
        return rows + [("fmla v3.8h, v5.8h, v16.h[0]", None)]
    cmp("by-element .h .d index", 21, element)
    def fimm(): return [("fmov d3, #" + n, W(0x1e601003 | int(v, 16) << 13)) for n, v in re.findall(r"(-?\d\.\d)=(0x\w\w)", s)]
    cmp("fmov constants", 5, fimm)
    def ldn():
        l = grab(s, r"^- ld1 multi opcode: (.*)$"); L = lambda o, n, v: ("%s {%s}, [x5]" % (o, ", ".join("v%d.16b" % (3 + q) for q in range(n))), W(0x4c4000a3 | v << 12))
        return [L("ld1", int(n), int(v)) for v, n in re.findall(r"(?<![\w])(\d+)=(\d)", l)] + [L("ld" + n, int(n), int(v)) for n, v in re.findall(r"ld(\d)=(\d)", l)]
    cmp("ld1..ld4 opcode", 7, ldn)
    def alu():
        l = grab(x, r"^ALU family, n = (.*?): "); rows = []
        for o, n in re.findall(r"([a-z]+) (\d)", l):
            n = int(n); m = 0xc1 | n << 3
            rows += [(o + t, bytes(b)) for t, b in ((" ecx, esi", [n*8+1, 0xf1]), (" ecx, dword ptr [rdi]", [n*8+3, 0x0f]), (" eax, 0x12345", [n*8+5, 0x45, 0x23, 1, 0]),
                     (" ecx, 5", [0x83, m, 5]), (" ecx, 0x12345", [0x81, m, 0x45, 0x23, 1, 0]), (" cl, dl", [n*8, 0xd1]), (" cl, 5", [0x80, m, 5]))]
        rows += [(o + " ecx, 5", bytes([0xc1, 0xc1 | int(n) << 3, 5])) for o, n in re.findall(r"([a-z]+) (\d)", grab(x, r"Shift family `/n`: (.*?)\. "))]
        return rows + [(o + " ecx" + (", 5" if o == "test" else ""), bytes([0xf7, 0xc1 | int(n) << 3] + ([5, 0, 0, 0] if o == "test" else []))) for o, n in re.findall(r"([a-z]+) (\d)", grab(x, r"F7 `/n`: (.*?)\.$"))]
    cmp("x86 ALU, shift, F7 families", 68, alu, "x86")
    cmp("x86 condition codes", 80, lambda: [r for c, v in pairs(grab(x, r"^Condition codes .*?: (o=.*?)\. Invert"), 16) for r in (("j%s .+16" % c, bytes([0x70 + v, 14])),
        ("j%s .+4096" % c, bytes([0x0f, 0x80 + v, 0xfa, 0x0f, 0, 0])), ("set%s cl" % c, bytes([0x0f, 0x90 + v, 0xc1])), ("cmov%s eax, ecx" % c, bytes([0x0f, 0x40 + v, 0xc1])))], "x86")
    try:
        ns = [bytes.fromhex(h) + bytes(4 if z else 0) for h, z in re.findall(r"`([0-9a-f ]+)`( \+ 4 zero bytes)?", grab(x, r"^Multi-byte nops[^:]*: (.*)$"))]
        d = disasm(ns, "x86"); good = [len(n) for n in ns] == list(range(1, 9)) and (d is None or all(re.match(r"nop\b[^/]*$", t) for t in d))
        res.append((None if good and d is None else good, "prose: x86 nops of 1 to 8 bytes", str(d)))
    except Exception as e: res.append((False, "prose: x86 nops", repr(e)))
    return res

fails = skips = 0
def report(ok, name, detail=""):
    global fails, skips
    skips += ok is None
    print("%s %s%s" % ("PASS" if ok else "SKIP" if ok is None else "FAIL", name, (": " + detail) if detail else ""))
    fails += ok is False

def bulk(lines):
    sec, err = clang_o(".text\n" + "\n".join(lines) + "\n", "a64", A64F[1:]); return sec and sec[".text"], err

def run_native(hexbytes, arch):
    mac = sys.platform == "darwin"; host = platform.machine().lower()
    tgt = {"a64": "arm64", "x86": "x86_64"}[arch]
    if not ((arch == "a64" and host in ("arm64", "aarch64")) or (arch == "x86" and (host in ("x86_64", "amd64") or mac))): return None, "host cannot run " + tgt
    sym = "_handsum" if mac else "handsum"
    open(TMP + "/h.s", "w").write(".text\n.globl %s\n.p2align 4\n%s:\n.byte %s\n" % (sym, sym, ",".join(map(str, hexbytes))))
    open(TMP + "/m.c", "w").write("""#include <stdint.h>
uint64_t handsum(const uint32_t*, uint64_t);
int main(void){ static uint32_t a[4096]; uint32_t s=1; for(int i=0;i<4096;i++){s=s*1664525u+1013904223u;a[i]=s;}
 for(int n=0;n<4096;n=n<40?n+1:n*2+1){uint64_t r=0;for(int i=0;i<n;i++)r+=a[i]; if(handsum(a,n)!=r)return 1;} return 0;}""")
    r = subprocess.run([CLANG] + (["-arch", tgt] if mac else []) + [TMP + "/h.s", TMP + "/m.c", "-o", TMP + "/m"], capture_output=True, text=True)
    if r.returncode: return (None if arch == "x86" and mac else False), "build failed: " + r.stderr[:200]
    try: r = subprocess.run([TMP + "/m"], timeout=20)
    except OSError as e: return None, str(e)
    return r.returncode == 0, "exit %d" % r.returncode

def main():
    if not CLANG: print("FAIL no clang: install clang (it only checks, it does not author)"); return 2
    files = [("encoding-aarch64.md", "a64"), ("encoding-aarch64-simd.md", "a64"), ("encoding-x86_64.md", "x86")]
    mds = {f: open(os.path.join(REF, f), encoding="utf-8").read() for f, _ in files}
    for f, arch in files:
        r = check(mds[f], arch)
        for ok, n, d in r:
            if ok is not True: report(ok, f + " " + n, d)
        good = sum(x[0] is True for x in r)
        report(all(x[0] is not False for x in r) and good > 50, "%s: %d of %d checks agree with the assembler" % (f, good, len(r)))
        report(len(mds[f].splitlines()) < 300, "%s is under 300 lines" % f)
    a = mds["encoding-aarch64.md"]; s = mds["encoding-aarch64-simd.md"]; x = mds["encoding-x86_64.md"]

    for ok, n, d in prose(a, s, x): report(ok, n, "" if ok else d)

    # field widths: the largest values must fit the documented field and match
    lays = {}
    for md in (a, s):
        for k, _, l in blocks(md):
            if k == "enc" and l[0] == "@": lays.setdefault(layout(l)[0], layout(l))
    ext = """addsub-imm: add x30, x29, #4095 ; sf=1 imm12=4095 Rn=29 Rd=30
addsub-shifted: add x28, x29, x30, asr #63 ; sf=1 shift=2 imm6=63 Rm=30 Rn=29 Rd=28
addsub-ext: add x28, x29, w30, sxtw #4 ; sf=1 option=6 imm3=4 Rm=30 Rn=29 Rd=28
movewide: movk x30, #65535, lsl #48 ; sf=1 opc=3 hw=3 imm16=65535 Rd=30
bitfield: ubfm x30, x29, #63, #62 ; sf=1 opc=2 N=1 immr=63 imms=62 Rn=29 Rd=30
madd: madd x28, x29, x30, x27 ; sf=1 Rm=30 Ra=27 Rn=29 Rd=28
ccmp-reg: ccmp x29, x30, #15, le ; sf=1 op=1 Rm=30 cond=13 Rn=29 nzcv=15
ccmp-imm: ccmp x29, #31, #15, le ; sf=1 op=1 imm5=31 cond=13 Rn=29 nzcv=15
b: b .+134217724 ; imm26=33554431
b: b .-134217728 ; imm26=-33554432
b.cond: b.le .+1048572 ; imm19=262143 cond=13
cbz: cbz x30, .-1048576 ; sf=1 imm19=-262144 Rt=30
tbz: tbz x30, #63, .+32764 ; b5=1 b40=31 imm14=8191 Rt=30
tbz: tbz x30, #63, .-32768 ; b5=1 b40=31 imm14=-8192 Rt=30
adr: adr x30, .+1048575 ; immlo=3 immhi=262143 Rd=30
adr: adr x30, .-1048576 ; immhi=-262144 Rd=30
ldst-uimm: ldr q30, [x29, #65520] ; V=1 opc=3 imm12=4095 Rn=29 Rt=30
ldst-imm9: ldur x30, [x29, #255] ; size=3 opc=1 imm9=255 Rn=29 Rt=30
ldst-imm9: ldur x30, [x29, #-256] ; size=3 opc=1 imm9=-256 Rn=29 Rt=30
ldp-stp: ldp q28, q30, [x29, #1008] ; opc=2 V=1 mode=2 L=1 imm7=63 Rt2=30 Rn=29 Rt=28
ldp-stp: ldp x28, x30, [x29, #-512] ; opc=2 mode=2 L=1 imm7=-64 Rt2=30 Rn=29 Rt=28
exception: svc #65535 ; imm16=65535 LL=1
fp-2src: fmul h28, h29, h30 ; ftype=3 Rm=30 Rn=29 Rd=28
v-ext: ext v28.16b, v29.16b, v30.16b, #15 ; Q=1 Rm=30 imm4=15 Rn=29 Rd=28
v-shift: shl v30.2d, v29.2d, #63 ; Q=1 immhb=127 opcode=10 Rn=29 Rd=30
v-copy: mov v30.b[15], v29.b[15] ; Q=1 op=1 imm5=31 imm4=15 Rn=29 Rd=30
v-movi: movi v30.16b, #255 ; Q=1 abc=7 cmode=14 defgh=31 Rd=30
v-element: fmla v28.4s, v29.4s, v30.s[2] ; Q=1 size=2 L=0 Rm=30 opcode=1 H=1 Rn=29 Rd=28
v-tbl: tbl v28.16b, {v1.16b, v2.16b, v3.16b, v4.16b}, v30.16b ; Q=1 Rm=30 len=3 Rn=1 Rd=28"""
    rows = [re.match(r"([\w.-]+): (.*) ; (.*)", l).groups() for l in ext.splitlines()]
    got = asm_many([t for _, t, _ in rows], "a64")
    for n, t, f in rows:
        try: w = put(lays[n], kv(f))
        except AssertionError as e: report(False, "width " + n, str(e)); continue
        if got[t] != struct.pack("<I", w): report(False, "width %s: %s" % (n, t), "%08x vs %s" % (w, got[t] and got[t][::-1].hex()))
    report(True, "field extremes compared: %d" % len(rows))

    # the register 31 table: what each class accepts as sp or zr
    yes = ["add sp, sp, #1", "adds xzr, sp, #1", "add sp, sp, x1, uxtx", "adds xzr, sp, x1, uxtx", "add xzr, xzr, x1, asr #1",
           "and sp, xzr, #1", "ands xzr, xzr, #1", "orr xzr, xzr, x1", "csel xzr, xzr, x1, eq", "madd xzr, xzr, x1, x2", "ubfm xzr, xzr, #1, #2", "ldr xzr, [sp]"]
    nope = ["adds sp, sp, #1", "add x0, xzr, #1", "add sp, sp, x1, asr #1", "ands sp, x1, #1", "and x0, sp, #1", "orr sp, x1, x2",
            "csel sp, x1, x2, eq", "madd sp, x1, x2, x3", "ldr sp, [x1]", "ldr x0, [xzr]", "add x0, x1, sp"]
    g = asm_many(yes + nope, "a64")
    wrong = [t for t in yes if g[t] is None] + [t for t in nope if g[t] is not None]
    report(not wrong, "register 31 table", ", ".join(wrong))

    # the bitmask recipe in the doc, over every encodable value (5334 for X, 1302 for W)
    bm = pyblock(a, "bitmask")
    for reg, count in ((64, 5334), (32, 1302)):
        vals = set()
        for e in (2, 4, 8, 16, 32, 64):
            if e > reg: continue
            for k in range(1, e):
                for r in range(e):
                    v = (1 << k) - 1; v = ((v >> r) | (v << (e - r))) & ((1 << e) - 1)
                    vals.add(sum(v << i for i in range(0, reg, e)))
        vals = sorted(vals); c = "x" if reg == 64 else "w"
        b, err = bulk(["and %s1, %s2, #%d" % (c, c, v) for v in vals]); bad = 0
        for i, v in enumerate(vals):
            N, r, m = bm(v, reg); w = (0x92000000 if reg == 64 else 0x12000000) | N << 22 | r << 16 | m << 10 | 2 << 5 | 1
            bad += struct.unpack_from("<I", b, 4*i)[0] != w
        report(len(vals) == count and not bad, "bitmask() for %d-bit: %d values, %d wrong" % (reg, len(vals), bad))
    no = [0, 2**64 - 1, 5, 0x1234, 0x101, 0xff00ff]
    report(all(bm(v) is None for v in no) and all(v is None for v in asm_many(["and x1, x2, #%d" % v for v in no], "a64").values()),
           "bitmask() and the assembler both reject 0, ~0, 5, 0x1234, 0x101, 0xff00ff")

    ad = pyblock(a, "adrp")
    b, _ = bulk(["adrp x3, #%d" % (d * 4096) for d in (0, 1, 5, -1, -7, 1048575, -1048576)])
    ok = all(ad(0x7000000000f9c, (0x7000000000000 + d * 4096) | 0x10, 3) == struct.unpack_from("<I", b, 4*i)[0] for i, d in enumerate((0, 1, 5, -1, -7, 1048575, -1048576)))
    report(ok and "%08x" % ad(0x100003f9c, 0x100008010, 0) in a, "adrp() matches the assembler, example in text right")

    def far(d):
        try: ad(0x7000000000000, 0x7000000000000 + d * 4096, 0); return False
        except AssertionError: return True
    report(far(1 << 20) and far(-(1 << 20) - 1), "adrp() refuses a target out of reach")

    fi = pyblock(s, "fimm8"); b, _ = bulk(["fmov d0, #%r" % fi(i) for i in range(256)])
    report(all(struct.unpack_from("<I", b, 4*i)[0] == 0x1e601000 | i << 13 for i in range(256)), "fimm8() for all 256 values")

    for md, arch, kind in ((a, "a64", "run-sum"), (x, "x86", "x86-run-sum")):
        bs = [bytes.fromhex(l.split(" ; ")[0].split(" ", 1)[1]) for k, _, l in blocks(md) if k == kind]
        report(*(lambda r: (r[0], "worked sum runs (%s)" % arch, r[1]))(run_native(b"".join(q[::-1] if arch == "a64" else q for q in bs), arch)))

    # cases that MUST be caught
    def must(name, md, old, new, arch):
        bad = md.replace(old, new, 1)
        r = check(bad, arch) if bad != md else []
        report(any(q[0] is False for q in r), "catches " + name, "" if bad != md else "mutation did not apply")
    must("one flipped bit", a, "91003c41 ;", "91003c61 ;", "a64")
    must("word and fields wrong together", a, "91003c41 ; add x1, x2, #15 ; sf=1 imm12=15", "91004041 ; add x1, x2, #15 ; sf=1 imm12=16", "a64")
    must("field moved by one bit", a, "imm3[12:10]", "imm3[12:11]", "a64")
    must("wrong base word", a, "@ madd 1b000000", "@ madd 1b200000", "a64")
    must("wrong opcode list entry", s, "fmul=0 fdiv=1", "fmul=1 fdiv=0", "a64")
    must("field no example sets", a, "op[31] imm26[25:0]", "op[31] ghost[27] imm26[25:0]", "a64")
    must("false alias", a, "wzr, wzr, ge", "wzr, wzr, lt", "a64")
    must("false drill", a, "f9402020 ; ldr x0, [x1, #64]", "f9402020 ; ldr x0, [x1, #8]", "a64")
    must("wrong x86 ModRM", x, "48 01 d8 ; add rax, rbx ; REX.W 01 M3.3.0", "48 01 c3 ; add rax, rbx ; REX.W 01 M3.0.3", "x86")
    must("x86 recipe mismatch", x, "VEX2(v=1,L=1) 58", "VEX2(v=2,L=1) 58", "x86")
    must("wrong x86 branch displacement", x, "74 0e ;", "74 10 ;", "x86")
    def mustp(name, i, old, new):
        m = [a, s, x]; m[i] = m[i].replace(old, new, 1); applied = m != [a, s, x]
        bad = [q for q in prose(*m) if q[0] is False] if applied else []
        report(bool(bad), "catches " + name, "" if applied else "mutation did not apply")
    mustp("wrong cond in prose", 0, "lt=11 gt=12 le=13 al=14. Inv", "lt=12 gt=11 le=13 al=14. Inv")
    mustp("wrong option in prose", 0, "uxth=1 uxtw=2", "uxth=2 uxtw=1")
    mustp("wrong bitfield alias rule", 0, "imms=R-1-s", "imms=R-s")
    mustp("wrong bitmask table row", 0, "| 16 | 0 | 0x20", "| 16 | 0 | 0x30")
    mustp("wrong NEON shift rule", 1, "immhb = 2e - n", "immhb = e - n")
    mustp("wrong fmov constant", 1, "1.0=0x70 2.0", "1.0=0x60 2.0")
    mustp("wrong ALU number", 2, "sub 5, xor 6", "sub 6, xor 5")
    mustp("wrong x86 condition code", 2, "l=c ge=d", "l=d ge=c")
    mustp("wrong nop", 2, "`0f 1f 40 00`", "`0f 1f 44 00`")
    mustp("block no check reads", 0, "```words", "```wrods")
    print(("ALL PASS" + (" (%d skipped)" % skips if skips else "")) if not fails else "%d FAILED" % fails); return 1 if fails else 0

if __name__ == "__main__":
    try: rc = main()
    finally: shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(rc)
PY
