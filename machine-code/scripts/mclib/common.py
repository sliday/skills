"""Shared helpers for every `mc` command (stdlib only, python >= 3.9).

host() -> {"os": darwin|linux|windows, "arch": arm64|x86_64}
sh(cmd, ...) -> CompletedProcess (text), never raises on a non-zero exit
find_tool(name) -> path or None;  need_tool(name) -> path or die
assemble(text, arch, os) -> bytes;  disassemble(code, arch, addr) -> [(addr, bytes, text)]
die(msg) prints the message (it must name the fix) and exits 2
"""
import glob
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile

ARCHES = ("arm64", "x86_64")


def die(msg, code=2):
    print("mc: " + str(msg), file=sys.stderr)
    raise SystemExit(code)


def norm_arch(a):
    a = (a or host()["arch"]).lower()
    a = {"aarch64": "arm64", "arm64e": "arm64", "amd64": "x86_64", "x64": "x86_64", "x86-64": "x86_64"}.get(a, a)
    if a not in ARCHES:
        die("unknown arch %r: use arm64 or x86_64" % a)
    return a


def norm_os(o):
    o = (o or host()["os"]).lower()
    o = {"macos": "darwin", "mac": "darwin", "win": "windows", "win32": "windows", "win64": "windows"}.get(o, o)
    if o not in ("darwin", "linux", "windows"):
        die("unknown os %r: use darwin, linux or windows" % o)
    return o


def host():
    """MC_ARCH=x86_64 on an Apple Silicon Mac makes every command build and run x86 code under
    Rosetta: right for correctness, worthless for timing."""
    o = {"Darwin": "darwin", "Linux": "linux", "Windows": "windows"}.get(platform.system(), platform.system().lower())
    m = platform.machine().lower()
    a = {"aarch64": "arm64", "amd64": "x86_64"}.get(m, m)
    if o == "darwin" and os.environ.get("MC_ARCH"):
        a = os.environ["MC_ARCH"]
    return {"os": o, "arch": a}


def sh(cmd, input=None, timeout=None, env=None, cwd=None):
    """Run a command (list, or string through the shell). Text in, text out.
    A missing program gives returncode 127, a timeout gives 124."""
    try:
        return subprocess.run(cmd, shell=isinstance(cmd, str), input=input, timeout=timeout, env=env, cwd=cwd,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                              errors="replace")
    except FileNotFoundError as e:
        return subprocess.CompletedProcess(cmd, 127, "", str(e))
    except subprocess.TimeoutExpired as e:
        dec = lambda b: b.decode("utf-8", "replace") if isinstance(b, bytes) else (b or "")
        return subprocess.CompletedProcess(cmd, 124, dec(e.stdout), dec(e.stderr) + "\ntimeout after %ss" % timeout)


_tools = {}


def find_tool(name):
    """PATH, then xcrun, then Homebrew LLVM, then Debian /usr/lib/llvm-*."""
    if name in _tools:
        return _tools[name]
    p = shutil.which(name)
    if not p and host()["os"] == "darwin" and shutil.which("xcrun"):
        r = sh(["xcrun", "-f", name])
        p = r.stdout.strip() if r.returncode == 0 else None
    if not p:
        pats = ["/opt/homebrew/opt/llvm/bin/", "/opt/homebrew/opt/llvm@*/bin/", "/usr/local/opt/llvm*/bin/",
                "/usr/lib/llvm-*/bin/", "/usr/lib/llvm*/bin/", "C:/Program Files/LLVM/bin/"]
        for pat in pats:
            hits = sorted(glob.glob(pat + name) + glob.glob(pat + name + ".exe"),
                          key=lambda s: [int(x) for x in re.findall(r"\d+", s)] or [0])
            if hits:
                p = hits[-1]
                break
    _tools[name] = p or None
    return _tools[name]


def _install_hint():
    return {"darwin": "xcode-select --install", "linux": "apt install clang llvm binutils (Alpine: apk add clang llvm binutils musl-dev)",
            "windows": "winget install LLVM.LLVM"}.get(host()["os"], "install LLVM")


def need_tool(*names):
    for n in names:
        p = find_tool(n)
        if p:
            return p
    die("missing tool %s. Fix: %s" % (" or ".join(names), _install_hint()))


def cache_dir():
    d = os.environ.get("MC_CACHE") or os.path.join(os.path.expanduser("~"), ".cache", "machine-code")
    os.makedirs(d, exist_ok=True)
    return d


def triple(arch, os_):
    return {("arm64", "darwin"): "arm64-apple-macos13", ("x86_64", "darwin"): "x86_64-apple-macos13",
            ("arm64", "linux"): "aarch64-linux-gnu", ("x86_64", "linux"): "x86_64-linux-gnu",
            ("arm64", "windows"): "aarch64-pc-windows-msvc", ("x86_64", "windows"): "x86_64-pc-windows-msvc"}[(arch, os_)]


