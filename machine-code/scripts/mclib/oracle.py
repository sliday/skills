"""Assemble and disassemble many isolated instructions, each at its own address.

Every instruction gets its own ELF section, so a wrong byte in one line cannot
desynchronise the next, and branch targets print as real addresses.
"""
import os
import re
import struct
import tempfile

from .common import die, find_tool, need_tool, sh, host, triple, _ARM_MARCH, _install_hint

CHUNK = 20000


def _elf(items, arch):
    strs = bytearray(b"\0.shstrtab\0")
    body = bytearray(64)
    secs = [bytes(64)]
    for i, (addr, code) in enumerate(items):
        n = len(strs)
        strs += b".t%d\0" % i
        while len(body) % 4:
            body.append(0)
        secs.append(struct.pack("<IIQQQQIIQQ", n, 1, 6, addr, len(body), len(code), 0, 0, 1, 0))
        body += code
    so = len(body)
    body += strs
    secs.append(struct.pack("<IIQQQQIIQQ", 1, 3, 0, 0, so, len(strs), 0, 0, 1, 0))
    while len(body) % 8:
        body.append(0)
    sh_off = len(body)
    body += b"".join(secs)
    body[:64] = b"\x7fELF\x02\x01\x01" + bytes(9) + struct.pack(
        "<HHIQQQIHHHHHH", 2, 183 if arch == "arm64" else 62, 1, 0, 0, sh_off, 0, 64, 56, 0, 64,
        len(secs), len(secs) - 1)
    return bytes(body)


def clean(t):
    t = re.sub(r"\s+(//|#\s|;).*$", "", t)      # trailing comments, never "#imm"
    t = re.sub(r"\s*<[^>]*>\s*$", "", t)
    return re.sub(r"\s+", " ", t).strip().lower()


def objdump_opts(arch):
    return ["--mattr=+all"] if arch == "arm64" else ["-M", "intel"]


def dis_each(items, arch):
    """[(addr, bytes)] -> [[text, ...]]; more than one text means the bytes hold
    more than one instruction. Undecodable bytes give "<unknown>"."""
    out = []
    tool = find_tool("llvm-objdump") or need_tool("objdump")
    for k in range(0, len(items), CHUNK):
        part = items[k:k + CHUNK]
        fd, path = tempfile.mkstemp(prefix="mc-o-", suffix=".elf")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(_elf(part, arch))
            r = sh([tool, "-d", "-z"] + objdump_opts(arch) + [path])
            if r.returncode and arch == "arm64":
                r = sh([tool, "-d", "-z", path])
        finally:
            os.unlink(path)
        if r.returncode:
            die("%s cannot disassemble %s: %s. Fix: %s" % (tool, arch, r.stderr.strip(), _install_hint()))
        res = [[] for _ in part]
        cur = None
        for line in r.stdout.splitlines():
            m = re.match(r"Disassembly of section \.t(\d+):", line)
            if m:
                cur = res[int(m.group(1))]
                continue
            m = re.match(r"\s*[0-9a-f]+:\s+((?:[0-9a-f]{2} )*[0-9a-f]{2}|[0-9a-f]{8})(?:\s+(.*))?$", line)
            if m and cur is not None:
                t = m.group(2)
                if t is None or not t.strip():
                    if not cur:
                        cur.append("<unknown>")
                    continue            # GNU objdump wraps long encodings
                t = "<unknown>" if re.search(r"<unknown>|undefined|\(bad\)|^\s*\.(inst|byte|word|long)", t) else clean(t)
                cur.append(t)
        out += [r_ or ["<unknown>"] for r_ in res]
    return out


