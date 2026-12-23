"""mc call: run hand-written words as a function. No assembler, no compiler, no linker: Python puts the bytes in memory."""
import argparse
import ctypes
import os
import re
import signal
import struct
import sys

from .common import die, host

HELP = "run a words listing as a function with your arguments, no assembler or compiler needed"
EPI = """arguments, in order:
  42  0x2a  -1         integer register        1.5 (f64)  1.5f (f32)     fp register
  u8:1,2,3  u16: i32: u64: f32: f64: zero:64  str:text  file:PATH  hex:e007    buffer: its address is passed
Each buffer ends at a guard page, so one byte too far is a fault. Changed buffers are printed.
  mc call f.words u8:9,200,3 3 5        x0 = buffer, x1 = 3, x2 = 5
  mc call f.words --ret f32 1.5f 2.5f
It checks nothing about ABI or speed: `mc words` and `mc race` do."""
RET = {"u64": ctypes.c_uint64, "i64": ctypes.c_int64, "u32": ctypes.c_uint32, "i32": ctypes.c_int32, "f32": ctypes.c_float,
       "f64": ctypes.c_double, "void": None}


def code_page(code):
    """-> address of executable memory that holds code"""
    c = ctypes.CDLL(None, use_errno=True)
    c.mmap.restype = ctypes.c_void_p
    c.mmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_long]
    mac, arm = host()["os"] == "darwin", host()["arch"] == "arm64"
    p = c.mmap(None, len(code) + 16, 7, (0x1002 | (0x800 if arm else 0)) if mac else 0x22, -1, 0)       # private, anonymous, JIT
    if p in (None, ctypes.c_void_p(-1).value):
        die("no executable memory: %s" % os.strerror(ctypes.get_errno()))
    if mac and arm:
        c.pthread_jit_write_protect_np(0)
    ctypes.memmove(p, code, len(code))
    if mac and arm:
        c.pthread_jit_write_protect_np(1)
    if arm:
        if mac:
            c.sys_icache_invalidate(ctypes.c_void_p(p), ctypes.c_size_t(len(code)))
        else:
            g = ctypes.CDLL("libgcc_s.so.1")
            getattr(g, "__clear_cache")(ctypes.c_void_p(p), ctypes.c_void_p(p + len(code)))
    return p


def guarded(data):
    """-> address of a copy that ends at a page without access"""
    c, pg = ctypes.CDLL(None), os.sysconf("SC_PAGESIZE")
    c.mmap.restype = ctypes.c_void_p
    c.mmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_long]
    n = (len(data) + pg - 1) // pg * pg or pg
    p = c.mmap(None, n + pg, 3, 0x1002 if host()["os"] == "darwin" else 0x22, -1, 0)
    c.mprotect(ctypes.c_void_p(p + n), ctypes.c_size_t(pg), 0)
    a = p + n - len(data)
    ctypes.memmove(a, data, len(data))
    return a


