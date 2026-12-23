"""mc imm: a constant -> the shortest ways to get it into a register, as words."""
import argparse
import json
import struct
from .common import assemble, die, disassemble, norm_arch

HELP = "shortest instruction words that load a constant (int, hex, 860.0, 1e-9f, 'lpcm', ~mask)"


def parse(text):
    """-> (bits, width, kind). kind: int, f64, f32."""
    t = text.strip()
    if len(t) == 6 and t[0] == t[-1] == "'":          # four-character code
        return int.from_bytes(t[1:5].encode(), "big"), 32, "int"
    neg = t.startswith("~")
    body = t[1:] if neg else t
    try:
        v = int(body.replace("_", ""), 0)
        v = ~v if neg else v
        if not -(1 << 63) <= v < 1 << 64:
            die("%s does not fit 64 bits" % text)
        return v & (1 << 64) - 1, 64, "int"
    except ValueError:
        pass
    try:
        if body[-1:] in "fF" and "0x" not in body.lower() and body.lower() not in ("inf", "-inf"):
            return struct.unpack("<I", struct.pack("<f", float(body[:-1])))[0], 32, "f32"
        return struct.unpack("<Q", struct.pack("<d", float(body)))[0], 64, "f64"
    except (ValueError, OverflowError):
        die("cannot read %r: use 42, -510, 0xff00, ~0x3f, 860.0 (double), 60.0f (float) or \"'lpcm'\"" % text)


def logical(v, w):
    """Is v an AArch64 logical immediate? A rotated run of ones, repeated."""
    m = (1 << w) - 1
    if v in (0, m):
        return False
    size = w
    while size > 2 and v & (1 << size // 2) - 1 == v >> size // 2 & (1 << size // 2) - 1:
        size //= 2
    e = v & (1 << size) - 1
    if e in (0, (1 << size) - 1):
        return False
    return bin(e ^ ((e >> 1) | (e & 1) << size - 1)).count("1") == 2


def wide(v, w, reg):
    """movz/movn + movk, whichever is shorter."""
    best = None
    for op, fill in (("movz", 0), ("movn", 0xffff)):
        h = [(i, v >> 16 * i & 0xffff) for i in range(w // 16)]
        use = [x for x in h if x[1] != fill] or h[:1]
        seq = []
        for k, (i, x) in enumerate(use):
            s = ", lsl #%d" % (16 * i) if i else ""
            seq.append("%s %s, #0x%x%s" % (op if k == 0 else "movk", reg, x ^ fill if k == 0 else x, s))
        if best is None or len(seq) < len(best):
            best = seq
    return best


def patched(v, reg):
    """A repeating logical immediate with one halfword patched: 2 instructions where movz/movk needs 3-4."""
    for i in range(4):
        for j in range(4):
            if i != j:
                c = v & ~(0xffff << 16 * i) | (v >> 16 * j & 0xffff) << 16 * i
                if logical(c, 64):
                    s = ", lsl #%d" % (16 * i) if i else ""
                    return ["orr %s, xzr, #0x%x" % (reg, c), "movk %s, #0x%x%s" % (reg, v >> 16 * i & 0xffff, s)]
    return None


def fp8(v, w):
    """Encodable as an 8-bit fmov immediate?"""
    if w == 64:
        e = v >> 54 & 0xff
        return v & (1 << 48) - 1 == 0 and e in (0, 0xff) and (v >> 62 & 1) != (e & 1)
    e = v >> 25 & 0x1f
    return v & (1 << 19) - 1 == 0 and e in (0, 0x1f) and (v >> 30 & 1) != (e & 1)


def options(v, w, kind, want32):
    out = []
    n32 = w == 32 or (want32 if want32 is not None else v < 1 << 32)
    if w == 64 and n32:
        v &= (1 << 32) - 1
    iw, r = (32, "w0") if n32 else (64, "x0")
    if kind == "int":
        if logical(v, iw):
            out.append(("gpr", ["orr %s, %s, #0x%x" % (r, "wzr" if iw == 32 else "xzr", v)]))
        out.append(("gpr", wide(v, iw, r)))
        if iw == 64:
            p = patched(v, r)
            if p:
                out.append(("gpr", p))
        if v == 0:
            out.append(("vector", ["movi v0.2d, #0"]))
        elif iw == 64 and all(b in (0, 255) for b in v.to_bytes(8, "little")):
            out.append(("vector", ["movi v0.2d, #0x%x" % v]))
        elif iw == 32 and v < 256:
            out.append(("vector", ["movi v0.4s, #%d" % v]))
            out.append(("vector", ["movi v0.8h, #%d" % v]))
            out.append(("vector", ["movi v0.16b, #%d" % v]))
    else:
        d = "d0" if w == 64 else "s0"
        g = "x0" if w == 64 else "w0"
        f = struct.unpack("<d" if w == 64 else "<f", v.to_bytes(w // 8, "little"))[0]
        if v == 0:
            out.append(("fp", ["movi d0, #0"]))
        elif fp8(v, w):
            out.append(("fp", ["fmov %s, #%r" % (d, f)]))
            out.append(("vector", ["fmov v0.%s, #%r" % ("2d" if w == 64 else "4s", f)]))
        else:
            one = ["orr %s, %s, #0x%x" % (g, "xzr" if w == 64 else "wzr", v)] if logical(v, w) else wide(v, w, g)
            out.append(("fp", one + ["fmov %s, %s" % (d, g)]))
    seen, uniq = set(), []
    for c, s in sorted(out, key=lambda o: len(o[1])):     # stable: gpr before vector at equal length
        if tuple(s) not in seen:
            seen.add(tuple(s))
            uniq.append((c, s))
    best = {}
    for c, s in uniq:
        best[c] = min(best.get(c, 99), len(s))
    return [(c, s) for c, s in uniq if len(s) == best[c]]


def main(argv):
    p = argparse.ArgumentParser(prog="mc imm", description=HELP + ". Every sequence is assembled and executed on "
                                "paper (decoded back) before it is printed.")
    p.add_argument("value", nargs="+")
    g = p.add_mutually_exclusive_group()
    g.add_argument("-w", dest="w32", action="store_true", default=None, help="32-bit register")
    g.add_argument("-x", dest="w32", action="store_false", help="64-bit register")
    p.add_argument("--json", action="store_true")
    argv = [" " + a if a[:1] == "-" and a[1:2].isdigit() else a for a in argv]   # -510 is a value, not a flag
    a = p.parse_args(argv)
    res = []
    for text in a.value:
        v, w, kind = parse(text)
        opts = []
        for c, seq in options(v, w, kind, a.w32):
            rows = disassemble(assemble("\n".join(seq), "arm64", "darwin"), "arm64")
            opts.append({"class": c, "words": [["%08x" % int.from_bytes(b, "little"), s] for (_, b, _), s in zip(rows, seq)]})
        res.append({"value": text.strip(), "kind": kind, "bits": "0x%x" % v, "logical_imm32": logical(v & 0xffffffff, 32) and v < 1 << 32,
                    "logical_imm64": logical(v, 64) if w == 64 else False, "options": opts})
    if a.json:
        print(json.dumps(res))
        return 0
    for r in res:
        note = [n for n, k in (("and/orr/eor/tst w imm", "logical_imm32"), ("and/orr/eor/tst x imm", "logical_imm64")) if r[k]]
        print("%s = %s %s%s" % (r["value"], r["kind"], r["bits"], "   usable as: " + ", ".join(note) if note else ""))
        for o in r["options"]:
            for i, (word, s) in enumerate(o["words"]):
                print("  %-6s %s ; %s" % (o["class"] if i == 0 else "", word, s))
    return 0
