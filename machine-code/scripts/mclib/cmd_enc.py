"""mc enc: assembly text -> words, shown with what they decode back to."""
import argparse
import json
import os
import re
from .common import assemble, die, disassemble, norm_arch, norm_os, split_asm
from .cmd_dis import show

HELP = "encode asm to words/bytes and print the round-trip disassembly"


def rename(path, spec):
    """Listing -> the same listing with other registers. Branches keep their offset bits: only the Rt field changes."""
    R = {}
    for x in spec.split(","):
        m = re.fullmatch(r"([xwvqdshb])(\d+)=([xwvqdshb])(\d+)", x.strip())
        if not m or (m[1] in "xw") != (m[3] in "xw") or max(int(m[2]), int(m[4])) > 31 - (m[1] in "xw"):
            die("--ren takes pairs like x0=x9,v0=v4 (got %r)" % x)
        R[m[1] in "xw", int(m[2])] = int(m[4])
    def sub(t):
        return re.sub(r"(?<![\w.#$])([xwvqdshb])(\d+)(?!\w)", lambda m: m[1] + str(R.get((m[1] in "xw", int(m[2])), int(m[2]))), t)
    used, out = set(), []
    with open(path) as f:
        for n, line in enumerate(f, 1):
            m = re.match(r"(\s*)([0-9a-fA-F]{8})(\s*;\s*)(\S+)(\s+)([^/]*)(.*)$", line.rstrip("\n"), re.S)
            if not m:
                out.append(line.rstrip("\n"))
                continue
            w, ops = int(m[2], 16), sub(m[6])
            used |= {(a in "xw", int(b)) for a, b in re.findall(r"(?<![\w.#$])([xwvqdshb])(\d+)(?!\w)", m[6])}
            if ops != m[6]:
                if re.match(r"(cbn?z|tbn?z|adrp?)$", m[4]) or m[4] == "ldr" and w >> 24 & 0x3B == 0x18:
                    w = w & ~31 | R.get((m[4] != "ldr" or not w >> 26 & 1, w & 31), w & 31)
                else:
                    try:
                        w = int.from_bytes(assemble(m[4] + " " + ops, "arm64", norm_os(None)), "little")
                    except SystemExit:
                        die("%s:%d: cannot encode `%s %s`" % (path, n, m[4], ops.strip()))
            out.append("%s%08x%s%s%s%s%s" % (m[1], w, m[3], m[4], m[5], ops, m[7]))
    for k, v in R.items():
        if (k[0], v) in used and (k[0], v) not in R:
            die("%s%d is already in use in %s: the two would collide" % ("x" if k[0] else "v", v, path))
    print("\n".join(out))
    return 0


def main(argv):
    p = argparse.ArgumentParser(prog="mc enc", description=HELP + ". Separate instructions with ';' or newlines. "
                                "x86 is Intel syntax unless registers carry %%.")
    p.add_argument("asm", nargs="+")
    p.add_argument("--arch")
    p.add_argument("--os", help="syntax flavour: darwin, linux, windows (default: host)")
    p.add_argument("--json", action="store_true")
    p.add_argument("--ren", metavar="x0=x9,v0=v4", help="asm is an AArch64 .words file: print it with these registers renamed")
    a = p.parse_args(argv)
    if a.ren:
        if len(a.asm) != 1 or not os.path.isfile(a.asm[0]):
            die("--ren works on one .words file")
        return rename(a.asm[0], a.ren)
    arch = norm_arch(a.arch)
    code = assemble(split_asm(a.asm), arch, norm_os(a.os))
    if not code:
        die("nothing to encode: the text holds no instruction or data for .text")
    rows = disassemble(code, arch)
    if a.json:
        print(json.dumps([{"addr": x, "bytes": b.hex(),
                           **({"word": "%08x" % int.from_bytes(b, "little")} if arch == "arm64" else {}),
                           "text": t} for x, b, t in rows]))
    else:
        show(rows, arch)
    return 0
