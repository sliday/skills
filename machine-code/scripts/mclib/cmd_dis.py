"""mc dis: raw machine code -> text."""
import argparse
import json
import os
import re
import struct
from .common import die, disassemble, need_tool, norm_arch, parse_hex, read_object, sh
from .fields import _show, classify

HELP = "disassemble hex words/bytes, a raw .bin, or the text of an object file"


def show_fields(word, addr):
    """The word cut at its field borders, then each field by name: what to change when you edit hex by hand."""
    name, f = classify(word)
    if not name:
        print("        (no field table for this class)")
        return
    cut = sorted({32, 0} | {p for _, p, _ in f.values()} | {p + w for _, p, w in f.values()}, reverse=True)
    print("        %s   %s" % (" ".join(format(word >> lo & (1 << hi - lo) - 1, "0%db" % (hi - lo)) for hi, lo in zip(cut, cut[1:])), name))
    print("        " + "  ".join("%s[%s]=%s" % (n, "%d:%d" % (p + w - 1, p) if w > 1 else p, _show(n, v, w, addr, {})) for n, (v, p, w) in f.items()))


def show(rows, arch, fields=False):
    at, back = {a for a, _, _ in rows}, {}
    for a, _, t in rows:                                # loops: name the line a backward branch returns to
        m = re.match(r"(?:b|b\.?\w\w|cbn?z|tbn?z|j\w+)\s.*?(0x[0-9a-f]+)(?:\s*<.*)?$", t)
        if m and int(m[1], 16) in at and int(m[1], 16) <= a:
            back.setdefault(int(m[1], 16), []).append("0x%x" % a)
    for a, b, t in rows:
        if a in back:
            t += "    <- loop from " + ", ".join(back[a])
        w = "%08x" % int.from_bytes(b, "little") if arch == "arm64" and len(b) == 4 else b.hex(" ")
        print("%6x: %-*s ; %s" % (a, 8 if arch == "arm64" else 30, w, t))
        if fields and arch == "arm64" and len(b) == 4:
            show_fields(int.from_bytes(b, "little"), a)


def main(argv):
    p = argparse.ArgumentParser(prog="mc dis", description=HELP + ". arm64: an 8-digit token is a word as printed "
                                "(d2800540); 2-digit tokens are bytes in memory order.")
    p.add_argument("hex", nargs="+", help="hex tokens, or one file path")
    p.add_argument("--arch")
    p.add_argument("--org", default="0", help="address of the first byte (branch targets print relative to it)")
    p.add_argument("--sym", help="one function of an object file or a linked program, name as `nm` prints it")
    p.add_argument("-f", "--fields", action="store_true", help="arm64: name the bit fields of each word")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    arch = norm_arch(a.arch)
    try:
        org = int(a.org, 0)
    except ValueError:
        die("--org takes a number such as 0x4000, got %r" % a.org)
    if a.sym:
        if len(a.hex) != 1 or not os.path.isfile(a.hex[0]):
            die("--sym needs one object file or program")
        r = sh([need_tool("llvm-objdump"), "-d", "--no-leading-headers", "--disassemble-symbols=" + a.sym] + (["-M", "intel"] if arch == "x86_64" else []) + [a.hex[0]])
        rows = []
        for l in r.stdout.splitlines():
            m = re.match(r"\s*([0-9a-f]+):\s+((?:[0-9a-f]{2,8} )+)\s*(.*)$", l)
            if m:
                h = m.group(2).split()
                rows.append((int(m.group(1), 16), b"".join(bytes.fromhex(x)[::-1] for x in h), re.sub(r"\s+", " ", m.group(3))))
        if not rows:
            die("no code for %s in %s. See: nm %s" % (a.sym, a.hex[0], a.hex[0]))
        print(json.dumps([{"addr": x, "bytes": b.hex(), "text": t} for x, b, t in rows])) if a.json else show(rows, arch, a.fields)
        return 0
    if len(a.hex) == 1 and os.path.isfile(a.hex[0]):
        with open(a.hex[0], "rb") as f:
            code = f.read()
        if a.hex[0].endswith((".words", ".lst", ".s")):
            die("%s is text: `mc words -v` shows a listing with addresses, `mc build` or `mc lint` take a .s" % a.hex[0])
        if code[:4] == b"\xca\xfe\xba\xbe":              # universal binary: take the slice of --arch, default the host's
            want = {"arm64": 0x0100000C, "x86_64": 0x01000007}[arch]
            sl = [struct.unpack_from(">IIII", code, 8 + 20 * i) for i in range(int.from_bytes(code[4:8], "big"))]
            sl = [code[o:o + n] for c, _, o, n in sl if c == want]
            if not sl:
                die("%s has no %s slice: pass --arch" % (a.hex[0], arch))
            code = sl[0]
        if code[:2] == b"MZ":
            die("%s is a PE program: use `mc audit`, or --sym NAME" % a.hex[0])
        if not code:
            die("%s is empty" % a.hex[0])
        if code[:2] in (b"\x64\x86", b"\x64\xaa") and int.from_bytes(code[2:4], "little") < 100 and int.from_bytes(code[16:20], "little") == 0:
            arch = "x86_64" if code[1] == 0x86 else "arm64"    # a COFF object
            code = read_object(code)["text"]
        elif code[:4] in (b"\xcf\xfa\xed\xfe", b"\x7fELF"):
            mach = int.from_bytes(code[4:8], "little") if code[:1] == b"\xcf" else int.from_bytes(code[18:20], "little")
            arch = "arm64" if mach in (0x0100000C, 183) else "x86_64"
            code = read_object(code)["text"]
    else:
        if len(a.hex) == 1 and re.search(r"[/.]", a.hex[0]):
            die("no such file: " + a.hex[0])
        code = parse_hex(a.hex, arch)
    rows = disassemble(code, arch, org)
    if a.json:
        print(json.dumps([{"addr": x, "bytes": b.hex(), "text": t} for x, b, t in rows]))
    else:
        show(rows, arch, a.fields)
    bad = [r for r in rows if r[2].startswith((".inst", ".byte"))]
    return 1 if bad else 0