def _read_sections(d):
    shoff, = struct.unpack_from("<Q", d, 40)
    n, stx = struct.unpack_from("<HH", d, 60)
    S = [struct.unpack_from("<IIQQQQIIQQ", d, shoff + 64 * i) for i in range(max(n, 1))]
    if n == 0:                      # more than 0xff00 sections: count is in section 0
        n = S[0][5]
        S = [struct.unpack_from("<IIQQQQIIQQ", d, shoff + 64 * i) for i in range(n)]
    if stx == 0xFFFF:
        stx = S[0][6]
    st = S[stx][4]
    out = {}
    for s in S:
        e = d.index(b"\0", st + s[0])
        out[d[st + s[0]:e].decode()] = (s, d[s[4]:s[4] + s[5]] if s[1] != 8 else b"")
    return out


def _close_movprfx(line):
    """The assembler checks whatever follows a movprfx, even in another section.
    Give it a legal partner in a scratch section so the next line stands alone."""
    m = re.match(r"\s*movprfx\s+z(\d+)(?:\.([bhsd]),\s*(p[0-7])/[mz])?\s*,\s*z\d+(?:\.[bhsd])?\s*$", line, re.I)
    if not m:
        return ""
    d = int(m.group(1))
    if m.group(2):
        t = "add z%d.%s, %s/m, z%d.%s, z%d.%s" % (d, m.group(2), m.group(3), d, m.group(2), (d + 1) % 32, m.group(2))
    else:
        t = "add z%d.b, z%d.b, #1" % (d, d)
    return '; .section .junk,"ax",%progbits; ' + t


def asm_each(lines, arch):
    """["insn", ...] -> [bytes or error string]. Lines must be position independent."""
    res = [None] * len(lines)
    todo = list(range(len(lines)))
    clang = find_tool("clang")
    tri = triple(arch, "linux")
    if clang:
        cmds = [[clang, "-cc1as", "-triple", tri, "-filetype", "obj"]
                + (["-target-feature", "+all"] if arch == "arm64" else [])]
        if arch == "arm64":
            cmds += [[clang, "-target", tri, "-c"] + ([m] if m else []) for m in _ARM_MARCH]
        else:
            cmds += [[clang, "-target", tri, "-c"]]
    else:
        gcc = find_tool("gcc") or find_tool("as")
        if not gcc or host() != {"os": "linux", "arch": arch}:
            die("no assembler for %s to check the intents. Fix: %s" % (arch, _install_hint()))
        c = [] if os.path.basename(gcc) == "as" else ["-c"]
        cmds = [[gcc] + c + ([m] if m else []) for m in (_ARM_MARCH if arch == "arm64" else [""])]
    with tempfile.TemporaryDirectory(prefix="mc-a-") as d:
        src, obj = os.path.join(d, "a.s"), os.path.join(d, "a.o")
        ci = 0
        while todo:
            part = todo[:CHUNK]
            with open(src, "w") as f:
                f.write(".intel_syntax noprefix\n" if arch == "x86_64" else "\n")
                for i in part:
                    f.write('.section .t%d,"ax",%%progbits; %s%s\n'
                            % (i, lines[i], _close_movprfx(lines[i]) if arch == "arm64" else ""))
            r = sh(cmds[ci] + ["-o", obj, src])
            if r.returncode:
                bad = {}
                for m in re.finditer(r"a\.s:(\d+)(?::\d+)?: (?:error|Error): (.*)", r.stderr):
                    ln = int(m.group(1)) - 2
                    if 0 <= ln < len(part):
                        bad.setdefault(part[ln], m.group(2).strip())
                if not bad:
                    ci += 1
                    if ci < len(cmds):
                        continue
                    die("assembler failed: %s. Fix: %s" % (r.stderr.strip()[:400], _install_hint()))
                for i, msg in bad.items():
                    res[i] = msg
                todo = [i for i in todo if i not in bad]
                continue
            with open(obj, "rb") as f:
                secs = _read_sections(f.read())
            for i in part:
                if ".rela.t%d" % i in secs or ".rel.t%d" % i in secs:
                    res[i] = "refers to a symbol this listing does not define"
                else:
                    res[i] = secs[".t%d" % i][1]
            todo = todo[CHUNK:]
    return res
