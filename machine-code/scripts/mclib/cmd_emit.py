"""mc emit: raw machine code -> executable file, without assembler or linker."""
import argparse
import json
import os
import re
import sys
import tempfile

from . import cmd_words, exewrite
from .common import die
from .layout import FORMATS, CODE_OFF, addresses, align

HELP = "raw code bytes -> Mach-O/ELF/PE executable, no assembler, no linker"

ALIAS = {
    "libSystem": "/usr/lib/libSystem.B.dylib",
    "libobjc": "/usr/lib/libobjc.A.dylib",
    "libc++": "/usr/lib/libc++.1.dylib",
}


def resolve_lib(name, fmt):
    if not fmt.startswith("macho"):
        return name
    if "/" in name or name.startswith("@"):
        return name
    if name in ALIAS:
        return ALIAS[name]
    if name.endswith(".dylib"):
        return "/usr/lib/" + name
    return "/System/Library/Frameworks/%s.framework/%s" % (name, name)


def parse_imports(items, fmt):
    out = []
    for it in items:
        lib, sep, sym = it.rpartition(":")
        if not sep or not lib or not sym:
            die("--import wants LIB:SYMBOL, e.g. libSystem:_write, AppKit:_NSApplicationLoad, KERNEL32.dll:ExitProcess. Got %r" % it)
        if sym.startswith("#"):
            die("import by ordinal (%s) is not supported, name the function" % it)
        out.append((resolve_lib(lib, fmt), sym))
    return out


def check_symbols(imports, fmt):
    """On a Mac, ask dyld now instead of dying at launch. -> list of problems."""
    if sys.platform != "darwin" or not fmt.startswith("macho"):
        return []
    import ctypes
    bad = []
    for lib, sym in imports:
        if lib.startswith("@"):
            continue
        try:
            h = ctypes.CDLL(lib)
        except OSError:
            bad.append("%s does not load on this Mac" % lib)
            continue
        if sym.startswith("_"):
            try:
                ctypes.cast(getattr(h, sym[1:]), ctypes.c_void_p)
                continue
            except AttributeError:
                bad.append("%s has no symbol %s" % (lib, sym))
        else:
            bad.append("%s: Mach-O names carry a leading underscore, use _%s" % (sym, sym))
    return bad