# ---------------------------------------------------------------- objects
def read_object(data):
    """Parse a 64-bit little-endian Mach-O, ELF or COFF relocatable object.
    -> {"text": bytes, "at": its offset in the file, "syms": {name: offset in text}, "globals": set of names, "relocs": [(offset, symbol)]}"""
    try:
        if data[:4] == b"\xcf\xfa\xed\xfe":
            return _read_macho(data)
        if data[:4] == b"\x7fELF":
            return _read_elf(data)
        return _read_coff(data)
    except (struct.error, IndexError) as e:
        die("cannot parse object file: %s" % e)


def _cstr(b, o):
    return b[o:b.index(b"\0", o)].decode("utf-8", "replace")


def _read_macho(d):
    ncmds = struct.unpack_from("<I", d, 16)[0]
    off, sects, sym = 32, [], None
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", d, off)
        if cmd == 0x19:
            for i in range(struct.unpack_from("<I", d, off + 64)[0]):
                o = off + 72 + 80 * i
                name = d[o:o + 16].rstrip(b"\0")
                addr, sz, fo, _al, ro, nr = struct.unpack_from("<QQIIII", d, o + 32)
                sects.append((name, addr, sz, fo, ro, nr))
        elif cmd == 2:
            sym = struct.unpack_from("<IIII", d, off + 8)
        off += size
    names = []
    if sym:
        for i in range(sym[1]):
            sx, ty, se, _de, val = struct.unpack_from("<IBBHQ", d, sym[0] + 16 * i)
            names.append((_cstr(d, sym[2] + sx) if sx else "", ty, se, val))
    for idx, (name, addr, sz, fo, ro, nr) in enumerate(sects, 1):
        if name != b"__text":
            continue
        rel = []
        for i in range(nr):
            a, r = struct.unpack_from("<iI", d, ro + 8 * i)
            s, ext = r & 0xffffff, (r >> 27) & 1
            rel.append((a, names[s][0] if ext and s < len(names) else "section %d" % s))
        syms = {n: v - addr for n, ty, se, v in names if n and (ty & 0x0e) == 0x0e and se == idx and not ty & 0xe0}
        return {"text": d[fo:fo + sz], "at": fo, "syms": syms, "relocs": rel, "globals": {n for n, ty, _s, _v in names if ty & 1}}
    return {"text": b"", "syms": {}, "globals": set(), "relocs": []}


