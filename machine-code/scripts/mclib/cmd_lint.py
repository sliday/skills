"""mc lint: static dataflow check of hand-written AArch64 code.

Pipeline: assemble with line info -> read the object (sections, symbols, relocations) -> disassemble -> one control
flow graph per function -> forward dataflow with two facts per register:
  origin  who wrote it last on each path: D defined, A argument, O caller's callee-saved value, E nobody,
          (K, call, why) killed by a call, (L, call) survived a local call only because the callee spares it,
          (W, call) left there by a local callee, (R, call) x1 after a call that may or may not return it
  value   ('o', reg) the caller's value of reg, ('s', n) entry sp + n, ('c', n) constant, ('a', addr, exact) address in
          these files, ('m', addr) loaded from there, ('r', lo, hi) range, ('n', insn) w result that can be negative,
          ('ret', call) x0 of that call, ('u',) cannot tell, None unknown
Local functions get a summary (what they keep, kill, need), iterated until it is stable.
"""
import argparse
import bisect
import collections
import functools
import heapq
import json
import os
import re
import struct
import sys
import tempfile

from . import common
from .common import die, find_tool, host, norm_arch, norm_os, sh, triple

HELP = "find ABI, dataflow and stack bugs in hand-written arm64 (.s, .words) that assemble cleanly"

CODES = {
    "dead-reg": "error: caller-saved register read after a call that killed it",
    "dead-upper": "error: upper half of v8-v15 read after a call (only d8-d15 survive)",
    "flags": "error: flags read where a path has no setter, or after a call",
    "uninit": "error (warn if only some paths): register read that nothing wrote and that is no argument",
    "callee-saved": "error: x19-x29 or d8-d15 changed and not restored at a return (info in a routine only `bl` in these files reaches: its callers are checked)",
    "lr": "error: x30 lost: bl without save, or not restored at a return",
    "sp-balance": "error: sp at a return differs from entry, or two paths meet with different sp",
    "sp-align": "error: sp not 16-byte aligned at a call or an sp-based access",
    "x18": "error: x18 is reserved on Darwin and Windows",
    "variadic": "error: Darwin variadic call without its stack arguments",
    "imageinfo": "error: objc_msgSend$ stubs or selrefs without __objc_imageinfo",
    "falls-off": "error: execution runs past the last instruction",
    "unreachable": "warn: no path reaches this code",
    "fwd-split": "info, speed: a load joins bytes of smaller stores: 6 cycles through memory on M4, 1 with bfi in a register",
    "lane-chain": "warn, speed: a lane write in a loop keeps the old register alive, so each turn waits for the last (2 to 3 cycles)",
    "zero-idiom": "warn, speed: eor or sub of a register with itself still waits for that register; movi or mov #0 is free",
    "half-read": "warn: a narrower lane is read after a wider float went into the register: those are bits of a mantissa",
    "stale-arg": "warn: x1 goes into a call as the call before left it: nobody set this argument",
    "lost-base": "warn: add or sub of a register with itself right after a constant went into it: the base is gone",
    "split-atom": "error: code relies on a neighbour the linker may delete or move: .subsections_via_symbols makes each named label an atom of its own",
    "contract": "error: a routine breaks its own `lint:` contract, or the contract cannot be read",
    "dropped-result": "warn: nobody looks at the count or status of a write, read, rename or text conversion: data is lost without a sound",
    "delay-load": "error, with --delay-load: ld -delay_framework turns this GOT load into a bl, and x30 is not saved here",
    "relies-on-leaf": "info: needs a register that this local callee happens to spare or set",
    "neg-index": "info: w result that can be negative used as a 64-bit index",
    "indirect": "info: br target unknown, code behind it not followed",
}
LISTING = (".words", ".lst", ".hex", ".mcl")
CS = ["x%d" % i for i in range(19, 30)] + ["v%d" % i for i in range(8, 16)]
CSSET = set(CS)
UP = {"v%d" % i: "v%dh" % i for i in range(8, 16)}
XR = ["x%d" % i for i in range(31)]
VR = ["v%d" % i for i in range(32)]
ALL = XR + VR + list(UP.values()) + ["nzcv"]
KILLED = [r for r in XR[2:18] + VR[4:8] + VR[16:32] + list(UP.values()) + ["nzcv"]]
RESULT = {"x0", "x1", "v0", "v1", "v2", "v3"}
ARGS = set(XR[:9] + VR[:8])
D, A, O, E_ = "D", "A", "O", "E"
fs = frozenset
DEF = fs([D])
ORIG0 = {r: fs([A if r in ARGS else O if r in CSSET or r == "x30" or r == "x18" else E_]) for r in ALL}
U = ("u",)
NORETURN = {"exit", "Exit", "abort", "stack_chk_fail", "longjmp", "siglongjmp", "pthread_exit",
            "objc_exception_throw", "assert_rtn", "assert_fail", "err", "errx", "ExitProcess", "objc_terminate",
            "cxa_throw", "abort_with_reason", "dispatch_main", "NSApplicationMain"}
SPARING = {"chkstk_darwin": ("x16", "x17", "nzcv"), "tlv_get_addr": ("x0", "x16", "x17", "nzcv")}   # what these change
# integer arguments read by well known externals (leading underscore removed)
NARG = dict(malloc=1, free=1, calloc=2, realloc=2, memcpy=3, memmove=3, memset=3, memcmp=3, bzero=2, strlen=1, strcmp=2,
            strncmp=3, strcpy=2, strcat=2, strchr=2, puts=1, putchar=1, write=3, read=3, close=1, lseek=3, mmap=6, munmap=2,
            mprotect=3, exit=1, _exit=1, atoi=1, atol=1, usleep=1, sleep=1, sel_registerName=1, objc_getClass=1,
            objc_alloc=1, objc_opt_new=1, objc_release=1, objc_retain=1, CFRelease=1, CFRetain=1, dlsym=2, dlopen=2,
            pthread_create=4, pthread_join=2, fopen=2, fclose=1, fwrite=4, fread=4, waitpid=3, kill=2, objc_msgSend=2,
            clock_gettime_nsec_np=1, sysctlbyname=5, qsort=4, sys_icache_invalidate=2)
VOID = {"free", "bzero", "CFRelease", "objc_release", "qsort", "sys_icache_invalidate"}
# fixed arguments, index of the format argument (None: no format)
VARI = dict(printf=(1, 0), fprintf=(2, 1), dprintf=(2, 1), sprintf=(2, 1), snprintf=(3, 2), asprintf=(2, 1), NSLog=(1, 0),
            scanf=(1, 0), sscanf=(2, 1), fscanf=(2, 1), syslog=(2, 1), warn=(1, 0), warnx=(1, 0), err=(2, 1), errx=(2, 1),
            CFStringCreateWithFormat=(3, 2), open=(2, None), openat=(3, None), fcntl=(2, None), ioctl=(2, None),
            sem_open=(2, None), execl=(2, None), execlp=(2, None), execle=(2, None))
VSEL = {"stringWithFormat:": 2, "initWithFormat:": 2, "appendFormat:": 2, "stringByAppendingFormat:": 2,
        "localizedStringWithFormat:": 2, "predicateWithFormat:": 2, "raise:format:": 3, "arrayWithObjects:": None,
        "initWithObjects:": None, "setWithObjects:": None, "dictionaryWithObjectsAndKeys:": None,
        "initWithObjectsAndKeys:": None}


# ------------------------------------------------------------------ object file
class Sect:
    __slots__ = ("name", "addr", "data", "code", "rel", "diff")