def probe_launch(imports, fmt, minos):
    """dlsym also searches a library's dependencies, dyld binding does not. So let
    dyld decide: write a program with the same imports that returns 0, run it."""
    if sys.platform != "darwin" or not fmt.startswith("macho") or any(x.startswith("@") for x, _ in imports):
        return []
    import subprocess
    stub = bytes.fromhex("00008052c0035fd6" if fmt == "macho-arm64" else "31c0c3")
    blob, _ = exewrite.macho(fmt, stub, b"", 0, 0, imports, "probe", minos)
    with tempfile.TemporaryDirectory(prefix="mc-probe-") as d:
        p = os.path.join(d, "probe")
        write_file(p, blob)
        try:
            r = subprocess.run([p], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            return []       # no Rosetta, or a slow library: nothing learned
    e = r.stderr.decode("utf-8", "replace")
    if r.returncode == 0 or "dyld" not in e:
        return []
    lines = [x.strip() for x in e.splitlines() if re.search(r"Symbol not found|Library not loaded|Expected in", x)]
    return ["; ".join(lines) or e.strip()[:200]]


def write_file(path, blob):
    """New inode every time. macOS caches the signature per vnode: overwrite a
    binary that already ran and the next launch is sometimes SIGKILLed, though the
    new bytes are signed correctly. Truncating first does not help (2 of 16 tries
    killed either way, macOS 26.6)."""
    d = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".mc-emit-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
        os.chmod(tmp, 0o755)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def needs(code, equ, fmt, ad, slots, bss, data):
    """What the code points at and the command line does not give. -> list of problems"""
    out, have = [], {x: s for x, s in slots}
    for k, v in equ.items():
        if k.startswith("slot_"):
            want = k[5:].lstrip("_")
            real = [x for x, s in slots if s.lstrip("_") == want]
            if real and v not in real:
                out.append("%s is 0x%x in the listing, the slot is at 0x%x: put --import in the listing's order" % (k, v, real[0]))
            elif v not in have:
                out.append("%s has no import: add --import %s" % (k, "libSystem:_" + want if fmt.startswith("macho") else "DLL:" + want))
            elif not real:
                out.append("%s is at 0x%x, where --import put %s" % (k, v, have[v]))
        elif k == "bss" and v != bss:
            out.append("the listing has bss at 0x%x, %s" % (v, "it is at 0x%x" % bss if bss else "but there is none: add --bss BYTES"))
        elif k == "data" and not data:
            out.append("the listing uses data: add --data FILE")
    if not out and fmt == "macho-arm64" and not equ:    # raw bytes: look where each adrp points
        for i in range(0, len(code), 4):
            w = int.from_bytes(code[i:i + 4], "little")
            if w >> 31 and w >> 24 & 31 == 16:
                d = (w >> 5 & 0x7ffff) << 2 | w >> 29 & 3
                if (ad["code"] + i >> 12) + d - (d >> 20 << 21) << 12 == ad["slots"] and not slots:
                    return ["code+0x%x loads an import slot and there is no --import" % i]
    return out


def num(s):
    return int(s, 0)


def main(argv):
    p = argparse.ArgumentParser(
        prog="mc emit", description=HELP,
        epilog="Addresses are fixed per format: code at base+0x1000, import slots at "
               "base+0x1000000 (8 bytes each, in --import order), data at base+0x2000000, "
               "bss at the next 16-byte boundary after data. `--layout` prints them as .equ "
               "lines for a listing. Entry state: macho = C main(argc,argv,envp), return exits; "
               "elf = argc at [sp]; pe = no args, rsp is 8 mod 16, call ExitProcess.")
    p.add_argument("code", nargs="?", help="a listing (checked first), or raw code bytes from `mc words -o`")
    p.add_argument("-o", "--out")
    p.add_argument("--format", required=True, choices=sorted(FORMATS))
    p.add_argument("--data", help="file of initialised writable bytes")
    p.add_argument("--bss", type=num, default=0, help="zeroed writable bytes after data")
    p.add_argument("--entry", type=num, default=0, help="entry offset inside the code")
    p.add_argument("--import", dest="imports", action="append", default=[], metavar="LIB:SYM",
                   help="repeatable; libSystem, libobjc, a framework name, a full path, or a DLL")
    p.add_argument("--minos", type=int, default=11, help="macOS minimum major version (default 11)")
    p.add_argument("--subsystem", choices=["console", "windows"], default="console", help="pe only")
    p.add_argument("--layout", action="store_true", help="print addresses only, write nothing")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    fmt = a.format
    if a.minos < 11 and fmt == "macho-arm64":
        die("arm64 macOS starts at 11, use --minos 11 or later")
    if a.minos < 11 and fmt.startswith("macho"):
        die("the import table uses chained fixups, which old dyld cannot read; use --minos 11 or later")
    if a.bss < 0:
        die("--bss must be >= 0")
    imports = parse_imports(a.imports, fmt)
    if imports and fmt.startswith("elf"):
        die("elf output is static and has no imports: use syscalls, or `mc build` to link libc")

    def read(path, what):
        try:
            with open(path, "rb") as f:
                return f.read()
        except OSError as e:
            die("cannot read %s %s: %s" % (what, path, e.strerror))
    code = data = b""
    equ = {}
    if a.data:
        data = read(a.data, "data file")
    if a.code:
        code = read(a.code, "code file")
        if a.code.endswith((".words", ".lst", ".hex")) or (b";" in code and re.fullmatch(rb"[\t\r\n -~]+", code)):
            r = cmd_words.load(a.code, FORMATS[fmt][1], addresses(fmt)["code"])
            lines, bad = cmd_words.failures(r, a.code)
            if bad:
                cmd_words.drop(a.out)
                die("the listing does not verify:\n" + "\n".join(lines), 1)
            code, equ = r["code"], {k: v for k, v in r["syms"].items() if k not in cmd_words.LABELS}
        if not code:
            die("%s is empty" % a.code)
        if fmt.endswith(("arm64", "aarch64")):
            if len(code) % 4:
                code += b"\0" * (-len(code) % 4)
            if a.entry % 4:
                die("--entry must be a multiple of 4 on arm64")
        if not 0 <= a.entry < len(code):
            die("--entry 0x%x is outside the code (0x%x bytes)" % (a.entry, len(code)))
    elif not a.layout:
        die("give CODE.bin (from `mc words LISTING -o CODE.bin`), or --layout")
    if not a.layout and not a.out:
        die("give -o OUT")
    if not a.layout:
        cmd_words.out_path(a.out, [a.code, a.data])

    warn = check_symbols(imports, fmt)
    try:
        if fmt.startswith("macho"):
            ident = os.path.basename(a.out or "a.out")
            blob, slots = exewrite.macho(fmt, code, data, a.bss, a.entry, imports, ident, a.minos)
        elif fmt.startswith("elf"):
            blob, slots = exewrite.elf(fmt, code, data, a.bss, a.entry)
        else:
            blob, slots = exewrite.pe(fmt, code, data, a.bss, a.entry, imports,
                                      3 if a.subsystem == "console" else 2)
    except exewrite.EmitError as e:
        die(str(e))
    if imports and not warn:
        warn = probe_launch(imports, fmt, a.minos)
    ad = addresses(fmt)
    bss_addr = ad["data"] + align(len(data), 16)
    if not a.layout:
        used = needs(code, equ, fmt, ad, slots, bss_addr if a.bss else None, bool(data))
        if used:
            cmd_words.drop(a.out)
            die("this program would crash:\n  " + "\n  ".join(used), 1)
        write_file(a.out, blob)
    if a.json:
        print(json.dumps({
            "out": None if a.layout else a.out, "format": fmt, "size": len(blob),
            "code": ad["code"], "entry": ad["code"] + a.entry,
            "slots": [{"addr": x, "symbol": s} for x, s in slots],
            "data": ad["data"] if data else None, "bss": bss_addr if a.bss else None,
            "warnings": warn}))
    else:
        if not a.layout:
            print("# wrote %s %s %d bytes, entry 0x%x" % (a.out, fmt, len(blob), ad["code"] + a.entry))
        print(".org 0x%x" % ad["code"])
        seen = set()
        for x, s in slots:
            print("%s.equ slot_%s 0x%x" % ("# duplicate: " if s in seen else "",
                                           s[1:] if s.startswith("_") and fmt.startswith("macho") else s, x))
            seen.add(s)
        if data or a.layout:
            print(".equ data 0x%x" % ad["data"])
        if a.bss:
            print(".equ bss 0x%x" % bss_addr)
    for w in warn:
        print("mc emit: warning: %s (dyld will refuse to launch this)" % w, file=sys.stderr)
    return 1 if warn else 0