def _read_elf(d):
    shoff, = struct.unpack_from("<Q", d, 40)
    shentsize, shnum, shstr = struct.unpack_from("<HHH", d, 58)
    S = [struct.unpack_from("<IIQQQQIIQQ", d, shoff + i * shentsize) for i in range(shnum)]
    nm = [_cstr(d, S[shstr][4] + s[0]) for s in S]
    if ".text" not in nm:
        return {"text": b"", "syms": {}, "globals": set(), "relocs": []}
    t = nm.index(".text")
    symtab, syms, glob_ = [], {}, set()
    for s in S:
        if s[1] == 2:
            for i in range(s[5] // 24):
                n, info, _o, shn, val, _sz = struct.unpack_from("<IBBHQQ", d, s[4] + 24 * i)
                name = _cstr(d, S[s[6]][4] + n) if n else ""
                symtab.append(name)
                if shn == t and name and not name.startswith("$") and info & 15 != 3:
                    syms[name] = val
                    if info >> 4:
                        glob_.add(name)
    rel = []
    for s in S:
        if s[1] == 4 and s[7] == t:
            for i in range(s[5] // 24):
                a, info, _add = struct.unpack_from("<QQq", d, s[4] + 24 * i)
                rel.append((a, symtab[info >> 32] or "section"))
    return {"text": d[S[t][4]:S[t][4] + S[t][5]], "at": S[t][4], "syms": syms, "relocs": rel, "globals": glob_}


def _read_coff(d):
    mach, nsec, _ts, symoff, nsym, opt, _ch = struct.unpack_from("<HHIIIHH", d, 0)
    if mach not in (0x8664, 0xAA64):
        die("not a 64-bit Mach-O, ELF or COFF object")
    strt, names, syms, i = symoff + 18 * nsym, {}, {}, 0
    raw = []
    while i < nsym:
        o = symoff + 18 * i
        n = _cstr(d, strt + struct.unpack_from("<I", d, o + 4)[0]) if d[o:o + 4] == b"\0\0\0\0" else d[o:o + 8].rstrip(b"\0").decode()
        val, sec, _ty, cl, aux = struct.unpack_from("<IhHBB", d, o + 8)
        names[i] = n
        raw.append((n, val, sec, cl))
        i += 1 + aux
    for s in range(nsec):
        o = 20 + opt + 40 * s
        if d[o:o + 8].rstrip(b"\0") == b".text":
            sz, fo, ro, _ln, nr = struct.unpack_from("<IIIIH", d, o + 16)
            rel = []
            for k in range(nr):
                a, si, _t = struct.unpack_from("<IIH", d, ro + 10 * k)
                rel.append((a, names.get(si, "?")))
            syms = {n: v for n, v, sec, _c in raw if sec == s + 1 and n != ".text"}
            return {"text": d[fo:fo + sz], "at": fo, "syms": syms, "relocs": rel, "globals": {n for n, _v, _s, cl in raw if cl == 2}}
    return {"text": b"", "syms": {}, "globals": set(), "relocs": []}


# ------------------------------------------------- assemble / disassemble
_ARM_MARCH = ["-march=armv9.6-a+sme2+sve2p1", "-march=armv9.4-a+sme2+sve2", "-march=armv9-a+sve2", "-march=armv8.5-a", ""]
_march_ok = {}


def _clang_or_gcc(arch, os_):
    c = find_tool("clang")
    if c:
        return [c, "-target", triple(arch, os_)]
    g = find_tool("gcc") or find_tool("cc")
    if g and host() == {"os": os_, "arch": arch}:
        return [g]
    die("cannot assemble for %s-%s: no clang. Fix: %s" % (os_, arch, _install_hint()))


def _prefix(text, arch):
    """x86 text is Intel syntax unless it carries AT&T register marks."""
    if arch == "x86_64" and "_syntax" not in text and not re.search(r"%[a-z]", text):
        return ".intel_syntax noprefix\n"
    return ""


def assemble_object(text, arch=None, os=None, what="asm"):
    """Assembly text -> object file bytes. Accepts every ISA extension the assembler knows."""
    arch, os_ = norm_arch(arch), norm_os(os)
    base = _clang_or_gcc(arch, os_)
    pre = _prefix(text, arch)
    with tempfile.TemporaryDirectory(prefix="mc-as-") as d:
        src, obj = d + "/a.s", d + "/a.o"
        with open(src, "w") as f:
            f.write(pre + text + "\n")
        tries = ([_march_ok[tuple(base)]] if tuple(base) in _march_ok else _ARM_MARCH) if arch == "arm64" else [""]
        err = ""
        for m in tries:
            r = sh(base + ([m] if m else []) + ["-c", src, "-o", obj])
            if r.returncode == 0:
                if arch == "arm64":
                    _march_ok[tuple(base)] = m
                with open(obj, "rb") as f:
                    return f.read()
            err = err or r.stderr
            if not re.search(r"march|unsupported arg|invalid arch|unknown arch", r.stderr):
                err = r.stderr
                break
    n = pre.count("\n")
    err = re.sub(r"(?m)^.*?a\.s:(\d+):", lambda m: "line %d:" % max(1, int(m.group(1)) - n), err).strip()
    die("%s does not assemble for %s-%s:\n%s" % (what, os_, arch, err))


def split_asm(args):
    """Shell arguments -> asm text, one statement a line. Takes `"add x0,x1,x2" "ret"`, `"nop; ret"` and unquoted `add x0, x1, x2`."""
    if len(args) > 1 and not re.search(r"\s", args[0]) and (any(a.endswith(",") for a in args[:-1]) or args[0].endswith(",") or re.match(
            r"-?\d|[#\[]|([xwvqdsbhr]\d+|sp|[xw]zr|[re][a-ds][xpi]|[abcd][lhx])(\b|$)", args[1])):
        args = [" ".join(args)]
    return re.sub(r'("(?:\\.|[^"\\])*")|;|\\n', lambda m: m.group(1) or "\n", "\n".join(args))


def assemble(text, arch=None, os=None):
    """Assembly text -> raw bytes of the text section. Labels inside the text resolve;
    a reference to anything outside is an error, since raw bytes cannot carry it."""
    o = read_object(assemble_object(text, arch, os))
    if o["relocs"] and norm_arch(arch) == "x86_64" and norm_os(os) == "darwin" and all(s in o["syms"] for _, s in o["relocs"]):
        o = read_object(assemble_object(text, arch, "linux"))       # Mach-O leaves x86 references to its own labels to the linker, ELF does not
    if o["relocs"]:
        a, s = o["relocs"][0]
        die("offset 0x%x refers to %r, which raw bytes cannot carry. Fix: define the label in the same text, "
            "or write the offset as a number" % (a, s))
    return bytes(o["text"])


def _elf_wrap(code, arch, addr):
    """Minimal ELF64 holding `code` in .text at virtual address `addr`, so any objdump prints real addresses."""
    strs = b"\0.text\0.shstrtab\0"
    off = 64
    so = (off + len(code) + 7) & ~7
    sh_ = (so + len(strs) + 7) & ~7
    h = b"\x7fELF\x02\x01\x01" + b"\0" * 9 + struct.pack(
        "<HHIQQQIHHHHHH", 2, 183 if arch == "arm64" else 62, 1, addr, 0, sh_, 0, 64, 56, 0, 64, 3, 2)
    sec = b"\0" * 64
    sec += struct.pack("<IIQQQQIIQQ", 1, 1, 6, addr, off, len(code), 0, 0, 4 if arch == "arm64" else 1, 0)
    sec += struct.pack("<IIQQQQIIQQ", 7, 3, 0, 0, so, len(strs), 0, 0, 1, 0)
    return ((h + code).ljust(so, b"\0") + strs).ljust(sh_, b"\0") + sec


def disassemble(code, arch=None, addr=0):
    """Raw bytes -> [(address, bytes, text)]. x86 text is Intel syntax. Bytes that decode to
    nothing come back as ".inst 0x........" (arm64) or ".byte 0x.." (x86)."""
    arch = norm_arch(arch)
    code = bytes(code)
    if not code:
        return []
    tail = b""
    if arch == "arm64" and len(code) % 4:
        n = len(code) & ~3
        code, tail = code[:n], code[n:]
    out = []
    if code:
        tool = find_tool("llvm-objdump") or need_tool("objdump")
        fd, path = tempfile.mkstemp(prefix="mc-dis-", suffix=".elf")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(_elf_wrap(code, arch, addr))
            opts = ["-d", "-z"] + (["-M", "intel"] if arch == "x86_64" else [])
            r = sh([tool] + opts + (["--mattr=+all"] if arch == "arm64" else []) + [path])
            if r.returncode:
                r = sh([tool] + opts + [path])
            if r.returncode:
                die("objdump cannot disassemble %s: %s. Fix: %s" % (arch, r.stderr.strip(), _install_hint()))
        finally:
            os.unlink(path)
        out = _parse_objdump(r.stdout, code, arch, addr)
    for i, b in enumerate(tail):
        out.append((addr + len(code) + i, bytes([b]), ".byte 0x%02x" % b))
    return out


def _parse_objdump(text, code, arch, addr):
    starts = []
    for line in text.splitlines():
        m = re.match(r"^\s*([0-9a-fA-F]+):\s+(.*)$", line)
        if not m:
            continue
        rest = m.group(2)
        if arch == "arm64":
            b = re.match(r"([0-9a-f]{8}|(?:[0-9a-f]{2} ){4})\s*(.*)$", rest)
        else:
            b = re.match(r"((?:[0-9a-f]{2}(?:\s|$))+)\s*(.*)$", rest)
        if not b:
            continue
        ins = b.group(2)
        if arch == "arm64":
            ins = re.sub(r"\s+//.*$", "", ins)
        ins = re.sub(r"\s+<[^>]*>\s*$", "", ins)
        ins = re.sub(r"\s+", " ", ins).strip()
        a = int(m.group(1), 16)
        if not ins and starts:      # GNU objdump wraps long x86 encodings
            continue
        starts.append((a, ins))
    out = []
    for i, (a, ins) in enumerate(starts):
        end = starts[i + 1][0] if i + 1 < len(starts) else addr + len(code)
        raw = code[a - addr:end - addr]
        if not ins or "unknown" in ins or "undefined" in ins or ins.startswith(".inst") or ins == "(bad)":
            if arch == "arm64":
                ins = ".inst 0x%08x" % struct.unpack("<I", raw[:4])[0]
            else:
                ins = ".byte " + ", ".join("0x%02x" % x for x in raw)
        out.append((a, raw, ins))
    return out


def parse_hex(tokens, arch):
    """Hex tokens -> bytes. arm64: 8-digit tokens are instruction words (printed value, stored
    little-endian); 2-digit tokens are raw bytes. x86_64: digit pairs in byte order."""
    out = b""
    for t in re.split(r"[\s,]+", " ".join(tokens).strip()):
        if not t:
            continue
        t = re.sub(r"^(0x|\\x)", "", t.lower()).replace("\\x", "").replace("_", "")
        if not re.fullmatch(r"[0-9a-f]+", t) or len(t) % 2:
            die("%r is not hex" % t)
        if arch == "arm64" and len(t) % 8 == 0:
            out += b"".join(struct.pack("<I", int(t[i:i + 8], 16)) for i in range(0, len(t), 8))
        else:
            out += bytes.fromhex(t)
    return out