def read_obj(d, base):
    """Mach-O or ELF object -> sections, [(name, addr or None, global)], addresses moved by base.
    Relocation: addr -> (symbol name or None, target addr or None, addend, is_got)."""
    sects, syms = [], []
    if d[:4] == b"\xcf\xfa\xed\xfe":
        off, raw, st = 32, [], None
        for _ in range(struct.unpack_from("<I", d, 16)[0]):
            cmd, size = struct.unpack_from("<II", d, off)
            if cmd == 0x19:
                for i in range(struct.unpack_from("<I", d, off + 64)[0]):
                    o = off + 72 + 80 * i
                    nm = [d[o + k:o + k + 16].rstrip(b"\0").decode() for k in (16, 0)]
                    raw.append((nm, ) + struct.unpack_from("<QQIIIII", d, o + 32))
            elif cmd == 2:
                st = struct.unpack_from("<III", d, off + 8)
            off += size
        for i in range(st[1] if st else 0):
            sx, ty, _se, _de, val = struct.unpack_from("<IBBHQ", d, st[0] + 16 * i)
            if ty & 0xE0:
                syms.append(("", None, False))
                continue
            here = (ty & 0x0E) == 0x0E
            syms.append((common._cstr(d, st[2] + sx), base + val if here else None, bool(ty & 1) and here))
        for nm, addr, sz, fo, _al, ro, nr, fl in raw:
            s = Sect()
            s.name, s.addr, s.code = ",".join(nm), base + addr, bool(fl & 0x80000400) and nm[0] != "__DWARF"
            s.data = d[fo:fo + sz] if fl & 0xFF not in (1, 12, 18) else bytes(min(sz, 1 << 16))
            s.rel, s.diff, add, sub = {}, {}, 0, None
            for i in range(nr if nm[0] not in ("__DWARF", "__LD") else 0):
                a, r = struct.unpack_from("<iI", d, ro + 8 * i)
                sn, ty = r & 0xFFFFFF, r >> 28
                if ty == 10:
                    add = sn - (1 << 24) if sn & 0x800000 else sn
                    continue
                if (r >> 27) & 1:
                    n, t, _ = syms[sn]
                    if ty == 0 and (r >> 25) & 3 == 3:
                        add = struct.unpack_from("<q", s.data, a)[0]
                else:
                    n, t, add = None, base + struct.unpack_from("<Q", s.data, a)[0] if ty == 0 else None, 0
                if ty == 1:                         # label - label: the second label, the first is in the next entry
                    sub = (a, syms[sn][1] if (r >> 27) & 1 else None)
                    continue
                if ty == 0 and sub and sub[0] == a:
                    w = 1 << ((r >> 25) & 3)
                    if t is not None and sub[1] is not None and (r >> 27) & 1:
                        s.diff[s.addr + a] = t - sub[1] + int.from_bytes(s.data[a:a + w], "little", signed=True)
                    sub, add = None, 0
                    continue
                if ty != 1:
                    s.rel[s.addr + a] = (n, None if t is None else t + add, 2 if ty in (8, 9) else ty in (5, 6, 7))
                add = 0
            sects.append(s)
        return sects, syms
    if d[:4] != b"\x7fELF":
        die("lint reads Mach-O and ELF objects only")
    shoff, = struct.unpack_from("<Q", d, 40)
    es, n, ss = struct.unpack_from("<HHH", d, 58)
    H = [struct.unpack_from("<IIQQQQIIQQ", d, shoff + i * es) for i in range(n)]
    at, by = base, {}
    for i, h in enumerate(H):
        if h[1] in (1, 8) and h[2] & 2:
            s = Sect()
            s.name, s.addr, s.code, s.rel = common._cstr(d, H[ss][4] + h[0]), at, bool(h[2] & 4), {}
            s.diff = {}
            s.data = d[h[4]:h[4] + h[5]] if h[1] == 1 else bytes(min(h[5], 1 << 16))
            by[i] = s
            sects.append(s)
            at += h[5] + 0xFFF & ~0xFFF
    for h in H:
        if h[1] == 2:
            for i in range(h[5] // 24):
                nx, info, _o, shn, val, _sz = struct.unpack_from("<IBBHQQ", d, h[4] + 24 * i)
                nm = common._cstr(d, H[h[6]][4] + nx) if nx else ""
                syms.append((nm, by[shn].addr + val if shn in by else None, info >> 4 != 0 and shn in by))
    for h in H:
        if h[1] == 4 and h[7] in by:
            s = by[h[7]]
            for i in range(h[5] // 24):
                a, info, add = struct.unpack_from("<QQq", d, h[4] + 24 * i)
                nm, t, _ = syms[info >> 32]
                s.rel[s.addr + a] = (nm or None, None if t is None else t + add, info & 0xFFFFFFFF in (309, 311, 312))
    return sects, syms


def atom_starts(d, base):
    """Addresses where ld may cut this Mach-O object, or [] when the file is one piece."""
    if d[:4] != b"\xcf\xfa\xed\xfe" or not struct.unpack_from("<I", d, 24)[0] & 0x2000:
        return []
    off, out = 32, set()
    for _ in range(struct.unpack_from("<I", d, 16)[0]):
        cmd, size = struct.unpack_from("<II", d, off)
        if cmd == 2:
            so, n, st = struct.unpack_from("<III", d, off + 8)
            for i in range(n):
                sx, ty, _se, desc, val = struct.unpack_from("<IBBHQ", d, so + 16 * i)
                if not ty & 0xE0 and ty & 0x0E == 0x0E and not desc & 0x200 and not re.match(r"ltmp\d+$", common._cstr(d, st + sx)):
                    out.add(base + val)             # 0x200: .alt_entry, stays with the code above it
        off += size
    return sorted(out)


# ------------------------------------------------------------------ instructions
REG = re.compile(r"(?<![\w.])(?:([xw])(\d+|zr)|(w?sp)|([bhsdqvz])(\d+)(?:\.(\d*)([bhsdq]))?)\b(?:\[(\d+)\])?")
RNG = re.compile(r"([vz])(\d+)(\.\w+)?\s*-\s*[vz](\d+)(?:\.\w+)?")
WIDTH = dict(b=1, h=2, s=4, d=8, q=16)
ATOM = re.compile(r"^(ld(add|set|clr|eor|[su]max|[su]min)|swp)(al|a|l)?[bh]?$")
STORE = re.compile(r"^(st(?!g$)|prf|cmp|cmn|tst|ccm|fcmp|fccmp|cbn?z|tbn?z|msr|sys|dc$|ic$|at$|tlbi|ptest|cterm|wfet|wfit|cb[bh]?[a-z]{2}$)")
STX = re.compile(r"^stl?x[rp][bh]?$")
RMW = re.compile(r"^(movk|bfi|bfxil|bfm|bfc|fml[as]\w*|bf(dot|mm|ml)\w*|ml[as]|[su]ml[as]l\w*|[su]{1,2}dot|[su]{1,2}mmla|bsl\w*|bit|bif|tbx|"
                 r"s[lr]i|[su]r?sra|[su]aba\w*|[su]adalp|suqadd|usqadd|aes[ed]|sha\w+|sqr?dml[as]\w*|fcmla|fcadd|\w+n2|"
                 r"(pac|aut)[id][ab]z?|xpac[id]|inc[bhwdp]|dec[bhwdp]|[su]q(inc|dec)\w+|cpy\w+|set[pgme]\w+)$")
FW = re.compile(r"^(adds|subs|ands|bics|adcs|sbcs|negs|ngcs|cmp|cmn|tst|ccm[pn]|fcc?mpe?|cfinv|rmif|setf\d+|ptest|ptrues|while\w+|"
                r"rdffrs|brk\w+s|orrs|eors|nots|nands|nors|orns|cterm\w+|xaflag|axflag|n?match|cmp\w\w|cpyf?p\w*|setg?p\w*)$")
FR = re.compile(r"^(b\.\w+|bc\.\w+|cs(el|inc|inv|neg|etm?)|cinc|cinv|cneg|fcsel|ccm[pn]|fccmpe?|adcs?|sbcs?|ngcs?|cfinv|rmif|"
                r"xaflag|axflag|cpyf?[me]\w*|setg?[me]\w*)$")
ZERO = re.compile(r"^(eor|sub|subs|bic|cmeq|cmhs|cmge|fsub)$")


@functools.lru_cache(None)
def split_ops(s):
    out, depth, cur = [], 0, ""
    for c in s:
        depth += (c in "[{(") - (c in "]})")
        if c == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += c
    return out + [cur.strip()] if cur.strip() else out


@functools.lru_cache(None)
def regs_in(op):
    """-> [(reg, reads or writes upper half, bytes, spelled, element or None)], xzr kept as None."""
    def expand(m):
        a, b = int(m.group(2)), int(m.group(4))
        return ", ".join("%s%d%s" % (m.group(1), i % 32, m.group(3) or "") for i in range(a, a + (b - a) % 32 + 1))
    out = []
    for m in REG.finditer(RNG.sub(expand, op)):
        if m.group(1):
            out.append((None if m.group(2) == "zr" else "x" + m.group(2), False, 8 if m.group(1) == "x" else 4, m.group(0), None))
        elif m.group(3):
            out.append(("sp", False, 8, m.group(0), None))
        else:
            k, n, cnt, w, el = m.group(4), m.group(5), m.group(6), m.group(7), m.group(8)
            size = WIDTH.get(k) or (16 if k == "z" or not cnt or not w else int(cnt) * WIDTH[w])
            hi = size > 8
            if el is not None:
                size = WIDTH.get(w, 0)
                hi = int(el) * size >= 8
            out.append(("v" + n, hi, size, m.group(0), el))
    return out


@functools.lru_cache(None)
def imm(s):
    m = re.fullmatch(r"#?(-?(?:0x[0-9a-fA-F]+|\d+))(?:,?\s*lsl #(\d+))?", s.strip())
    return int(m.group(1), 0) << int(m.group(2) or 0) if m else None


class Insn:
    __slots__ = ("addr", "text", "mn", "ops", "rd", "wr", "fr", "fw", "kind", "target", "mem", "data", "rel", "x18", "idx64")


def decode(addr, text, rel):
    i = Insn()
    i.addr, i.text, i.rel, i.target, i.mem, i.data, i.idx64 = addr, text, rel, None, None, [], None
    mn, _, rest = text.partition(" ")
    i.mn = mn = mn.lower()
    i.ops = ops = split_ops(rest)
    i.x18 = bool(re.search(r"\b[xw]18\b", rest))
    i.fr, i.fw = bool(FR.match(mn)), bool(FW.match(mn))
    rd, wr = [], []         # (reg, upper?) ; upper: None = low only, True = both, "only" = only the upper half
    i.rd, i.wr, i.kind = rd, wr, "seq"
    if mn == "mrs" and "NZCV" in rest.upper():
        i.fr = True
    if mn == "msr" and "NZCV" in rest.upper():
        i.fw = True

    def add(lst, r):
        if r[0]:
            lst.append((r[0], "only" if r[4] is not None and r[1] else r[1]))
    if mn == "b" or mn.startswith(("b.", "bc.")) or re.match(r"^(cbn?z|tbn?z|cb[bh]?(gt|ge|hi|hs|eq|ne|lt|lo))$", mn):
        i.kind = "b" if mn == "b" else "bcond"
        i.target = imm(ops[-1])
    elif mn == "bl":
        i.kind, i.target = "bl", imm(ops[0])
    elif re.match(r"^blr", mn):
        i.kind = "blr"
    elif re.match(r"^ret", mn) or mn in ("eret",):
        i.kind = "ret"
    elif re.match(r"^bra?[abz]*$", mn) and mn != "brk":
        i.kind = "br"
    elif mn in ("brk", "udf", "hlt"):
        i.kind = "stop"
    elif mn == "svc":
        i.kind = "svc"
    if i.kind != "seq":
        for o in (ops[:-1] if i.target is not None else ops):
            for r in regs_in(o):
                add(rd, r)
        return i
    if mn in ("smstart", "smstop"):
        if rest.strip().lower() != "za":
            wr += [(v, True) for v in VR]
        return i
    mem = next((k for k, o in enumerate(ops) if o.startswith("[")), None)
    if mem is not None and not mn.startswith(("cpy", "set")):
        m = re.match(r"\[([^\]]*)\](!?)", ops[mem])
        parts = split_ops(m.group(1))
        b = regs_in(parts[0])
        for r in regs_in(m.group(1)):
            add(rd, r)
        if b:
            off, mode = 0, "pre" if m.group(2) else ""
            if len(parts) > 1:
                off = imm(parts[1])
                if off is None or len(parts) > 2:
                    off = None
                x = regs_in(parts[1])
                if x and x[0][2] == 8 and x[0][0] and not (len(parts) > 2 and "xt" in parts[2]):
                    i.idx64 = x[0][0]
            if len(ops) > mem + 1:
                mode, off = "post", 0
                for r in regs_in(ops[mem + 1]):
                    add(rd, r)
            i.mem = (b[0][0], off, mode, imm(ops[mem + 1]) if mode == "post" else off)
        regs = [regs_in(o) for o in ops[:mem]]
        flat = [r for x in regs for r in x]
        partial = any(re.search(r"\}\s*\[\d+\]", o) for o in ops[:mem])
        el = next((int(re.search(r"\}\s*\[(\d+)\]", o).group(1)) for o in ops[:mem] if re.search(r"\}\s*\[\d+\]", o)), 0)
        if mn.startswith("prf"):
            return i
        if ATOM.match(mn):
            add(rd, flat[0])
            add(wr, flat[1])
        elif mn.startswith("casp"):
            for k, r in enumerate(flat):
                add(rd, r)
                if k < 2:
                    add(wr, r)
        elif mn.startswith("cas"):
            add(rd, flat[0])
            add(rd, flat[1])
            add(wr, flat[0])
        elif STX.match(mn):
            add(wr, flat[0])
            for r in flat[1:]:
                add(rd, r)
        elif mn.startswith("st"):
            for r in flat:
                if partial:
                    w = re.search(r"\.([bhsd])", r[3])
                    rd.append((r[0], "only" if el * WIDTH[w.group(1)] >= 8 else False))
                else:
                    add(rd, r)
            i.data = ("st", flat if not partial and not re.match(r"st[234]$", mn) else [])
        elif mn.startswith("ld") or mn.startswith("ldr"):
            for r in flat:
                if partial:
                    w = re.search(r"\.([bhsd])", r[3])
                    wr.append((r[0], "only" if el * WIDTH[w.group(1)] >= 8 else "low"))
                elif r[0]:
                    wr.append((r[0], True))
            full = not partial and not re.match(r"ld[234]", mn) and not mn.startswith(("ldrs", "ldp s", "ldpsw", "ldurs", "ld1r"))
            i.data = ("ld", flat if full else [(r[0], r[1], 0, r[3], r[4]) for r in flat])
        else:
            for r in flat:
                add(rd, r)
        if i.mem and i.mem[2] and i.mem[0] != "sp":
            wr.append((i.mem[0], False))
        return i
    allr = [regs_in(o) for o in ops]
    if STORE.match(mn) or not ops:
        for x in allr:
            for r in x:
                add(rd, r)
        if re.match(r"^(pac|aut)i[ab]sp|^xpaclri|^(pac|aut)i[ab]1716", mn):
            pass
        return i
    if mn.startswith(("cpy", "set")) and mem is not None:
        for x in allr:
            for r in x:
                add(rd, r)
                add(wr, r)
        return i
    d = ops[0]
    for k, x in enumerate(allr):
        for j, r in enumerate(x):
            if k == 0:
                if j and "[" in d or d.startswith("za"):
                    add(rd, r)
                elif r[4] is not None:              # ins: one element, the rest stays
                    wr.append((r[0], "only" if r[1] else "low"))
                elif r[0]:
                    wr.append((r[0], True if r[0][0] == "v" else False))
                    if RMW.match(mn):
                        add(rd, r)
            else:
                add(rd, r)
    if len(ops) == 3 and ops[1] == ops[2] and ZERO.match(mn):
        del rd[:]
    if len(ops) > 1 and re.match(r"(add|sub)$", mn) and len(ops) >= 3 and len(allr[2]) == 1 and allr[0][0][2] == 8 \
            and allr[2][0][2] == 8 and not (len(ops) > 3 and "xt" in ops[3]) and mn == "add":
        i.idx64 = allr[2][0][0]
    return i


# ------------------------------------------------------------------ program
class Prog:
    def __init__(self, os_):
        self.os = os_
        self.sects, self.insns, self.loc, self.rows = [], {}, {}, set()
        self.glob, self.name, self.named, self.undef = {}, {}, {}, set()
        self.globs, self.taken, self.norows_ok, self.files = set(), set(), [], []
        self.have_rows, self.soft = True, set()
        self.atoms, self.contract, self.byname, self.shared, self.notes, self.tables = [], {}, {}, {}, [], {}

    def is_code(self, a):
        return a in self.insns and (a in self.rows or a in self.soft or not self.rows or a >> 28 in self.norows_ok
                                    or self.insns[a].mn == "nop")

    def sect(self, a):
        for s in self.sects:
            if s.addr <= a < s.addr + max(1, len(s.data)):
                return s

    def cstr(self, a):
        s = self.sect(a)
        if s is None:
            return None
        e = s.data.find(b"\0", a - s.addr)
        return s.data[a - s.addr:e].decode("utf-8", "replace") if e >= 0 else None

    def table(self, base, at, size, signed, shift):
        """Targets of a jump table of `label - base` entries: read until an entry is no address of code."""
        key = (base, at, size, signed, shift)
        if key in self.tables:
            return self.tables[key]
        s, out = self.sect(at), []
        while s and at + size <= s.addr + len(s.data) and not (at in self.rows and self.is_code(at)) and len(out) < 4096:
            n = s.diff.get(at)
            if n is None:
                n = int.from_bytes(s.data[at - s.addr:at - s.addr + size], "little", signed=signed)
            t = base + (n << shift)
            if t & 3 or not self.is_code(t) or t not in self.insns:
                break
            out.append(t)
            at += size
        self.tables[key] = sorted(set(out))
        return self.tables[key]

    def ptr(self, a):
        """The relocated pointer stored at a."""
        s = self.sect(a)
        r = s.rel.get(a) if s else None
        return self.resolve(r) if r else None

    def resolve(self, r):
        n, t, _ = r
        return t if t is not None else self.glob.get(n)

    def where(self, a):
        if a in self.loc:
            return self.loc[a]
        s = self.sect(a)
        best = max((x for x in self.name if x <= a and s and x >= s.addr), default=None)
        f = self.files[(a >> 28) - 1]
        return f, 0, "%s+0x%x" % (self.name[best], a - best) if best is not None else "+0x%x" % (a - (s.addr if s else 0))

    def fname(self, a):
        return self.name.get(a) or "line %s" % (self.where(a)[1] or self.where(a)[2])


def x86_source(text):
    t = re.sub(r"(//|#\s|;).*", "", text)
    return bool(re.search(r"\.intel_syntax|\.code64|%[re][abcd]x|%[re][sd]i|\b(rax|rbx|rcx|rdx|rsp|rbp|rdi|rsi|eax|edi)\b", t))


NOX86 = "lint reads AArch64 only, %s is x86-64. For x86-64 use `mc race` (its ABI canaries catch clobbers) and `mc words`"
MARCH = ["armv9.6-a+sme2+sve2p1", "armv9.4-a+sme2+sve2", "armv9-a+sve2", "armv8.5-a"]


def guess_os(text):
    if re.search(r"@(GOT)?PAGE|\.zerofill|__TEXT|__DATA|svc\s+#0x80|^\s*bl\s+_|\.subsections_via|^\.globl\s+_(?!start)", text, re.M):
        return "darwin"
    if re.search(r":lo12:|:got:|^\s*\.type\s|@function|svc\s+#0\b|\.note\.GNU", text, re.M):
        return "linux"
    if re.search(r"\.seh_|\.def\s", text):
        return "windows"
    return host()["os"]


def add_source(P, path, idx, extra=()):
    base = idx + 1 << 28
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    if x86_source(text):
        die(NOX86 % path)
    cc = find_tool("clang")
    if not cc:
        die("lint needs clang. Fix: " + common._install_hint())
    with tempfile.TemporaryDirectory(prefix="mc-lint-") as d:
        obj, err = d + "/a.o", ""
        full = os.path.abspath(path)
        for m in MARCH:
            r = sh([cc, "-target", triple("arm64", P.os), "-march=" + m, "-g", "-I", os.path.dirname(full), *extra, "-c", full, "-o", obj],
                   cwd=os.path.dirname(full))
            if r.returncode == 0:
                break
            err = err or r.stderr
            if not re.search(r"march|unsupported arg|invalid arch", r.stderr):
                err = r.stderr
                break
        else:
            r = None
        if not r or r.returncode:
            die("%s does not assemble for arm64 %s (%s):\n%s" % (path, P.os, "give the folder with -I" if "find include file" in err else "try --os"
                if re.search(r"unknown directive|unsupported|@(GOT)?PAGE|:lo12:|:got|unexpected token in '\.section'|relocation", err) else "clang says", "\n".join(err.strip().splitlines()[:12])))
        with open(obj, "rb") as f:
            data = f.read()
        sects, syms = read_obj(data, base)
        P.atoms += atom_starts(data, base)
        rows = line_rows(obj, full)
    P.sects += sects
    for n, a, g in syms:
        if a is None:
            if n:
                P.undef.add(n)
            continue
        if not n or re.match(r"^(ltmp\d+$|l?L|\$)", n):
            continue
        if g or a not in P.name:
            P.name[a] = n
        if g:
            P.glob[n] = a
            P.globs.add(a)
    text_s = [s for s in sects if s.code]
    for s in text_s:
        load_code(P, s)
    if rows is None:
        P.have_rows = False
    else:
        elf0 = text_s[0].addr - base if text_s and data[:4] == b"\x7fELF" else 0
        for a, f, ln in rows:
            P.loc[base + elf0 + a] = (path if f == full else os.path.relpath(f), ln, None)
            P.rows.add(base + elf0 + a)
    hand_words(P, idx + 1, path, text.splitlines())
    if ".incbin" in text:
        P.norows_ok.append(idx + 1)


def hand_words(P, f, path, src):
    """.inst and .long opcodes get no line row. Accept the gap after an instruction as code when the source says so."""
    for a in sorted(x for x in P.rows if x >> 28 == f):
        g = a + 4
        if g in P.rows or g not in P.insns or P.insns[a].kind in ("b", "br", "ret", "stop"):
            continue
        ln = P.loc[a][1]
        here = re.sub(r"//.*", "", src[ln - 1]) if P.loc[a][0] == path and ln <= len(src) else ""
        k, n = ln, 0
        while k < len(src):
            t = re.sub(r"//.*", "", src[k]).strip()
            t = re.sub(r"^[\w.$]+:\s*", "", t)
            if re.match(r"\.(inst|long|word)\s+0x[0-9a-fA-F]{7,8}\b", t):
                for _ in t.split(","):
                    P.loc[g], n, g = (path, k + 1, None), n + 1, g + 4
                    P.soft.add(g - 4)
            elif t:
                break
            k += 1
        if not n and not re.match(r"\s*([\w.$]+:\s*)?[a-z]", here):
            continue
        while not n and g in P.insns and g not in P.rows:       # a macro body: trust words that decode
            if P.insns[g].mn in ("udf", ".inst"):
                break
            P.loc[g] = P.loc[a]
            P.soft.add(g)
            g += 4


def load_code(P, s):
    for a, _b, t in common.disassemble(s.data, "arm64", s.addr):
        if not t.startswith(".byte"):
            P.insns[a] = decode(a, t, s.rel.get(a))


def line_rows(obj, full):
    tool = find_tool("dwarfdump") or find_tool("llvm-dwarfdump")
    if not tool:
        print("mc lint: no llvm-dwarfdump, findings carry symbol+offset instead of lines", file=sys.stderr)
        return None
    out = sh([tool, "--debug-line", obj]).stdout
    dirs, files, rows, cur = {}, {}, [], None
    v5 = bool(re.search(r"version: 5", out))
    for ln in out.splitlines():
        m = re.match(r'include_directories\[\s*(\d+)\] = "(.*)"', ln)
        if m:
            dirs[int(m.group(1))] = m.group(2)
        m = re.match(r"file_names\[\s*(\d+)\]", ln)
        if m:
            cur = int(m.group(1))
        m = re.match(r'\s+name: "(.*)"', ln)
        if m and cur is not None:
            files[cur] = [m.group(1), 0]
        m = re.match(r"\s+dir_index: (\d+)", ln)
        if m and cur in files:
            files[cur][1] = int(m.group(1))
        m = re.match(r"0x([0-9a-f]+)\s+(\d+)\s+\d+\s+(\d+)\s", ln)
        if m and "end_sequence" not in ln:
            rows.append((int(m.group(1), 16), int(m.group(3)), int(m.group(2))))
    here = os.path.dirname(full)

    def path(i):
        n, di = files.get(i, [full, 0])
        p = os.path.join(here, dirs.get(di, "") if v5 or di else "", n)
        return full if os.path.basename(p) == os.path.basename(full) else os.path.normpath(p)
    return [(a, path(f), l) for a, f, l in rows]


def add_listing(P, path, idx, arch):
    from . import cmd_words
    r = cmd_words.load(path, arch)
    if r["arch"] != "arm64":
        die(NOX86 % path)
    lines, bad = cmd_words.failures(r, path)
    if bad:
        print("\n".join(lines))
        die("%s: words do not match their intents, fix that first (mc words %s)" % (path, path), 1)
    base = idx + 1 << 28
    s = Sect()
    s.name, s.addr, s.data, s.code, s.rel, s.diff = "text", base + (r["base"] & 0xFFF), r["code"], True, {}, {}
    P.sects.append(s)
    load_code(P, s)
    labels = set(cmd_words.LABELS)
    inside = {}
    for it in r["items"]:
        a = it.addr - r["base"] + s.addr
        if it.kind == "insn":
            P.loc[a] = (path, it.line, None)
            P.rows.add(a)
            inside[it.addr] = a
        else:
            for x in range(a, a + it.size, 4):
                P.insns.pop(x, None)
    calls = {P.insns[a].target for a in inside.values() if P.insns[a].kind == "bl"}
    jumps = {i.target for i in (P.insns[a] for a in inside.values()) if i.kind in ("b", "bcond")}
    for n, v in r["syms"].items():
        a = v - r["base"] + s.addr
        if n in labels and v in inside:
            P.name.setdefault(a, n)
            if a in calls or a not in jumps:
                P.glob.setdefault(n, a)
                P.globs.add(a)


# ------------------------------------------------------------------ contracts
class Contract:
    __slots__ = ("returns", "clobbers", "takes", "noreturn", "at")

    def __init__(self, at):
        self.returns, self.clobbers, self.takes, self.noreturn, self.at = None, None, set(), False, at


VERBS = "global|returns|clobbers|takes|noreturn"


def reg_list(text):
    """"x19-x28, d8, flags" -> register names of the dataflow, or None."""
    out = set()
    for w in re.split(r"[,\s]+", re.sub(r"\(.*", "", text).strip()):
        m = re.fullmatch(r"([xwvqdsz])(\d+)(?:-([xwvqdsz])(\d+))?", w)
        if w in ("flags", "nzcv"):
            out.add("nzcv")
        elif m and (m.group(3) or m.group(1)) == m.group(1) and int(m.group(2)) <= int(m.group(4) or m.group(2)) < (31 if m.group(1) in "xw" else 32):
            for k in range(int(m.group(2)), int(m.group(4) or m.group(2)) + 1):
                r = ("x" if m.group(1) in "xw" else "v") + str(k)
                out.add(r)
                if r in UP and m.group(1) in "vqz":
                    out.add(UP[r])
        else:
            return None
    return out


def read_contracts(P, f, path, text, inc=(), depth=0):
    """`lint: global REGS` for the file, `lint: returns|clobbers|takes REGS` and `lint: noreturn` for the next label or for `NAME:`."""
    src = text.splitlines()
    lines = {}
    if not depth:
        for a in sorted(P.insns):
            if a >> 28 == f and a in P.loc and P.loc[a][0] == path:
                lines.setdefault(P.loc[a][1], a)
    for k, ln in enumerate(src, 1):
        m = re.match(r'\s*\.include\s+"([^"]+)"', ln)
        if m and depth < 4:
            for d in (os.path.dirname(os.path.abspath(path)), *inc):
                p = os.path.join(d, m.group(1))
                if os.path.isfile(p):
                    with open(p, encoding="utf-8", errors="replace") as h:
                        read_contracts(P, f, p, h.read(), inc, depth + 1)
                    break
        m = re.search(r"(?://|/\*|#|;)(.*?)\blint:\s*(.*)", ln)
        if not m or re.match(r"ok\b", m.group(2)):
            continue
        if m.group(1).strip() and not re.match(r"(?:[\w.$]+:\s*)?(?:%s)\b" % VERBS, m.group(2)):
            continue                                # prose with the word in it
        for clause in m.group(2).replace("*/", "").split(";"):
            c = re.match(r"\s*(?:([\w.$]+):\s*)?(%s)\b\s*(.*)$" % VERBS, clause)
            regs = reg_list(c.group(3)) if c and c.group(2) != "noreturn" else set()
            if not c or regs is None:
                P.notes.append((path, k, "cannot read `%s`. Forms: global REGS, returns REGS, clobbers REGS, takes REGS, noreturn, each also as NAME: ...; "
                                "REGS like x19-x28, d8, flags" % clause.strip()))
                continue
            name, verb = c.group(1), c.group(2)
            if verb == "global":
                P.shared.setdefault(f, set()).update(regs)
                continue
            if name:
                con = P.byname.setdefault((f, name), Contract((path, k)))
            elif verb == "noreturn" and re.match(r"[_a-zA-Z]", re.sub(r"\(.*", "", c.group(3)).strip()):
                for n in re.findall(r"[\w.$]+", re.sub(r"\(.*", "", c.group(3))):
                    P.byname.setdefault((f, n), Contract((path, k))).noreturn = True
                continue
            else:
                j = k if re.match(r"\s*[\w.$\"]+:", ln) else next((n for n in range(k + 1, len(src) + 1) if re.match(r"\s*[\w.$\"]+:", src[n - 1])), None)
                skipped = [n for n in range(k + 1, j or k) if re.match(r"\s*[a-z]", src[n - 1])]
                at = min((n for n in lines if j and n >= j), default=None)
                if at is None or skipped or depth:
                    P.notes.append((path, k, "`%s` stands above no routine: put it right above the label, or write NAME: %s" % (verb, clause.strip())))
                    continue
                con = P.contract.setdefault(lines[at], Contract((path, k)))
            if verb == "noreturn":
                con.noreturn = True
            elif verb == "takes":
                con.takes |= regs
            else:
                setattr(con, verb, (getattr(con, verb) or set()) | regs)


def bind_names(P):
    """A `NAME:` contract goes to the routine of that name in its own file, else to the global one of another file, else to an external call."""
    called = {i.rel[0] for i in P.insns.values() if i.rel}
    for (f, n), c in list(P.byname.items()):
        at = [a for a, x in P.name.items() if x == n and a in P.insns and (a >> 28 == f or a in P.globs)]
        a = min(at, key=lambda a: (a >> 28 != f, a), default=None)
        if a is None:
            P.byname.setdefault(n, c)
            if n not in called:
                P.notes.append((*c.at, "no routine here is named %s, and nothing calls one" % n))
            continue
        old = P.contract.setdefault(a, c)
        if old is not c:                            # it has one above its label too: both count
            old.noreturn |= c.noreturn
            old.takes |= c.takes
            for verb in ("returns", "clobbers"):
                if getattr(c, verb) is not None:
                    setattr(old, verb, (getattr(old, verb) or set()) | getattr(c, verb))


# ------------------------------------------------------------------ dataflow
class State:
    __slots__ = ("o", "v", "m")

    def copy(self):
        s = State()
        s.o, s.v, s.m = dict(self.o), dict(self.v), dict(self.m)
        return s


def entry_state(takes=()):
    s = State()
    s.o = dict(ORIG0, sp=DEF)
    for r in takes:
        s.o[r] = fs([A])
    s.v = {r: ("o", r) for r in ALL}
    s.v["sp"] = ("s", 0)
    s.m = {}
    return s


def jval(a, b):
    if a == b:
        return a
    if a == U or b == U:
        return U
    if a and b and a[0] == b[0] == "r":
        return ("r", min(a[1], b[1]), max(a[2], b[2]))
    return None


def rng(v):
    if v and v[0] == "c" and 0 <= v[1] < 1 << 31:
        return v[1], v[1]
    return v[1:] if v and v[0] == "r" else None


class Summary:
    """reg -> 'kept' | 'set' | 'dead' at return, plus registers needed from the caller."""
    def __init__(self):
        self.out = None
        self.thru = set()           # registers that some path hands back as they came
        self.need = {}
        self.returns = True


class Func:
    def __init__(self, P, entry, strict):
        self.P, self.entry, self.strict = P, entry, strict


class Lint:
    def __init__(self, P, nohost=False):
        self.P = P
        self.sum = {}
        self.found = {}
        self.seen = set()
        self.entries, self.strict = set(), set()
        self.wish = {}              # local callee -> registers its callers read after it, for --contracts

    def private(self, e):
        return e not in self.P.globs and e not in self.P.taken

    def allowed(self, e):
        """Registers this routine may hand back changed, by its contract or by the shared state of its file."""
        c = self.P.contract.get(e)
        return (c.returns or set() if c else set()) | (self.P.shared.get(e >> 28, set()) if self.private(e) else set())

    # -------- findings
    def hit(self, sev, code, a, msg, key=None):
        k = (code,) + (key if key is not None else (a, msg))
        if k not in self.found:
            self.found[k] = (sev, code, a, msg)

    # -------- targets
    def callee(self, i):
        """-> (local address or None, external name or None)"""
        if i.rel:
            t = self.P.resolve(i.rel)
            return (t, None) if t is not None and t in self.P.insns else (None, i.rel[0] or "?")
        return (i.target, None) if i.target in self.P.insns else (None, "?")

    def find_entries(self):
        P = self.P
        called = set()
        for a, i in P.insns.items():
            if i.kind == "bl":
                t, _ = self.callee(i)
                if t is not None:
                    called.add(t)
            elif i.rel and i.kind not in ("b", "bcond"):
                t = P.resolve(i.rel)
                if t in P.insns and t in P.name:
                    P.taken.add(t)
            elif i.mn == "adr" and i.ops and imm(i.ops[-1]) in P.name and imm(i.ops[-1]) in P.insns:
                P.taken.add(imm(i.ops[-1]))
        for s in P.sects:
            if not s.code:
                for r in s.rel.values():
                    t = P.resolve(r)
                    if t in P.insns and "unwind" not in s.name and "eh_frame" not in s.name:
                        P.taken.add(t)
        ok = lambda a: a in P.rows or not P.have_rows or (a >> 28) in P.norows_ok
        roots = {a for a in P.globs | P.taken if a in P.insns and ok(a)}
        starts = {a for a, n in P.name.items() if n in ("_start", "start", "_main", "main") and a in P.insns and ok(a)}
        roots |= starts
        for f in range(1, len(P.files) + 1):
            mine = [a for a in P.insns if a >> 28 == f]
            if mine and not any(a >> 28 == f for a in roots):
                roots.update([a for a in sorted(mine) if ok(a)][:1])
        jumped = {self.callee(i)[0] for i in P.insns.values() if i.kind in ("b", "bcond")}
        self.entries = roots | called | {a for a in P.contract if a in jumped}
        for a, c in P.contract.items():
            if a not in self.entries and a not in P.name:
                P.notes.append((*c.at, "this contract stands above a label that nothing calls"))
        self.strict = set(roots)

    # -------- transfer
    def step(self, i, st, rec):
        """One non-branching instruction or the body of a call. Changes st."""
        P, v, o = self.P, st.v, st.o
        mn, ops = i.mn, i.ops
        sp = v["sp"]
        if rec:
            for r, up in i.rd:
                if r != "sp":
                    if up != "only":
                        rec.use(r, i, st)
                    if up and r in UP and not (mn == "mov" and r in (i.rd[0][0], ) and len(i.rd) == 1 and "[" not in i.text):
                        rec.use(UP[r], i, st)
            if i.fr:
                rec.use("nzcv", i, st)
            if i.mem and i.mem[0] == "sp" and sp and sp[0] == "s":
                k = sp[1] + (i.mem[1] or 0 if i.mem[2] == "pre" else 0)
                if k % 16 and sp[1] % 16 == 0 or sp[1] % 16:
                    self.hit("error", "sp-align", i.addr, "sp is entry%+d here, not 16-byte aligned: an access through it faults" % k,
                             (rec.f.entry,))
            if i.idx64 and v.get(i.idx64) and v[i.idx64][0] == "n":
                w = P.where(v[i.idx64][1])
                self.hit("info", "neg-index", i.addr, "w%s (line %s) can be negative and is used zero-extended in a 64-bit address"
                         % (i.idx64[1:], w[1] or w[2]))
        val = self.value(i, st)
        addr = None
        if i.mem:
            b, off, mode, delta = i.mem
            bv = v.get(b)
            if mode == "pre" and bv and bv[0] == "s" and off is not None:
                bv = ("s", bv[1] + off)
                off = 0
            if bv and bv[0] == "s" and off is not None:
                addr = bv[1] + off
            if i.data:
                kind, regs = i.data
                at = addr
                loaded = []
                for r, _up, size, _s, _e in regs:
                    if kind == "st":
                        k = None if at is None else st.m.get(at // 8 * 8)
                        if k and k[0] == "o" and b not in ("sp", "x29"):
                            pass                        # a walking pointer is only exact on the first pass: keep the save slot
                        elif at is not None:
                            if size >= 8 and at % 8 == 0:
                                st.m[at] = ("c", 0) if r is None else v.get(r)
                                if size == 16:
                                    st.m[at + 8] = v.get(UP.get(r))
                            else:
                                st.m[at // 8 * 8] = None
                    else:
                        x = h = None
                        if bv == U or (b == "sp" and at is None):
                            x = h = U
                        elif at is not None and size >= 8 and at % 8 == 0:
                            x = st.m.get(at)
                            h = st.m.get(at + 8) if size == 16 else None
                        elif bv and bv[0] == "a" and i.mem[1] is None and not i.mem[2] and re.match(r"ldr(sw|s?h|s?b)?$", mn):
                            x = ("t", bv[1], {"b": 1, "h": 2}.get(mn[-1], 4), "s" in mn or mn == "ldr")
                        elif i.rel and not i.rel[2] and len(regs) == 1:
                            t = P.resolve(i.rel)
                            x = ("m", t) if t is not None and size == 8 else None
                        elif i.rel and i.rel[2] == 2:
                            x = ("tlv",)
                        elif bv == ("tlv",):
                            x = ("g", "_tlv_get_addr")
                        elif i.rel and i.rel[2]:
                            t = P.resolve(i.rel)
                            x = ("a", t, True) if t is not None else ("g", i.rel[0])
                        elif mn.startswith(("ldrb", "ldurb", "ldarb")):
                            x = ("r", 0, 255)
                        elif mn.startswith(("ldrh", "ldurh")):
                            x = ("r", 0, 65535)
                        elif re.match(r"ldu?rs[bh]$", mn) and _s[0] == "w":
                            x = ("n", i.addr)
                        loaded.append((r, x, h))
                    if at is not None:
                        at += size
                for r, x, h in loaded:
                    if r:
                        v[r] = x
                        o[r] = DEF
                        if r in UP:
                            v[UP[r]] = h
                            o[UP[r]] = DEF
                done = {r for r, _, _ in loaded}
            else:
                done = set()
        else:
            done = set()
        for r, up in i.wr:
            if r in done:
                continue
            if up != "only":
                o[r] = DEF
                v[r] = val if r != "sp" else (val if val and val[0] == "s" else U)
            else:
                if r not in UP:
                    v[r] = None
            if r in UP and up and up != "low":
                o[UP[r]] = DEF
                v[UP[r]] = None
            if r == "sp" and rec and mn == "mov":
                rec.resets = True
        if i.mem and i.mem[2]:
            b, off, mode, delta = i.mem
            bv = v.get(b) if b == "sp" or b not in done else None
            nv = ("s", bv[1] + delta) if bv and bv[0] == "s" and delta is not None else U if bv == U or b == "sp" else None
            v[b] = nv
            if b != "sp":
                o[b] = DEF
        if i.fw:
            o["nzcv"], v["nzcv"] = DEF, None
        n = v["sp"]
        if sp and n and sp[0] == n[0] == "s" and n[1] > sp[1]:
            for k in [k for k in st.m if k < n[1]]:
                del st.m[k]

    def value(self, i, st):
        """Abstract result of a register-to-register instruction."""
        mn, ops, v = i.mn, i.ops, st.v
        if not ops or not i.wr or i.mem:
            return None
        dst = regs_in(ops[0])
        if not dst:
            return None
        w = dst[0][2] == 4 and dst[0][3][0] == "w" and dst[0][3] != "wsp"
        gp = dst[0][3][0] in "xw" or dst[0][0] == "sp"
        src = [regs_in(x) for x in ops[1:]]
        sv = [(("c", 0) if x[0][0] is None else v.get(x[0][0])) if len(x) == 1 else None for x in src]
        k = [imm(x) for x in ops[1:]]
        if w:
            sv = [x if x is None or x[0] in "crn" else None for x in sv]
        M = 0xFFFFFFFF if w else (1 << 64) - 1

        def const(n):
            n &= M
            return ("n", i.addr) if w and n >> 31 else ("c", n)
        if re.match(r"^((pac|aut)[id][ab]z?|xpac[id])$", mn):
            return v.get(dst[0][0])
        if mn == "fmov" and len(ops) == 2 and src[0]:
            return sv[0] if dst[0][2] == 8 and src[0][0][2] == 8 else None
        if not gp:
            return None
        if mn in ("adr", "adrp"):
            if i.rel:
                t = self.P.resolve(i.rel)
                return None if t is None or i.rel[2] else ("a", t, True) if mn == "adr" else ("p", t)
            return ("a", k[0], True) if mn == "adr" and k[0] is not None else None
        if mn == "mov":
            if k[0] is not None:
                if i.fr:
                    return None
                return const(k[0])
            return sv[0]
        if mn == "movk" and v.get(dst[0][0]) and v[dst[0][0]][0] == "c":
            m = re.match(r"#(\S+?)$", ops[1])
            s = int(re.search(r"\d+", ops[2]).group()) if len(ops) > 2 else 0
            n = v[dst[0][0]][1]
            return const(n & ~(0xFFFF << s) | int(m.group(1), 0) << s) if m else None
        if mn in ("add", "adds", "sub", "subs") and len(ops) >= 3:
            a = sv[0]
            sub = mn.startswith("sub")
            if k[1] is not None:
                n = k[1] << (int(ops[3][5:]) if len(ops) > 3 and ops[3].startswith("lsl #") else 0)
            else:
                if len(ops) > 3 and not (ops[3] == "lsl #0"):
                    n = None
                else:
                    n = sv[1][1] if sv[1] and sv[1][0] == "c" else None
            if i.rel and not i.rel[2] and not sub:
                t = self.P.resolve(i.rel)
                return ("a", t, True) if t is not None else ("g", i.rel[0])
            s = -1 if sub else 1
            if n is not None and a:
                if a[0] == "s":
                    return ("s", a[1] + s * n)
                if a[0] == "a" and a[2]:
                    return ("a", a[1] + s * n, True)
                if a[0] == "c":
                    return const(a[1] + s * n)
                if a[0] == "n" and w:
                    return ("n", i.addr)
            if a == U:
                return U
            for t, b, sh_ in ((sv[1], a, ops[3] if len(ops) > 3 else ""), (a, sv[1], "" if len(ops) == 3 else "no")):
                if not sub and t and t[0] == "t" and len(t) == 4 and b and b[0] == "a" and sh_ != "no":
                    m = re.search(r"#(\d+)", sh_)
                    return ("j", b[1], t[1], t[2], t[3] or "sxt" in sh_, int(m.group(1)) if m else 0)
            if a and a[0] == "a" and not sub:
                return ("a", a[1], False)
            if not sub and sv[1] and sv[1][0] == "a" and k[1] is None:
                return ("a", sv[1][1], False)
            if w:
                ra, rb = rng(a), (n, n) if n is not None and n >= 0 else rng(sv[1]) if len(ops) == 3 else None
                if ra and rb:
                    lo, hi = (ra[0] - rb[1], ra[1] - rb[0]) if sub else (ra[0] + rb[0], ra[1] + rb[1])
                    if lo >= 0 and hi < 1 << 31:
                        return ("r", lo, hi)
                if sub:
                    return ("n", i.addr)
            return None
        if w and mn in ("neg", "negs", "sxtb", "sxth", "ngc"):
            return ("n", i.addr)
        if mn in ("cset", "cls"):
            return ("r", 0, 63)
        if mn == "clz":
            return ("r", 0, 32 if w else 64)
        if mn == "and" and k[1] is not None and 0 <= k[1] < 1 << 31:
            return ("r", 0, k[1])
        if mn == "lsr" and w and k[1]:
            return ("r", 0, (1 << 32 - k[1]) - 1)
        if mn == "asr" and w and sv[0] and sv[0][0] == "n":
            return ("n", i.addr)
        if mn in ("uxtb", "uxth"):
            return ("r", 0, 255 if mn == "uxtb" else 65535)
        if mn == "csel":
            a, b = sv[0], sv[1]
            if rng(a) and rng(b):
                return ("r", min(rng(a)[0], rng(b)[0]), max(rng(a)[1], rng(b)[1]))
            if a == b:
                return a
        return None

    def call(self, i, st, rec, local, ext, tail=False):
        """Effects of a call. False when it does not return."""
        o, v = st.o, st.v
        s = self.sum.get(local) if local is not None else None
        con = self.P.contract.get(local) if local is not None else self.P.byname.get(ext)
        shared = self.allowed(local) if local is not None else con.returns or set() if con else set()
        before = (dict(o), dict(v)) if con or shared else None
        if rec:
            sp = v["sp"]
            if sp and sp[0] == "s" and sp[1] % 16:
                self.hit("error", "sp-align", i.addr, "call with sp = entry%+d, not 16-byte aligned" % sp[1], (rec.f.entry,))
            if s:
                for r, sure in sorted(s.need.items()):
                    if not (tail and r == "x30"):
                        rec.use(r, i, st, local, sure)
            elif ext:
                self.ext_args(i, st, rec, ext)
        if tail and s is None:
            for r in KILLED:
                v[r] = None
        if local is None and (ext or "").lstrip("_") in NORETURN:
            return False
        if s and not s.returns or con and con.noreturn:
            return False
        if (ext or "").lstrip("_") in SPARING:
            for r in SPARING[ext.lstrip("_")]:
                o[r], v[r] = DEF if r == "x0" else fs([("K", i.addr, "abi")]), None
        elif s is None or s.out is None:
            k = fs([("K", i.addr, "abi")])
            for r in KILLED:
                o[r], v[r] = k, None
            bare = (ext or "").lstrip("_")
            known = bare != "objc_msgSend" and (bare in NARG or bare in VARI)       # returns one integer, or nothing
            for r in RESULT:
                o[r], v[r] = k if known and (r != "x0" or bare in VOID) else DEF, None
            if o["x1"] == DEF:
                o["x1"], v["x0"] = fs([("R", i.addr)]), ("ret", i.addr)
        else:
            for r, how in s.out.items():
                if r == "x30":
                    continue
                if how == "kept":
                    if r in KILLED or r in RESULT:
                        o[r] = fs(("L", i.addr) if x in (D, A) or x[0] == "L" else x for x in o[r])
                    continue
                v[r] = None
                if r in RESULT:
                    o[r] = fs([("R", i.addr)]) if r == "x1" and how == "dead" else DEF
                    if r == "x0":
                        v[r] = ("ret", i.addr)
                elif how == "dead":
                    o[r] = fs([("K", i.addr, "abi")])
                elif any(x in (D, A) or x[0] == "L" for x in o[r]):
                    o[r] = fs([("K", i.addr, "wrote")])
                else:
                    o[r] = fs([("W", i.addr)])
        if before:
            bad = fs([("K", i.addr, "contract")])
            for r in ALL:
                if r == "x30":
                    continue
                if r in shared:
                    if v[r] != before[1][r] or o[r] != before[0][r]:
                        o[r], v[r] = DEF | before[0][r] if s and r in s.thru else DEF, None
                elif con and con.clobbers is not None:
                    if r in con.clobbers or r == "nzcv":
                        o[r], v[r] = DEF if r in RESULT and con.returns is None else bad, None
                    else:
                        o[r], v[r] = before[0][r], before[1][r]
                elif con and con.returns is not None and r in RESULT and v[r] != before[1][r]:
                    o[r], v[r] = bad, None
        o["x30"], v["x30"] = DEF, None
        sp = v["sp"]
        if sp and sp[0] == "s":
            for k in [k for k in st.m if k < sp[1]]:
                del st.m[k]
        return True

    # -------- known externals
    def ext_args(self, i, st, rec, ext):
        P, v = self.P, st.v
        bare = ext[1:] if ext.startswith("_") and P.os == "darwin" else ext
        sel = None
        if bare.startswith("objc_msgSend$"):
            sel = bare[13:]
            n = 1
        else:
            n = NARG.get(bare, VARI.get(bare, (0,))[0])
            if bare == "objc_msgSend" and v["x1"] and v["x1"][0] == "m":
                t = P.ptr(v["x1"][1])
                sel = P.cstr(t) if t is not None else None
        for k in range(n):
            rec.use("x%d" % k, i, st, None, True, "argument %d of %s" % (k + 1, ext))
        if P.os != "darwin":
            return
        fixed, fmt = VARI.get(bare, (None, None))
        if sel in VSEL:
            fixed, fmt, bare = 2 + sel.count(":"), VSEL[sel], sel
            ext = "[" + sel + "]"
        if fixed is None:
            return
        sp = v["sp"]
        if not sp or sp[0] != "s":
            return
        stored = 0
        while sp[1] + 8 * stored in st.m:
            x = st.m[sp[1] + 8 * stored]
            if x and x[0] == "o" and (x[1] in CSSET or x[1] == "x30"):
                break
            stored += 1
        c = lambda r: v[r][1] if v[r] and v[r][0] == "c" else None
        want, why = None, ""
        if fmt is not None:
            a, text = v["x%d" % fmt], None
            if a and a[0] == "a" and a[2]:
                if bare == "NSLog" or sel:
                    p = P.ptr(a[1] + 16)
                    text = P.cstr(p) if p is not None else None
                else:
                    text = P.cstr(a[1])
            if text is None:
                if not stored and st.o["x%d" % fixed] == DEF:
                    self.hit("warn", "variadic", i.addr, "%s: cannot read the format, and no argument is stored at [sp]: Darwin takes "
                             "variadic arguments on the stack only" % ext)
                return
            want = conversions(text, "scanf" in bare)
            why = '"%s"' % text.replace("\n", "\\n")[:40]
        elif bare in ("open", "openat", "sem_open"):
            f = c("x%d" % (fixed - 1))
            want, why = (2 if bare == "sem_open" else 1) if f is not None and f & 0x200 else 0, "O_CREAT"
        elif bare == "fcntl":
            f = c("x1")
            want, why = (0 if f is None or f in (1, 3, 5) else 1), "cmd %s" % f
        elif bare == "ioctl":
            f = c("x1")
            want, why = (0 if f is None or f & 0xE0000000 == 0x20000000 else 1), "this request"
        else:
            want, why = 1, "the list"
        if stored < want:
            self.hit("error", "variadic", i.addr, "%s: %s needs %d stack argument%s from [sp], %d stored: Darwin never reads them from registers"
                     % (ext, why, want, "s" * (want > 1), stored))

    # -------- one function
    def run(self, f, rounds_rec=None):
        """Fixpoint. Returns in-states, exits [(insn, state)], edges, flags."""
        res = Flow(self, f)
        res.solve()
        return res


def conversions(s, scan):
    s = s.replace("%%", "")
    n = pos = 0
    for m in re.finditer(r"%(?:(\d+)\$)?([-+ #0']*)(\*|\d+)?(?:\.(\*|\d+)?)?(?:hh|h|ll|l|q|j|z|t|L)?(@|\[|[a-zA-Z])", s):
        if m.group(1):
            pos = max(pos, int(m.group(1)))
        elif scan:
            n += m.group(3) != "*"
        else:
            n += 1 + (m.group(3) == "*") + (m.group(4) == "*")
    return max(n, pos)


class Flow:
    def __init__(self, L, entry):
        self.L, self.P, self.entry = L, L.P, entry
        self.strict = entry in L.strict
        self.resets = False
        self.f = self
        self.unresolved = False

    def solve(self):
        self.full, self.exits, self.edges, self.clash, self.off = self.flow(None)
        back = self.back_edges()
        self.fwd = self.flow(back)[0] if back else self.full

    def back_edges(self):
        succ = {}
        for a, b in self.edges:
            succ.setdefault(a, []).append(b)
        back, state, stack = set(), {self.entry: 1}, [(self.entry, iter(succ.get(self.entry, ())))]
        while stack:
            a, it = stack[-1]
            b = next(it, None)
            if b is None:
                state[a] = 2
                stack.pop()
            elif state.get(b) == 1:
                back.add((a, b))
            elif b not in state:
                state[b] = 1
                stack.append((b, iter(succ.get(b, ()))))
        return back

    def can_return(self, a):
        succ, seen, todo = {}, {a}, [a]
        for x, y in self.edges:
            succ.setdefault(x, []).append(y)
        ends = {e[1] for e in self.exits}
        while todo:
            x = todo.pop()
            if x in ends:
                return True
            new = [y for y in succ.get(x, ()) if y not in seen]
            seen.update(new)
            todo += new
        return False

    def flow(self, skip):
        c = self.P.contract.get(self.entry)
        ins = {self.entry: entry_state(c.takes if c else ())}
        work, exits, edges, clash, off = [self.entry], {}, set(), {}, set()
        queued = {self.entry}
        n = 0
        while work:
            a = heapq.heappop(work)
            queued.discard(a)
            n += 1
            if n > 400000:
                die("%s: dataflow does not settle, please report this file" % self.P.fname(self.entry))
            succ, ex = self.succ(a, ins[a].copy(), None)
            exits[a] = ex
            for b, st in succ:
                if b not in self.P.insns:
                    off.add(a)
                    continue
                edges.add((a, b))
                if skip and (a, b) in skip:
                    continue
                old = ins.get(b)
                if old is None:
                    ins[b] = st.copy()
                elif not self.join(old, st, b, a, clash):
                    continue
                if b not in queued:
                    queued.add(b)
                    heapq.heappush(work, b)
        return ins, [e for x in exits.values() for e in x], edges, clash, off

    @staticmethod
    def join(a, b, at, frm, clash):
        ch = False
        if a.o != b.o:
            for r, x in b.o.items():
                if a.o[r] != x:
                    u = a.o[r] | x
                    if u != a.o[r]:
                        a.o[r], ch = u, True
        if a.v != b.v:
            for r, x in b.v.items():
                y = a.v[r]
                if x != y:
                    z = jval(y, x)
                    if z and z[0] == "r" and z != y:        # widen, ranges must not climb one step per round
                        z = ("r", 0, (1 << 31) - 1) if z[1] >= 0 and z[2] < 1 << 31 else None
                    if r == "sp":
                        if y != U and x != U:
                            clash.setdefault(at, (y[1], x[1], frm))
                        z = U
                    if z != y:
                        a.v[r], ch = z, True
        if a.m != b.m:
            for k in list(a.m):
                if k not in b.m:
                    del a.m[k]
                    ch = True
                elif a.m[k] != b.m[k]:
                    z = jval(a.m[k], b.m[k])
                    if z and z[0] == "r":
                        z = None
                    if z != a.m[k]:
                        a.m[k], ch = z, True
        return ch

    def is_tail(self, t, st):
        return t in self.L.entries and t != self.entry and st.v["sp"] == ("s", 0)

    def succ(self, a, st, rec):
        """Execute insn a on st. -> [(next, state)], [(kind, addr, state)]"""
        i, L, P = self.P.insns[a], self.L, self.P
        k, nxt = i.kind, a + 4
        L.step(i, st, rec)
        if k == "seq":
            return self.go(nxt, st, a, rec)
        if k in ("b", "bcond"):
            t, ext = L.callee(i)
            out, ex = [], []
            if k == "bcond":
                out, ex = self.go(nxt, st.copy(), a, rec)
            if t is None:
                return out, ex + self.leave(a, st, rec, None, ext)
            o2, e2 = self.go(t, st, a, rec)
            return out + o2, ex + e2
        if k in ("bl", "blr"):
            t, ext = L.callee(i) if k == "bl" else (None, "?")
            if k == "blr":
                x = st.v.get(i.rd[0][0]) if i.rd else None
                if x and x[0] == "a" and x[2] and x[1] in P.insns:
                    t, ext = x[1], None
                elif x and x[0] == "g" and x[1]:
                    ext = x[1]
            return self.go(nxt, st, a, rec, isbl=k == "bl" and t is None) if L.call(i, st, rec, t, ext) else ([], [])
        if k == "stop":
            return [], []
        if k == "svc":
            n = st.v.get("x8" if P.os == "linux" else "x16")
            if rec:
                rec.use("x8" if P.os == "linux" else "x16", i, st)
            if n and n[0] == "c" and n[1] in ((93, 94) if P.os == "linux" else (1,)):
                return [], []
            for r in ("x0",) if P.os == "linux" else ("x0", "x1", "nzcv"):
                st.o[r], st.v[r] = DEF, None
            return self.go(nxt, st, a, rec)
        if k == "ret":
            r = i.rd[0][0] if i.rd else "x30"
            return [], self.out(a, st, rec, r, "ret")
        # br
        x = st.v.get(i.rd[0][0]) if i.rd else None
        if x == ("o", "x30"):
            return [], self.out(a, st, rec, i.rd[0][0], "ret")
        if x and x[0] == "a" and x[2] and x[1] in P.insns:
            return self.go(x[1], st, a, rec)
        if x and x[0] == "a" and x[1] in P.insns and P.insns[x[1]].kind == "b":
            out, ex, t = [], [], x[1]
            while t in P.insns and P.insns[t].kind == "b" and (t in P.rows or not P.rows):
                o2, e2 = self.go(t, st.copy(), a, rec)
                out, ex, t = out + o2, ex + e2, t + 4
            return out, ex
        if x and x[0] == "j":
            ts = P.table(*x[1:])
            if ts:
                out, ex = [], []
                for t in ts:
                    o2, e2 = self.go(t, st.copy(), a, rec)
                    out, ex = out + o2, ex + e2
                return out, ex
        if st.v["sp"] == ("s", 0) and st.v["x30"] == ("o", "x30") and not (x and x[0] in "aj"):
            return [], self.leave(a, st, rec, None, "?")
        self.unresolved = True
        if rec:
            L.hit("info", "indirect", a, "br to an address lint cannot follow: the code behind it is not checked")
        return [], []

    def go(self, t, st, a, rec, isbl=False):
        """Continue at t, or leave through a tail call when t is another function."""
        if self.is_tail(t, st):
            return [], self.leave(a, st, rec, t, None)
        if self.P.is_code(t):
            return [(t, st)], []
        if rec and not isbl:
            self.L.hit("error", "falls-off", a, "execution runs past this instruction into data or the end of the section")
        return [], []

    def leave(self, a, st, rec, t, ext):
        i = self.P.insns[a]
        s2 = st.copy()
        if not self.L.call(i, s2, rec, t, ext, True):
            return []
        s2.v["x30"], s2.o["x30"] = st.v["x30"], st.o["x30"]
        ex = self.out(a, s2, rec, "x30", "tail call")
        return [("tail", a, s2)] if ex else []

    def out(self, a, st, rec, link, how):
        if rec:
            rec.check_exit(a, st, link, how)
        return [(how, a, st)]

    # -------- summary
    def summary(self):
        s = Summary()
        s.returns = bool(self.exits) or self.unresolved
        if self.exits:
            s.out = {}
            for r in ALL:
                how = "kept"
                for _k, _a, st in self.exits:
                    if st.v[r] not in (("o", r), U) or st.v[r] == U and r not in CSSET:
                        how = "dead" if how == "dead" or any(x[0] in "KR" for x in st.o[r]) else "set"
                s.out[r] = how
                if any(x in (A, O, E_) for _k, _a, st in self.exits for x in st.o[r]):
                    s.thru.add(r)
        elif self.unresolved:
            s.out = None
        rec = Rec(self, quiet=True)
        self.replay(rec)
        s.need = rec.need
        return s

    def replay(self, rec):
        for a in sorted(self.full):
            rec.at = a
            self.succ(a, self.full[a].copy(), rec)


class Rec:
    """Second pass over the solved function: collects what the caller must provide, and findings."""
    def __init__(self, flow, quiet):
        self.f, self.L, self.P, self.quiet = flow, flow.L, flow.P, quiet
        self.need, self.at, self.resets = {}, None, False
        if quiet:
            self.L = None

    def use(self, r, i, st, callee=None, sure=True, what=None):
        org = st.o[r]
        if any(x[0] == "R" for x in org):
            x = min(x for x in org if x[0] == "R")
            if len(org) == 1 and sure and (callee is not None or what) and st.v["x0"] != ("ret", x[1]) and not self.quiet:
                P, site = self.P, self.P.insns[x[1]]
                t, ext = self.L.callee(site) if site.kind == "bl" else (None, site.text)
                self.L.hit("warn", "stale-arg", i.addr, "x1 is still what `%s` (line %s) left, and %s: set it, or say that it is a result with lint: ok"
                           % (P.fname(t) if t is not None else ext, P.where(x[1])[1], "%s reads it" % P.fname(callee) if callee is not None else "it is %s" % what),
                           (self.f.entry, i.addr))
            org = fs(D if x[0] == "R" else x for x in org)
        if org == DEF:
            return
        if r in ("x29", "x30", "x18") and callee is None:
            if not any(x[0] in "KW" for x in org):
                return
        # saving the caller's value is not a use of it
        if callee is None and i.mn.startswith("st") and i.mem and org <= {O, E_}:
            base = st.v.get(i.mem[0])
            if (i.mem[0] == "sp" or base and base[0] in "su") and (r in CSSET or r in UP.values()):
                return
            if i.mn == "stp" and r in CSSET and len([x for x, _ in i.rd if x in CSSET]) == 2:
                return
        if org == {O} and i.mn in ("mov", "fmov") and callee is None and i.wr and \
                (i.wr[0][0] in XR[9:18] or i.wr[0][0] in VR[16:] or r[0] == "v" and i.wr[0][0][0] == "x"):
            return
        first = self.f.fwd.get(i.addr)
        forg = fs(D if x[0] == "R" else x for x in first.o[r]) if first else org
        nobody = {E_} | ({O} if r in CSSET else set())
        if org & (nobody | {A}):
            self.need[r] = self.need.get(r, False) or (sure and forg <= nobody | {A})
        if self.quiet:
            return
        P, L, fn = self.P, self.L, self.f.entry
        nm = "flags" if r == "nzcv" else "upper half of v%s" % r[1:-1] if r.endswith("h") else r
        if what is None and callee is not None:
            what = "%s reads it" % P.fname(callee)
        tail = " (%s)" % what if what else ""
        for x in sorted((x for x in org if len(x) > 1), key=str):
            site = P.insns[x[1]]
            t, ext = L.callee(site) if site.kind in ("bl", "b", "bcond") else (None, site.text)
            cn = P.fname(t) if t is not None else ext
            ln = P.where(x[1])
            ln = "line %d" % ln[1] if ln[1] else ln[2]
            key = (fn, r, x[1])
            if x[0] == "K":
                code = "flags" if r == "nzcv" else "dead-upper" if r.endswith("h") else "dead-reg"
                some = "" if all(len(y) > 1 and y[0] == "K" for y in org) else " on some path"
                why = "%s overwrites it" % cn if x[2] == "wrote" else "the contract of %s does not keep it" % cn if x[2] == "contract" else "a call may destroy it"
                if t is not None and L.private(t) and (x[2] == "wrote" or r in CSSET and x[2] == "abi"):
                    L.wish.setdefault(t, set()).add(r)
                verb = "read" if not (len(org) > 1) else "read"
                L.hit("error", code, i.addr, "%s %s after `bl %s` (%s)%s: %s%s" % (nm, verb, cn, ln, some, why, tail), key)
            elif x[0] == "W":
                if t is not None and L.private(t):
                    L.wish.setdefault(t, set()).add(r)
                L.hit("info", "relies-on-leaf", i.addr, "%s was left by %s (%s), not an ABI result%s" % (nm, cn, ln, tail), key)
            else:
                L.hit("info", "relies-on-leaf", i.addr, "%s survives `bl %s` (%s) only because that code spares it%s" % (nm, cn, ln, tail), key)
        if org & nobody and (self.f.strict or callee is None and r not in self.need):
            if r == "nzcv":
                L.hit("error", "flags", i.addr, "flags read, but no instruction sets them on %s%s"
                      % ("any path" if org <= nobody else "some path", tail), (fn, "nzcv", "E"))
            else:
                sev = "error" if forg <= nobody and sure else "warn"
                w = "the caller's value is still in it" if O in org else "nothing wrote it"
                L.hit(sev, "uninit", i.addr, "%s read, but %s%s%s" % (nm, w, "" if org <= nobody else " on some path", tail), (fn, r, "E"))

    def check_exit(self, a, st, link, how):
        if self.quiet:
            return
        L, P, v = self.L, self.P, st.v
        fn = self.f.entry
        sp = v["sp"]
        if sp and sp[0] == "s" and sp[1]:
            L.hit("error", "sp-balance", a, "%s with sp = entry%+d" % (how, sp[1]), (fn, a))
        never = {}
        may = L.allowed(fn)
        self.check_contract(a, st, how, may)
        for r in CS:
            x = v[r]
            if x in (("o", r), U) or r in may:
                continue
            nm = r if r[0] == "x" else "d" + r[1:]
            at, saved = self.writer(r)
            if x and x[0] == "o" and (x[1] in CSSET or x[1] == "x30" and v["x30"] == ("o", r)):
                y = x[1] if x[1][0] == "x" else "d" + x[1][1:]
                L.hit("error", "callee-saved", a, "%s holds the caller's %s at this %s: restore slots are swapped" % (nm, y, how), (fn, r))
            elif saved:
                w = P.where(at)
                L.hit("error", "callee-saved", a, "%s is saved but not restored on a path to this %s (changed at line %s)"
                      % (nm, how, w[1] or w[2]), (fn, r))
            else:
                never.setdefault(at, []).append(nm)
        w = P.where(a)
        for at, names in never.items():
            names = [n for n in names if ("callee-saved", fn, n) not in L.found]
            if names:
                L.hit("error" if self.f.strict else "info", "callee-saved", at, "%s changed and never saved, %s at line %s returns %s broken"
                      % (", ".join(names), how, w[1] or w[2], "them" if len(names) > 1 else "it"), (fn, names[0]))
                for n in names[1:]:
                    L.found[("callee-saved", fn, n)] = None
        if v.get(link) not in (("o", "x30"), U):
            at, saved = self.writer("x30")
            if saved:
                L.hit("error", "lr", a, "x30 is saved but not restored on a path to this %s" % how, (fn,))
            else:
                w = P.where(a)
                L.hit("error", "lr", at, "this overwrites x30, never saved: %s at line %s jumps back here" % (how, w[1] or w[2]), (fn,))

    def check_contract(self, a, st, how, may):
        L, P, fn = self.L, self.P, self.f.entry
        c = P.contract.get(fn)
        if c and c.noreturn:
            L.hit("error", "contract", a, "%s says noreturn, but this %s goes back to the caller" % (P.fname(fn), how), (fn, "noreturn"))
        for r in sorted(may):
            for x in sorted((x for x in st.o[r] if x[0] == "K"), key=str)[:1]:
                L.hit("error", "contract", a, "%s hands back %s%s, but on a path to this %s the call at line %s destroyed it"
                      % (P.fname(fn), r, "" if c and c.returns and r in c.returns else " (shared in this file)", how, P.where(x[1])[1]), (fn, r))
        if c and c.clobbers is not None:
            low = {q: r for r, q in UP.items()}
            bad = sorted({low.get(r, r) for r in ALL if r not in ("x30", "nzcv") and st.v[r] not in (("o", r), U) and r not in c.clobbers and r not in may
                          and not (r in low and low[r] in c.clobbers)}, key=lambda r: (r[0], int(r[1:])))
            if bad:
                L.hit("error", "contract", a, "%s changes %s, which its contract does not list" % (P.fname(fn), ", ".join(bad)), (fn, "clobbers"))

    def writer(self, r):
        """First instruction that changes r with something other than the caller's value, and whether r was ever saved."""
        at, saved = None, False
        for a in sorted(self.f.full):
            i, st = self.P.insns[a], self.f.full[a]
            if ("o", r) in st.m.values() or any(x == ("o", r) and q != r for q, x in st.v.items()):
                saved = True
            if at is None and st.v[r] == ("o", r):
                s2 = st.copy()
                if i.kind in ("bl", "blr"):
                    if r == "x30":
                        at = a
                        continue
                    t, e = self.L.callee(i) if i.kind == "bl" else (None, "?")
                    self.L.call(i, s2, None, t, e)
                elif i.kind == "seq":
                    self.L.step(i, s2, None)
                if s2.v[r] != ("o", r):
                    at = a
        return at if at is not None else self.f.entry, saved


# ------------------------------------------------------------------ driver
def analyse(P, delay=False):
    from . import lint_checks
    L = Lint(P)
    bind_names(P)
    L.find_entries()
    unref = {}

    def order():
        """Callees before callers, guessed from the text between two entries: then most summaries are final in the first round."""
        ent, calls, out, seen = sorted(L.entries), {}, [], set()
        for a, i in P.insns.items():
            if i.kind in ("bl", "b", "bcond"):
                k = bisect.bisect_right(ent, a)
                t = L.callee(i)[0]
                if k and t in L.entries:
                    calls.setdefault(ent[k - 1], set()).add(t)
        for e in ent:
            stack = [(e, iter(sorted(calls.get(e, ()))))] if e not in seen else []
            seen.add(e)
            while stack:
                t = next(stack[-1][1], None)
                if t is None:
                    out.append(stack.pop()[0])
                elif t not in seen:
                    seen.add(t)
                    stack.append((t, iter(sorted(calls.get(t, ())))))
        return out

    def solve_all():
        flows, uses, todo, line = {}, {}, set(L.entries), order()
        for _ in range(12):
            later = set()
            for e in line:
                if e not in todo:
                    continue
                todo.discard(e)
                fl = flows[e] = Flow(L, e)
                fl.solve()
                uses[e] = {L.callee(P.insns[a])[0] for a in fl.full if P.insns[a].kind in ("bl", "b", "bcond")} | {x[1] + 4 for x in fl.exits}
                if any(P.insns[a].kind == "blr" for a in fl.full):
                    uses[e].add("any")
                new, old = fl.summary(), L.sum.get(e)
                L.sum[e] = new
                if old is None or old.out != new.out or old.need != new.need or old.returns != new.returns or old.thru != new.thru:
                    later |= {f for f, u in uses.items() if (e in u or "any" in u) and f not in todo}
            if not later:
                break
            todo = later
        return flows
    flows = solve_all()
    # code nobody reaches: named pieces become functions of their own so that they are still checked
    for _ in range(200):
        seen = {a for fl in flows.values() for a in fl.full}
        rest = sorted(a for a in P.rows if a in P.insns and a not in seen)
        blind = [(min(fl.full), fl) for fl in flows.values() if fl.unresolved]
        new = None
        prev = None
        for a in rest:
            if prev is not None and a == prev + 4 and a not in P.name:
                prev = a
                continue
            prev = a
            if P.insns[a].mn == "nop" or a in unref:
                continue
            ent = max((e for e in L.entries if e <= a), default=None)
            if any(b == ent or b <= a and ent in fl.full for b, fl in blind):
                unref[a] = None
                continue
            if a in P.name:
                unref[a] = "nothing calls or references %s" % P.name[a]
                new = a
                break
            b = P.insns.get(a - 4)
            unref[a] = "no branch or fall-through reaches this code" + (
                ", the call before it does not return" if b and b.kind in ("bl", "svc") and a - 4 in seen else "")
        if new is None:
            break
        L.entries.add(new)
        L.strict.add(new)
        fl = flows[new] = Flow(L, new)
        fl.solve()
        L.sum[new] = fl.summary()
    L.found.clear()             # summaries of early rounds may have left guesses here
    for a, m in unref.items():
        if m:
            L.hit("info" if "does not return" in m else "warn", "unreachable", a, m)
    for e, fl in sorted(flows.items()):
        rec = Rec(fl, False)
        fl.replay(rec)
        back = {b for _a, b in fl.back_edges()}
        for at, (x, y, _f) in sorted(fl.clash.items()):
            if not rec.resets and fl.can_return(at):
                L.hit("warn" if at in back else "error", "sp-balance", at,
                      "paths meet here with different sp: entry%+d and entry%+d" % (x, y), (e, "join"))
    for e, c in P.contract.items():
        s = L.sum.get(e)
        for r in sorted(c.returns or ()) if s and s.out else ():
            if s.out[r] == "kept" and ORIG0[r] == fs([E_]) and r not in s.need:
                L.hit("error", "contract", e, "%s says that it returns %s, and never writes it" % (P.fname(e), r), (e, r))
    lint_checks.atoms(L, flows)
    lint_checks.dropped(L, flows)
    if delay:
        lint_checks.delayed(L, flows)
    if P.os != "linux":
        for a, i in P.insns.items():
            if i.x18 and (a in P.rows or not P.have_rows or (a >> 28) in P.norows_ok):
                L.hit("error", "x18", a, "`%s`: x18 belongs to the system here, its value can vanish at any time" % i.text, P.where(a))
    stubs = sorted(n for n in P.undef if n.startswith("_objc_msgSend$"))
    selref = [s for s in P.sects if s.name.endswith("__objc_selrefs")]
    if (stubs or selref) and not any(s.name.endswith("__objc_imageinfo") for s in P.sects):
        a = next((a for a, i in sorted(P.insns.items()) if i.rel and (i.rel[0] in stubs or any(
            s.addr <= (P.resolve(i.rel) or 0) < s.addr + len(s.data) for s in selref))), min(P.insns, default=0))
        L.hit("error", "imageinfo", a, "%s used without an __objc_imageinfo section: selectors stay unregistered and the first send aborts"
              % ("objc_msgSend$ stubs" if stubs else "selrefs"), ())
    return L, flows


def speed(P):
    """Costs and slips you cannot see in the text, found inside one straight piece. Numbers: M4 Max."""
    out, rows = [], sorted(P.insns)
    target = {i.target for i in P.insns.values() if i.target is not None}
    wide, const = {}, {}                # last float result per v register (bytes, text); registers that hold a constant
    dbl = {}                            # v registers loaded as a double: the load, and who used it as one
    stores, shift = [], {}              # (base, first byte, end, text) since the last label or call; moved bases
    for a in rows:
        i = P.insns[a]
        if a in target or a in P.name or i.kind in ("bl", "blr", "br", "ret", "b", "svc", "stop") or a - 4 not in P.insns:
            stores, shift = [], {}
            wide, const, dbl = {}, {}, {}
        if i.mn[0] == "f" and i.ops:
            for o in i.ops[1:] if i.kind == "seq" and i.mn[:4] not in ("fcmp", "fccm") else i.ops:
                m = re.fullmatch(r"([hs])(\d+)|v(\d+)\.\d*([hs])(\[\d+\])?", o)
                w = m and wide.get(m.group(2) or m.group(3))
                if w and w[0] > (2 if (m.group(1) or m.group(4)) == "h" else 4):
                    out.append(("half-read", a, "`%s` reads %s, but `%s` left a wider number there. Keep the narrow value in its own register" % (i.text, o, w[1])))
        if i.mn in ("add", "sub") and len(i.ops) >= 3 and i.ops[0] == i.ops[1] == i.ops[2] and i.ops[0] in const:
            out.append(("lost-base", a, "`%s` doubles the constant of `%s`. A macro with a scratch register got that register as its base?" % (i.text, const[i.ops[0]])))
        for o in (i.ops[:2] if i.mn[:2] == "st" else i.ops[1:] if i.kind == "seq" and i.mn[:4] not in ("fcmp", "fccm") else i.ops) if i.ops else ():
            m = re.fullmatch(r"([sd])(\d+)", o)
            if not m or i.mn[:2] == "ld":
                continue
            if m.group(1) == "d" and m.group(2) in dbl:
                dbl[m.group(2)][1] = i.text
            elif m.group(1) == "s" and dbl.get(m.group(2), (0, 0))[1]:
                w = dbl[m.group(2)]
                out.append(("half-read", a, "`%s` reads %s, but `%s` wrote all of d%s and `%s` used it as a double: the old s%s is gone" % (
                    i.text, o, w[0], m.group(2), w[1], m.group(2))))
        for r, _u in i.wr:
            dbl.pop(r[1:], None) if r[0] == "v" else None
        if i.mn in ("ldr", "ldur", "ldp") and i.data and i.ops[0][0] == "d":
            dbl.update((o[1:], [i.text, None]) for o in i.ops[:2] if re.fullmatch(r"d\d+", o))
        for r, _u in i.wr:
            wide.pop(r[1:], None) if r[0] == "v" else const.pop("w" + r[1:], None) or const.pop(r, None)
        if i.ops and i.mn in ("mov", "movz") and len(i.ops) > 1 and i.ops[1][0] == "#" and i.ops[0][0] in "wx":
            const[i.ops[0]] = i.text
        if i.ops and i.mn[0] == "f" and not re.match(r"fmov|fcmp|fccm", i.mn) and re.fullmatch(r"[sd]\d+", i.ops[0]):
            wide[i.ops[0][1:]] = (4 if i.ops[0][0] == "s" else 8, i.text)
        if len(i.ops) == 3 and i.ops[1] == i.ops[2] and re.match(r"(eor|sub)$", i.mn) and "zr" not in i.ops[1]:
            v = i.ops[0][0] == "v"
            out.append(("zero-idiom", a, "`%s` waits for %s; `%s` has no input and costs no unit" % (
                i.text, i.ops[1], "movi %s.2d, #0" % i.ops[0].split(".")[0] if v else "mov %s, #0" % i.ops[0])))
        moved = set()
        if i.mem and i.data and i.mem[1] is not None:
            b, off, mode, step = i.mem
            at = shift.get(b, 0) + off
            for r in i.data[1]:
                n = r[2] and (1 if i.mn.endswith("b") else 2 if i.mn.endswith("h") else r[2])
                if not n:
                    break
                if i.data[0] == "st":
                    stores.append((b, at, at + n, i.text))
                else:
                    hit = [s for s in stores if s[0] == b and s[1] < at + n and at < s[2]]
                    if hit and not (hit[-1][1] <= at and at + n <= hit[-1][2]):
                        out.append(("fwd-split", a, "`%s` joins bytes that `%s` wrote only in part: about 6 cycles through memory on M4. "
                                    "bfi (or ins) builds the value in a register for 1 to 2" % (i.text, hit[-1][3])))
                        break
                at += n
            if mode and step is not None:
                shift[b] = shift.get(b, 0) + step
                moved.add(b)
        for r in i.wr:
            if r[0] not in moved and any(s[0] == r[0] for s in stores) or r[0] in shift and r[0] not in moved:
                stores = [s for s in stores if s[0] != r[0]]
                shift.pop(r[0], None)
        if i.mn in ("add", "sub") and len(i.ops) > 1 and i.ops[0] == "sp":
            stores = [s for s in stores if s[0] != "sp"]
        del stores[:-32]
    # innermost loops: a lane write before any full write or read of that register
    loops = [(i.target, a) for a, i in P.insns.items() if i.kind in ("b", "bcond") and i.target is not None and i.target <= a and i.target in P.insns]
    for lo, hi in loops:
        if any((l, h) != (lo, hi) and lo <= l and h <= hi for l, h in loops):
            continue
        touched = set()
        for a in range(lo, hi + 4, 4):
            i = P.insns.get(a)
            if i is None or i.kind in ("bl", "blr"):
                break
            lane = [r for r, up in i.wr if r[0] == "v" and up in ("low", "only")]
            high = re.match(r"\w+2$", i.mn) and i.kind == "seq" and i.ops and i.ops[0][0] == "v" and re.match(r"(xtn|sqxtn|uqxtn|sqxtun|fcvtn|fcvtxn|bfcvtn|\w*shrn|\w*shrun)2$", i.mn)
            if high:
                lane = [r for r, up in i.wr if r[0] == "v"]
            for v in lane:
                if v not in touched and not any(r == v for r, _u in i.rd if not high):
                    out.append(("lane-chain", a, "`%s` keeps the other lanes of %s from the last turn. Start the turn with a full write "
                                "(ldr s/d, fmov, movi #0)" % (i.text, v)))
            touched |= {r for r, _u in i.wr} | {r for r, _u in i.rd}
    return out


def stable(x):
    """A finding without its line numbers: the same after an edit above it."""
    return " | ".join([os.path.basename(x["file"]), re.sub(r"line \d+", "line", x["function"] or ""), x["code"], re.sub(r"line \d+", "line", x["message"])])


def suppressed(cache, f, ln, code):
    if not ln:
        return False
    if f not in cache:
        try:
            with open(f, encoding="utf-8", errors="replace") as h:
                cache[f] = h.read().splitlines()
        except OSError:
            cache[f] = []
    L = cache[f]
    for k in (ln, ln - 1):
        if 0 < k <= len(L) and (k == ln or re.match(r"\s*(//|#|;|/\*)", L[k - 1])):
            m = re.search(r"lint:\s*ok\b(.*)", L[k - 1])
            if m and code in re.findall(r"[\w-]+", m.group(1)):
                return True
    return False


def frame(P, flow, name):
    """The repair for lost callee-saved registers: free registers to rename to in a leaf, else the save and restore block."""
    I = [P.insns[a] for a in sorted(flow.full) if a in P.insns]
    used = {r for i in I for r, _ in i.rd + i.wr}
    dirty = {r for i in I for r, _ in i.wr}
    calls = any(i.kind in ("bl", "blr") for i in I)
    gp = ["x%d" % k for k in range(19, 29) if "x%d" % k in dirty]
    fp = ["d%d" % k for k in range(8, 16) if {"v%d" % k, "d%d" % k} & dirty]
    if not calls:
        gp += ["x30"] * ("x30" in dirty)
        free = ["x%d" % k for k in (*range(9, 18), *range(8, -1, -1)) if "x%d" % k not in used]
        vree = ["v%d" % k for k in (*range(16, 32), *range(7, -1, -1)) if not {"v%d" % k, "d%d" % k} & used]
        if len(free) >= len(gp) and len(vree) >= len(fp):
            return ["%s calls nothing, so no frame is needed. Rename: %s" % (name, ", ".join(
                "%s -> %s" % x for x in list(zip(gp, free)) + [("v" + d[1:], v) for d, v in zip(fp, vree)]))]
    rows = ([["x29", "x30"]] if calls else []) + [gp[k:k + 2] for k in range(0, len(gp), 2)] + [fp[k:k + 2] for k in range(0, len(fp), 2)]
    size, save, load = 16 * len(rows), [], []
    for k, r in enumerate(rows):
        op, regs = ("tp" if len(r) == 2 else "tr"), ", ".join(r)
        save.append("s%s %s, [sp, #-%d]!" % (op, regs, size) if not k else "s%s %s, [sp, #%d]" % (op, regs, 16 * k))
        load.insert(0, "ld%s %s, [sp], #%d" % ({"tp": "p", "tr": "r"}[op], regs, size) if not k else "ld%s %s, [sp, #%d]" % ({"tp": "p", "tr": "r"}[op], regs, 16 * k))
    if calls:
        save.insert(1, "mov x29, sp")
    return ["frame for %s, %d bytes. First lines: %s" % (name, size, "; ".join(save)), "  before each ret: " + "; ".join(load)]


def main(argv):
    p = argparse.ArgumentParser(prog="mc lint", description=HELP, formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog="Give all files of one program together: calls between them are then checked too.\n"
                                       "Silence a line:  // lint: ok CODE[, CODE]   on it, or in a comment line right above.\n"
                                       "Contracts, checked at every return and at every call:\n"
                                       "  // lint: global x19-x28          private routines of this file share these registers\n"
                                       "  // lint: returns x0, x2, flags   above a label: the full list of its results\n"
                                       "  // lint: clobbers x0-x17         above a label: it changes nothing else\n"
                                       "  // lint: takes x9                above a label: the caller sets it (for a caller that lint cannot see)\n"
                                       "  // lint: noreturn                above a label; `lint: noreturn _die` for a routine in a file not given here\n"
                                       "  NAME: before the verb names the routine. A ; separates contracts on one line.\n"
                                       "Exit: 0 no errors, 1 errors, 2 usage.\ncodes:\n" +
                                       "\n".join("  %-15s %s" % x for x in CODES.items()))
    p.add_argument("src", nargs="+", help=".s .S, or a words listing (%s)" % " ".join(LISTING))
    p.add_argument("--all", action="store_true", help="also print info findings (relies-on-leaf, neg-index, indirect)")
    p.add_argument("--contracts", action="store_true", help="print the `lint:` contract lines that the code needs today, for you to confirm")
    p.add_argument("--delay-load", dest="delay", action="store_true", help="the program is linked with -delay_framework: find GOT loads that would lose x30")
    p.add_argument("--json", action="store_true")
    p.add_argument("--save", metavar="FILE", help="write today's findings to FILE, exit 0")
    p.add_argument("--baseline", metavar="FILE", help="print only findings that FILE (from --save) does not hold; lines may have moved")
    p.add_argument("-I", dest="inc", action="append", default=[], metavar="DIR", help="folder for .include and .incbin")
    p.add_argument("-D", dest="sym", action="append", default=[], metavar="NAME=N", help="assembler symbol, as -defsym")
    p.add_argument("--os", help="darwin, linux or windows rules (default: guessed from the source)")
    p.add_argument("--arch", help="arm64 only")
    a = p.parse_args(argv)
    if a.arch and norm_arch(a.arch) != "arm64":
        die(NOX86 % "this")
    texts = []
    for s in a.src:
        if not s.endswith((".s", ".S", ".asm") + LISTING):
            die("%s: want .s, .S, .asm or %s" % (s, " ".join(LISTING)))
        try:
            with open(s, encoding="utf-8", errors="replace") as f:
                texts.append(f.read())
        except OSError as e:
            die("cannot read %s: %s" % (s, e.strerror))
    os_ = norm_os(a.os) if a.os else guess_os("\n".join(t for s, t in zip(a.src, texts) if not s.endswith(LISTING)) or "\n".join(texts))
    if os_ == "windows":
        die("lint cannot read COFF objects yet. For ABI rules that Windows shares, try --os darwin")
    P = Prog(os_)
    P.files = list(a.src)
    for k, s in enumerate(a.src):
        if s.endswith(LISTING):
            add_listing(P, s, k, a.arch)
            read_contracts(P, k + 1, s, texts[k])
        else:
            add_source(P, s, k, [y for d in a.inc for y in ("-I", os.path.abspath(d))] + ["-Wa,-defsym," + d for d in a.sym])
            read_contracts(P, k + 1, s, texts[k], [os.path.abspath(d) for d in a.inc])
    if not P.insns:
        die("no instructions in " + " ".join(a.src))
    L, flows = analyse(P, a.delay)
    if a.contracts:
        from .lint_checks import proposals
        out = proposals(L)
        print("\n".join(out) or "nothing to declare: no local routine hands a register to its callers outside the ABI")
        if out:
            print("Each line allows what the code does today. Confirm that you meant it, a wrong line hides a bug. Lint then checks that every return keeps the promise")
        return 0
    for code, at, msg in speed(P):
        L.hit("info" if code == "fwd-split" else "warn", code, at, msg)
    out, cache, quiet = [], {}, 0
    done = set()
    for sev, code, at, msg in filter(None, L.found.values()):
        f, ln, name = P.where(at)
        if (f, ln, name, code, msg) in done:
            continue
        done.add((f, ln, name, code, msg))
        if suppressed(cache, f, ln, code):
            quiet += 1
            continue
        fn = max((e for e in flows if at in flows[e].full), default=None)
        out.append(dict(file=f, line=ln, at=name, code=code, severity=sev, message=msg, function=P.fname(fn) if fn else None, order=at))
    out.sort(key=lambda x: x.pop("order"))
    out = [dict(file=f, line=ln, at=None, code="contract", severity="error", message=m, function=None) for f, ln, m in dict.fromkeys(P.notes)] + out
    if a.save:
        with open(a.save, "w", encoding="utf-8") as f:
            f.write("".join(stable(x) + "\n" for x in out))
        print("%d findings saved in %s" % (len(out), a.save))
        return 0
    known = 0
    if a.baseline:
        try:
            with open(a.baseline, encoding="utf-8") as f:
                old = collections.Counter(f.read().splitlines())
        except OSError as e:
            die("cannot read %s: %s. Make it with --save" % (a.baseline, e.strerror))
        new = []
        for x in out:
            k = stable(x)
            if old[k] > 0:
                old[k] -= 1
                known += 1
            else:
                new.append(x)
        out = new
    n = {s: sum(x["severity"] == s for x in out) for s in ("error", "warn", "info")}
    if a.json:
        print(json.dumps(dict(findings=out, errors=n["error"], warnings=n["warn"], infos=n["info"], suppressed=quiet,
                              functions=len(flows), os=os_), indent=1))
    else:
        more, shown = {}, []
        for x in out:                               # one line per place and register: a loop with 12 calls in it is one slip, not 12
            k = (x["file"], x["line"], x["message"].split(" ")[0]) if x["code"] == "dead-reg" else id(x)
            m = re.search(r"\(line (\d+)\)", x["message"])
            if k in more and m:
                more[k].append(m.group(1))
            else:
                more[k] = []
                shown.append((k, x))
        for k, x in shown:
            if more[k]:
                x = dict(x, message=x["message"] + "; the same after the calls at %s%s" % (", ".join(more[k][:6]), ", ..." if len(more[k]) > 6 else ""))
            if x["severity"] != "info" or a.all:
                print("%s:%s %s %s%s" % (x["file"], x["line"] or x["at"], x["code"], "" if x["severity"] == "error" else x["severity"] + ": ", x["message"]))
        bad = {x["function"] for x in out if x["code"] in ("callee-saved", "lr") and x["severity"] == "error"}
        for e in sorted(flows):
            if P.fname(e) in bad:
                print("\n".join(frame(P, flows[e], P.fname(e))))
        if sum(x["code"] == "dead-reg" and "overwrites it" in x["message"] for x in out) > 3:
            print("Do these routines share registers on purpose? Say so in the source and lint checks it: `mc lint --contracts FILES` prints the lines")
        print("%d functions, %d errors, %d warnings, %d info%s%s" % (len(flows), n["error"], n["warn"], n["info"],
              "" if a.all or not n["info"] else " (--all shows them)", (", %d suppressed" % quiet if quiet else "") + (", %d known" % known if a.baseline else "")))
    return 1 if n["error"] else 0