def main(argv):
    from .cmd_step import parse_buf
    from .cmd_words import parse
    p = argparse.ArgumentParser(prog="mc call", description=HELP, epilog=EPI, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("listing", help="words listing, or - for stdin")
    p.add_argument("args", nargs="*", help="arguments, see below")
    p.add_argument("--sym", help="label to call (default: the first word)")
    p.add_argument("--ret", choices=sorted(RET), default="u64", help="type of the result (default u64)")
    a, rest = p.parse_known_args(argv)
    if rest:
        a.args += rest if all(re.fullmatch(r"-[\d.]+f?", x) for x in rest) else p.error("unknown option " + rest[0])
        order = {x: k for k, x in enumerate(argv)}
        a.args.sort(key=lambda x: order.get(x, 0)) if len(set(argv)) == len(argv) else die("a negative number after a repeated argument: write it as hex, 0xffffffffffffffff = -1")
    if host()["os"] == "windows":
        die("mc call runs on macOS and Linux")
    if a.listing.endswith((".s", ".S", ".asm", ".o")):
        die("mc call reads a words listing. For %s: `mc step` runs one case and shows registers, `mc race` checks and times it" % a.listing)
    try:
        with (sys.stdin if a.listing == "-" else open(a.listing, encoding="utf-8-sig")) as f:
            items, syms, arch, base, errs = parse(f.read(), None, None)
    except (OSError, UnicodeDecodeError) as e:
        die("cannot read %s: %s" % (a.listing, e))
    if errs:
        die("%s:%d: %s" % (a.listing, errs[0][0], errs[0][1]))
    if arch != host()["arch"]:
        die("this listing is %s, the machine is %s" % (arch, host()["arch"]))
    code = b"".join(i.raw for i in items)
    if not code:
        die("no words in " + a.listing)
    if a.sym and a.sym not in syms:
        die("no label %s. Labels: %s" % (a.sym, " ".join(syms)))
    vals, bufs = [], []
    for x in a.args:
        if re.match(r"(hex|zero|str|file|[iuf]\d+):", x):
            b = parse_buf("arg%d=%s" % (len(vals) + 1, x[4:] if x.startswith("hex:") else x))[1]
            at = guarded(b)
            bufs.append((len(vals) + 1, x.split(":")[0], at, b))
            vals.append(ctypes.c_void_p(at))
        elif re.fullmatch(r"-?(0x[0-9a-fA-F]+|\d+)", x):
            vals.append(ctypes.c_uint64(int(x, 0) & (1 << 64) - 1))
        else:
            try:
                vals.append(ctypes.c_float(float(x[:-1])) if x.endswith("f") else ctypes.c_double(float(x)))
            except ValueError:
                die("argument %r: not a number and not a buffer (u8:1,2,3)" % x)
    at = code_page(code) + (syms[a.sym] - base if a.sym else 0)
    fn = ctypes.CFUNCTYPE(RET[a.ret], *[type(v) for v in vals])(at)
    sys.stdout.flush()
    pid = os.fork()         # a wrong word must not take this process down
    if pid == 0:
        for s in (signal.SIGILL, signal.SIGSEGV, signal.SIGBUS, signal.SIGTRAP):
            signal.signal(s, signal.SIG_DFL)
        signal.alarm(10)
        r = fn(*vals)
        out = [] if r is None else ["%s = %r%s" % (a.ret, r, "" if isinstance(r, float) else "   0x%x" % (r & (1 << 64) - 1 if a.ret == "u64" or r >= 0 else r & (1 << int(a.ret[1:])) - 1))]
        for k, t, addr, old in bufs:
            new = ctypes.string_at(addr, len(old))
            if new != old:
                f = {"u8": "B", "i8": "b", "u16": "H", "i16": "h", "u32": "I", "i32": "i", "u64": "Q", "i64": "q", "f32": "f", "f64": "d"}.get(t)
                show = ",".join("%g" % v if f in "fd" else str(v) for v in struct.unpack("<%d%s" % (len(new) // struct.calcsize(f), f), new)) if f else new.hex()
                out.append("argument %d now %s:%s" % (k, t if f else "hex", show if len(show) < 2000 else show[:2000] + " ..."))
        print("\n".join(out or ["returned"]))
        sys.stdout.flush()
        os._exit(0)
    st = os.waitpid(pid, 0)[1]
    if os.WIFSIGNALED(st):
        n = os.WTERMSIG(st)
        why = {signal.SIGILL: "a word is not an instruction here", signal.SIGSEGV: "bad address, or read past a buffer", signal.SIGBUS: "bad address, or read past a buffer",
               signal.SIGTRAP: "brk", signal.SIGALRM: "still running after 10 s: an endless loop?"}.get(n, "")
        print("died with %s: %s. `mc step` shows each instruction" % (signal.Signals(n).name, why), file=sys.stderr)
        return 1
    return os.WEXITSTATUS(st)
