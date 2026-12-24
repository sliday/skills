"""mc audit: what is inside a binary, and will it run here."""
import argparse
import collections
import hashlib
import json
import os
import platform
import re
import shutil
import struct
import sys

from . import oracle
from .common import die, find_tool, host, need_tool, sh

HELP = "sizes, imports, instruction histogram, ISA used vs host or baseline, x18, W+X, signature"


def cstr(b, o):
    e = b.find(b"\0", o)
    return b[o:e if e >= 0 else len(b)].decode("utf-8", "replace")


def prot(p):
    return "".join(c if p & b else "-" for c, b in (("r", 1), ("w", 2), ("x", 4)))


# ---------------------------------------------------------------- parsers
# Each returns dict: format os arch segments[(name, addr, vmsize, filesize, prot)]
# sections[(seg, name, addr, size, bytes|None if not code)] imports[(lib, sym)] notes problems

def parse_macho(d):
    cpu, _, ftype, ncmds, _, flags = struct.unpack_from("<iIIIII", d, 4)
    r = dict(format="macho", os="darwin", arch={0x0100000C: "arm64", 0x01000007: "x86_64"}.get(cpu, hex(cpu)),
             segments=[], sections=[], imports=[], libs=[], roots=[], problems=[], minos=None, entry=None, signature=None)
    off, sym, dsym, cmds = 32, None, None, set()
    text_base = 0
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", d, off)
        if size < 8:
            raise ValueError("load command at 0x%x has size %d" % (off, size))
        cmds.add(cmd)
        if cmd == 0x19:
            name = d[off + 8:off + 24].rstrip(b"\0").decode()
            vm, vs, fo, fs, _mx, ini, ns, _f = struct.unpack_from("<QQQQIIII", d, off + 24)
            r["segments"].append((name, vm, vs, fs, prot(ini)))
            if name == "__TEXT":
                text_base = vm
            for i in range(ns):
                o = off + 72 + 80 * i
                sa, ss, so, _al, _ro, _nr, fl = struct.unpack_from("<QQIIIII", d, o + 32)
                code = fl & 0x80000400
                zero = fl & 0xFF in (1, 12, 18)
                r["sections"].append((d[o + 16:o + 32].rstrip(b"\0").decode(), d[o:o + 16].rstrip(b"\0").decode(), sa, ss,
                                      d[so:so + ss] if code and not zero else None))
        elif cmd == 2:
            sym = struct.unpack_from("<IIII", d, off + 8)
        elif cmd in (0xC, 0x80000018, 0x8000001F):
            r["libs"].append(cstr(d, off + struct.unpack_from("<I", d, off + 8)[0]))
        elif cmd == 0x32:
            plat, mn = struct.unpack_from("<II", d, off + 8)
            r["minos"] = "%d.%d" % (mn >> 16, mn >> 8 & 255)
            r["platform"] = {1: "macOS", 2: "iOS", 6: "macCatalyst", 7: "iOS simulator"}.get(plat, str(plat))
        elif cmd == 0x24:
            mn = struct.unpack_from("<I", d, off + 8)[0]
            r["minos"] = "%d.%d" % (mn >> 16, mn >> 8 & 255)
        elif cmd == 0x80000028:
            r["entry"] = struct.unpack_from("<Q", d, off + 8)[0]
        elif cmd == 0x26:
            o, z = struct.unpack_from("<II", d, off + 8)
            r["roots"] += function_starts(d[o:o + z], text_base)
        elif cmd == 0x1D:
            so, ss = struct.unpack_from("<II", d, off + 8)
            r["signature"] = macho_signature(d, so, ss)
        off += size
    if r["entry"] is not None:
        r["entry"] += text_base
    if sym:
        if sym[0] + 16 * sym[1] > len(d):
            raise ValueError("symbol table runs past the file")
        for i in range(sym[1]):
            sx, ty, _se, desc, val = struct.unpack_from("<IBBHQ", d, sym[0] + 16 * i)
            if not ty & 0xE0 and ty & 0x0E == 0 and ty & 1 and val == 0:
                o = desc >> 8 & 255
                lib = r["libs"][o - 1] if 0 < o <= len(r["libs"]) else "?"
                r["imports"].append((lib, cstr(d, sym[2] + sx)))
            elif not ty & 0xE0 and ty & 0x0E == 0x0E:
                r["roots"].append(val)
    if ftype == 2:
        if 0xE not in cmds and r["arch"] == "arm64":
            r["problems"].append("no LC_LOAD_DYLINKER: the arm64 macOS kernel SIGKILLs static binaries")
        if r["arch"] == "arm64" and r["signature"] is None:
            r["problems"].append("unsigned: arm64 macOS SIGKILLs it at launch. Fix: codesign -s - FILE")
    if r["signature"] and not r["signature"]["valid"]:
        r["problems"].append("signature broken: %s. Fix: codesign -f -s - FILE (to a new file, the kernel caches the old verdict)"
                             % r["signature"]["why"])
    r["type"] = {1: "object", 2: "executable", 6: "dylib", 7: "dylinker", 8: "bundle"}.get(ftype, str(ftype))
    return r


def function_starts(b, addr):
    out, v, sh_ = [], 0, 0
    for c in b:
        v |= (c & 0x7F) << sh_
        sh_ += 7
        if not c & 0x80:
            if not v:
                break
            addr += v
            out.append(addr)
            v = sh_ = 0
    return out


def macho_signature(d, off, size):
    """Recompute every page hash. -> dict(kind, valid, why, pages)"""
    b = d[off:off + size]
    if len(b) < 12 or struct.unpack_from(">I", b)[0] != 0xFADE0CC0:
        return dict(kind="?", valid=False, why="no signature blob at 0x%x" % off, pages=0)
    best, cms = None, False
    for i in range(struct.unpack_from(">I", b, 8)[0]):
        typ, o = struct.unpack_from(">II", b, 12 + 8 * i)
        if struct.unpack_from(">I", b, o)[0] == 0xFADE0C02:
            ht = b[o + 37]
            if best is None or ht > b[best + 37]:
                best = o
        elif typ == 0x10000 and struct.unpack_from(">I", b, o + 4)[0] > 8:
            cms = True
    if best is None:
        return dict(kind="?", valid=False, why="no CodeDirectory", pages=0)
    c = b[best:]
    _m, _l, _v, flags, ho, _io, _ns, nc, limit = struct.unpack_from(">9I", c)
    hs, ht, _p, ps = c[36], c[37], c[38], 1 << c[39] if c[39] else max(limit, 1)
    kind = ("ad-hoc" if flags & 2 else "signed") + (", linker-signed" if flags & 0x20000 else "") + (", CMS" if cms else "")
    algo = {1: "sha1", 2: "sha256", 3: "sha256", 4: "sha384"}.get(ht)
    bad = [i for i in range(nc)
           if hashlib.new(algo, d[i * ps:min((i + 1) * ps, limit)]).digest()[:hs] != c[ho + i * hs:ho + i * hs + hs]]
    why = ""
    if bad:
        why = "%d of %d page hashes differ, first at file offset 0x%x" % (len(bad), nc, bad[0] * ps)
    elif limit > off:
        why = "codeLimit runs past the signature"
    elif nc * ps < limit or off - limit > 16:
        why = "hashes cover 0x%x of 0x%x bytes" % (min(nc * ps, limit), off)
    return dict(kind=kind, valid=not why, why=why, pages=nc)


def parse_elf(d):
    if d[4] != 2 or d[5] != 1:
        die("only 64-bit little-endian ELF is supported")
    et, mach, _v, entry, phoff, shoff, _f, _eh, phs, phn, shs, shn, shx = struct.unpack_from("<HHIQQQIHHHHHH", d, 16)
    r = dict(format="elf", os="linux", arch={183: "arm64", 62: "x86_64"}.get(mach, str(mach)), segments=[], sections=[],
             imports=[], libs=[], roots=[], problems=[], minos=None, entry=entry, signature=None,
             type={1: "object", 2: "executable", 3: "pie/shared"}.get(et, str(et)))
    loads, stack = [], None
    if shs != 64 or not 0 < shoff <= len(d) - 64 * shn:
        shoff = shn = 0         # no section table. A tiny file can keep code in these header fields
    for i in range(phn):
        t, f, o, v, _p, fs, ms, al = struct.unpack_from("<IIQQQQQQ", d, phoff + phs * i)
        p = (f >> 2 & 1) | (f & 2) | (f & 1) << 2
        if t == 1:
            r["segments"].append(("LOAD%d" % len(loads), v, ms, fs, prot(p)))
            loads.append((v, o, fs, p))
            al = al if al and not al & (al - 1) else 4096      # the kernel skips an alignment that is no power of 2
            if (v - o) % al:
                r["problems"].append("segment 0x%x: address and offset differ modulo 0x%x, execve will fail" % (v, al))
        elif t == 0x6474E551:
            stack = p
    S = [struct.unpack_from("<IIQQQQIIQQ", d, shoff + shs * i) for i in range(shn)] if shoff else []
    nm = [cstr(d, S[shx][4] + s[0]) for s in S] if S else []
    for s, n in zip(S, nm):
        if s[2] & 2:
            r["sections"].append(("", n, s[3], s[5], d[s[4]:s[4] + s[5]] if s[2] & 4 and s[1] == 1 else None))
        if s[1] in (2, 11):
            for i in range(1, s[5] // 24):
                _x, inf, _o, shn_, val, _sz = struct.unpack_from("<IBBHQQ", d, s[4] + 24 * i)
                if inf & 15 == 2 and shn_:
                    r["roots"].append(val)
        if s[1] == 11:
            st = S[s[6]][4]
            for i in range(1, s[5] // 24):
                x, _i, _o, shn_, _val, _sz = struct.unpack_from("<IBBHQQ", d, s[4] + 24 * i)
                if shn_ == 0 and x:
                    r["imports"].append(("", cstr(d, st + x)))
        if s[1] == 6:
            st = S[s[6]][4]
            for i in range(s[5] // 16):
                t, v = struct.unpack_from("<QQ", d, s[4] + 16 * i)
                if t == 1:
                    r["libs"].append(cstr(d, st + v))
    if not any(s[4] is not None for s in r["sections"]):
        for v, o, fs, p in loads:
            if p & 4:
                r["sections"].append(("", "(exec segment)", v, fs, d[o:o + fs]))
        r["tiny"] = len(d) < 4096                                   # a hand-made file with no section table
    if et != 1 and (stack is None or stack & 4) and not r.get("tiny"):
        r["problems"].append("executable stack: no PT_GNU_STACK without X. In asm add .section .note.GNU-stack,\"\",%progbits")
    return r


def parse_pe(d):
    pe = struct.unpack_from("<I", d, 0x3C)[0]
    mach, ns, _t, _s, _n, opt, _c = struct.unpack_from("<HHIIIHH", d, pe + 4)
    o = pe + 24
    if struct.unpack_from("<H", d, o)[0] != 0x20B:
        die("only PE32+ is supported")
    entry = struct.unpack_from("<I", d, o + 16)[0]
    base = struct.unpack_from("<Q", d, o + 24)[0]
    r = dict(format="pe", os="windows", arch={0x8664: "x86_64", 0xAA64: "arm64"}.get(mach, hex(mach)), segments=[],
             sections=[], imports=[], libs=[], roots=[], problems=[], entry=base + entry, signature=None, type="executable",
             minos="%d.%d" % struct.unpack_from("<HH", d, o + 48))
    tab, end = [], None
    for i in range(ns):
        n, vs, va, rs, ro = struct.unpack_from("<8sIIII", d, o + opt + 40 * i)
        f = struct.unpack_from("<I", d, o + opt + 40 * i + 36)[0]
        n = n.rstrip(b"\0").decode("latin1")
        p = (f >> 30 & 1) | (f >> 31 & 1) << 1 | (f >> 29 & 1) << 2
        r["segments"].append((n, base + va, vs, rs, prot(p)))
        r["sections"].append(("", n, base + va, min(vs, rs), d[ro:ro + min(vs, rs)] if p & 4 else None))
        tab.append((va, max(vs, rs), ro))
        if end is not None and va != end:
            r["problems"].append("section %s at RVA 0x%x is not adjacent to the previous one, the Windows loader rejects it" % (n, va))
        end = (va + vs + 0xFFF) & ~0xFFF

    def at(rva):
        for va, sz, ro in tab:
            if va <= rva < va + sz:
                return ro + rva - va
        return None
    imp = struct.unpack_from("<I", d, o + 112 + 8)[0] if opt >= 128 else 0
    p = at(imp) if imp else None
    while p is not None and any(d[p:p + 20]):
        ilt, _a, _b, nm, iat = struct.unpack_from("<IIIII", d, p)
        lib = cstr(d, at(nm))
        r["libs"].append(lib)
        q = at(ilt or iat)
        while True:
            v = struct.unpack_from("<Q", d, q)[0]
            if not v:
                break
            r["imports"].append((lib, "#%d" % (v & 0xFFFF) if v >> 63 else cstr(d, at(v) + 2)))
            q += 8
        p += 20
    return r


def parse(path):
    try:
        with open(path, "rb") as f:
            d = f.read()
    except OSError as e:
        die("cannot read %s: %s" % (path, e.strerror))
    try:
        if d[:4] in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
            n = struct.unpack_from(">I", d, 4)[0]
            want = {"arm64": 0x0100000C, "x86_64": 0x01000007}.get(host()["arch"])
            sl = []
            for i in range(n):
                if d[3] == 0xBE:
                    c, _s, o, z, _a = struct.unpack_from(">5I", d, 8 + 20 * i)
                else:
                    c, _s, o, z = struct.unpack_from(">IIQQ", d, 8 + 32 * i)
                sl.append((c != want, o, z))
            sl.sort()
            r = parse_macho(d[sl[0][1]:sl[0][1] + sl[0][2]])
            r["type"] += " (slice 1 of %d shown)" % n
            return r, len(d)
        if d[:4] == b"\xcf\xfa\xed\xfe":
            return parse_macho(d), len(d)
        if d[:4] == b"\x7fELF":
            return parse_elf(d), len(d)
        if d[:2] == b"MZ":
            return parse_pe(d), len(d)
    except (struct.error, IndexError, TypeError, ValueError, KeyError, OverflowError, MemoryError) as e:
        die("%s is truncated or malformed: %s" % (path, e))
    die("%s is not a 64-bit Mach-O, ELF or PE file. For raw bytes use `mc dis`" % path)


# ---------------------------------------------------------------- ISA
# LLVM feature -> FEAT_ name (sysctl hw.optional.arm.*), Linux /proc/cpuinfo flag
A64_FEATS = [
    ("crc", "FEAT_CRC32", "crc32"), ("lse", "FEAT_LSE", "atomics"), ("rdm", "FEAT_RDM", "asimdrdm"),
    ("aes", "FEAT_AES", "aes"), ("sha2", "FEAT_SHA256", "sha2"), ("sha3", "FEAT_SHA3", "sha3"),
    ("sm4", "FEAT_SM4", "sm4"), ("fullfp16", "FEAT_FP16", "asimdhp"), ("dotprod", "FEAT_DotProd", "asimddp"),
    ("fp16fml", "FEAT_FHM", "asimdfhm"), ("rcpc", "FEAT_LRCPC", "lrcpc"), ("rcpc-immo", "FEAT_LRCPC2", "ilrcpc"),
    ("jsconv", "FEAT_JSCVT", "jscvt"), ("complxnum", "FEAT_FCMA", "fcma"), ("pauth", "FEAT_PAuth", "paca"),
    ("flagm", "FEAT_FlagM", "flagm"), ("altnzcv", "FEAT_FlagM2", "flagm2"), ("fptoint", "FEAT_FRINTTS", "frint"),
    ("sb", "FEAT_SB", "sb"), ("predres", "FEAT_SPECRES", "specres"), ("ccdp", "FEAT_DPB2", "dcpodp"),
    ("bf16", "FEAT_BF16", "bf16"), ("i8mm", "FEAT_I8MM", "i8mm"), ("mte", "FEAT_MTE", "mte"),
    ("wfxt", "FEAT_WFxT", "wfxt"), ("hbc", "FEAT_HBC", "hbc"), ("mops", "FEAT_MOPS", "mops"),
    ("cssc", "FEAT_CSSC", "cssc"), ("sve", "FEAT_SVE", "sve"), ("sve2", "FEAT_SVE2", "sve2"),
    ("sme", "FEAT_SME", "sme"), ("sme2", "FEAT_SME2", "sme2"), ("sme-i16i64", "FEAT_SME_I16I64", "smei16i64"),
    ("sme-f64f64", "FEAT_SME_F64F64", "smef64f64"), ("ls64", "FEAT_LS64", "ls64"),
]
X86_FEATS = [  # (name, level, /proc/cpuinfo or sysctl flag, mnemonic regex)
    ("sse3", 2, "pni|sse3", r"addsubp[sd]|h(add|sub)p[sd]|lddqu|mov(ddup|s[lh]dup)"),
    ("ssse3", 2, "ssse3|supplementalsse3", r"pshufb|palignr|pabs[bwd]|psign[bwd]|ph(add|sub)(d|w|sw)|pmaddubsw|pmulhrsw"),
    ("sse4.1", 2, "sse4_1|sse4.1", r"p?blend\w+|dpp[sd]|extractps|insertps|movntdqa|mpsadbw|packusdw|pcmpeqq|pextr[bdq]|pinsr[bdq]|"
     r"phminposuw|pm(ax|in)(sb|sd|ud|uw)|pmov[sz]x\w+|pmuldq|pmulld|ptest|round[ps][sd]"),
    ("sse4.2", 2, "sse4_2|sse4.2", r"pcmpgtq|pcmp[ei]str[im]|crc32"),
    ("popcnt", 2, "popcnt", r"popcnt"), ("cx16", 2, "cx16", r"cmpxchg16b"),
    ("fma", 3, "fma", r"vfn?m(add|sub)\w+"), ("f16c", 3, "f16c", r"vcvtph2ps|vcvtps2ph"),
    ("bmi1", 3, "bmi1", r"andn|bextr|bls(i|r|msk)|tzcnt"),
    ("bmi2", 3, "bmi2", r"bzhi|mulx|pdep|pext|rorx|sarx|shlx|shrx"),
    ("lzcnt", 3, "abm|lzcnt", r"lzcnt"), ("movbe", 3, "movbe", r"movbe"),
    ("aes", 9, "aes", r"v?aes\w+"), ("pclmul", 9, "pclmulqdq", r"v?pclmul\w+"), ("sha", 9, "sha_ni|sha", r"sha(1|256)\w+"),
    ("adx", 9, "adx", r"adcx|adox"), ("vnni", 9, "avx512_vnni|avx_vnni|avx512vnni", r"vpdp\w+"),
    ("avx512-vbmi", 9, "avx512vbmi|avx512_vbmi", r"vperm(i2|t2)?b|vpmultishiftqb"),
    ("avx512-vbmi2", 9, "avx512_vbmi2|avx512vbmi2", r"vp(compress|expand)[bw]|vpsh[lr]dv?[wdq]"),
    ("avx512-bitalg", 9, "avx512_bitalg|avx512bitalg", r"vpopcnt[bw]|vpshufbitqmb"),
    ("avx512-vpopcntdq", 9, "avx512_vpopcntdq|avx512vpopcntdq", r"vpopcnt[dq]"),
    ("avx-ifma", 9, "avx512ifma|avx_ifma", r"vpmadd52\w+"), ("avx512-bf16", 9, "avx512_bf16", r"vdpbf16ps|vcvtne2?ps2bf16"),
    ("avx512-fp16", 9, "avx512_fp16", r"v(?!cvtph2ps$|cvtps2ph$)\w+(ph|sh)|vmovw|vcvt(ph|sh)2\w*(?<!ph2ps)"),
    ("gfni", 9, "gfni", r"v?gf2p8\w+"), ("rdrand", 9, "rdrand|rdrnd", r"rdrand"), ("rdseed", 9, "rdseed", r"rdseed"),
    ("waitpkg", 9, "waitpkg", r"tpause|u(monitor|mwait)"), ("serialize", 9, "serialize", r"serialize"),
    ("movdir", 9, "movdiri|movdir64b", r"movdir(i|64b)"), ("fsgsbase", 9, "fsgsbase|rdwrfsgs", r"(rd|wr)[fg]sbase"),
    ("amx", 9, "amx_tile", r"tile\w+|tdp\w+|ldtilecfg|sttilecfg"),
]


def mnem(t):
    """First word, past x86 prefixes: `lock cmpxchg16b`, `notrack jmp`."""
    w = t.split()
    while len(w) > 1 and w[0] in ("lock", "rep", "repz", "repe", "repne", "repnz", "notrack", "bnd", "data16", "xacquire", "xrelease"):
        w = w[1:]
    return w[0]


def dis(secs, arch, opts):
    """-> [(addr, raw hex, text)]"""
    items = [(a, b) for _sg, _n, a, _s, b in secs if b]
    if not items:
        return []
    import tempfile
    fd, path = tempfile.mkstemp(prefix="mc-au-", suffix=".elf")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(oracle._elf(items, arch))
        r = sh([find_tool("llvm-objdump") or need_tool("objdump"), "-d", "-z"] + opts + [path])
    finally:
        os.unlink(path)
    if r.returncode or "not a recognized" in r.stderr:
        die("disassembly failed: %s" % r.stderr.strip()[:300])
    out = []
    for m in re.finditer(r"(?m)^\s*([0-9a-f]+):\s+((?:[0-9a-f]{2} )*[0-9a-f]{2}|[0-9a-f]{8})[ \t]+(\S.*)$", r.stdout):
        t = m.group(3)
        out.append((int(m.group(1), 16), m.group(2),
                    "<unknown>" if re.search(r"<unknown>|\(bad\)|undefined|^\.inst", t) else oracle.clean(t)))
    return out


STOP = {"arm64": re.compile(r"(b|br|bra\w+|ret\w*|eret\w*|brk|hlt|udf|<unknown>)$"),
        "x86_64": re.compile(r"(jmp|ret\w*|ud2|hlt|int3|iretq?|sysretq?|<unknown>)$")}
BR = {"arm64": re.compile(r"(b|bl|b\.\w+|bc\.\w+|cbn?z|tbn?z|cb[a-z]+)$"), "x86_64": re.compile(r"(call|j[a-z]+|loop\w*)$")}


def exits(ins, i, arch):
    """A syscall that ends the program: nothing after it is reached this way."""
    sc, setter = (("svc", r"mov [wx]8, #0x5[de]$") if arch == "arm64" else ("syscall", r"mov [er]ax, 0x(3c|e7)$"))
    return ins[i][2].split()[0] == sc and any(re.match(setter, x[2]) for x in ins[max(0, i - 5):i])


def text_words(secs):
    """Addresses of 4-byte words inside printable stretches of 8 bytes and more that hold a word of 4 letters: text, not code."""
    out = {}
    for _sg, _n, v, _z, b in secs:
        for m in re.finditer(rb"[\t\n\x20-\x7e]{8,}", b or b""):
            if re.search(rb"[A-Za-z]{4}", m.group()):
                t = m.group().decode()
                for a in range(v + m.start() + 3 & ~3, v + m.end() - 3, 4):
                    out[a] = t
    return out


def split_code(secs, arch, opts, roots):
    """-> (code instructions, data bytes). split_text also tells which words are text."""
    return split_text(secs, arch, opts, roots)[:2]


def split_text(secs, arch, opts, roots, entry=None, text=()):
    """Separate code from data embedded in executable sections.
    Code = reached from entry/symbols/branches, plus unreached runs that decode
    cleanly and end in a terminator (switch cases, callbacks, stubs).
    arm64: a word in a string is code only when the flow from the entry gets there, and a named run that ends in undecodable bytes is data.
    -> (code instructions, data bytes, words that would decode but are text)"""
    secs = [x for x in secs if x[4]]
    for _ in range(4):
        ins = dis(secs, arch, opts)
        at = {x[0]: i for i, x in enumerate(ins)}
        seen, missing, sure = set(), set(), arch != "arm64"
        work = [x for x in roots if x != entry] if roots else [x[2] for x in secs]
        if entry is not None:
            work.append(entry)                  # popped first: all that the entry reaches is code
        rest = len(work) - 1 if entry is not None else -1
        while work:
            if len(work) <= rest and not sure:
                sure, rest = None, -1           # from here on: names from the symbol table, which may name data
            a = work.pop()
            if a not in at:
                missing.add(a)
                continue
            i = at[a]
            if arch == "arm64" and (entry is None or sure is None):
                j = i
                while j < len(ins) and j not in seen and ins[j][2] != "<unknown>" and not STOP[arch].match(mnem(ins[j][2])):
                    j += 1
                if a in text or j < len(ins) and ins[j][2] == "<unknown>":
                    continue
            while i < len(ins) and i not in seen:
                t = ins[i][2]
                if t == "<unknown>":
                    break
                seen.add(i)
                mn = mnem(t)
                if BR[arch].match(mn):
                    m = re.search(r"0x([0-9a-f]+)$", t)
                    if m:
                        work.append(int(m.group(1), 16))
                if STOP[arch].match(mn) or exits(ins, i, arch):
                    break
                i += 1
                if i < len(ins) and ins[i][0] != ins[i - 1][0] + len(ins[i - 1][1].replace(" ", "")) // 2:
                    break
        cuts = {a for a in missing if any(v < a < v + len(b) for _s, _n, v, _z, b in secs)}
        if not cuts or arch == "arm64":
            break
        new = []            # data knocked the linear sweep out of step: restart it at each target
        for sg, n, v, z, b in secs:
            pts = [v] + sorted(c for c in cuts if v < c < v + len(b)) + [v + len(b)]
            new += [(sg, n, x, y - x, b[x - v:y - v]) for x, y in zip(pts, pts[1:])]
        secs = new
    run = []
    for i in range(len(ins) + 1):
        bad = i == len(ins) or i in seen or ins[i][0] in text or re.match(r"<unknown>|udf\b", ins[i][2])
        if not bad:
            run.append(i)
            continue
        while run and not STOP[arch].match(mnem(ins[run[-1]][2])):
            run.pop()
        # x86 decodes almost any bytes, text included: one stray ret proves little
        if run and (arch == "arm64" or all(re.match(r"(nop|data16|cs|int3|endbr64|push|sub|mov|xor|lea|jmp|test|cmp|bnd)\b", ins[j][2]) for j in run[:1])):
            seen.update(run)
        run = []
    size = lambda x: len(x[1].replace(" ", "")) // 2
    return [ins[i] for i in sorted(seen)], sum(size(x) for x in ins) - sum(size(ins[i]) for i in seen), \
        [x for i, x in enumerate(ins) if i not in seen and x[0] in text and x[2] != "<unknown>"]


def host_flags():
    h = host()
    if h["os"] == "darwin":
        out = sh(["sysctl", "hw.optional.arm", "machdep.cpu.features", "machdep.cpu.leaf7_features", "machdep.cpu.extfeatures"]).stdout
        f = {m.group(1).lower() for m in re.finditer(r"hw\.optional\.arm\.(\w+): 1", out)}
        for m in re.finditer(r"machdep\.cpu\.\w+: (.*)", out):
            f |= set(m.group(1).lower().split())
        if "armv8_crc32" in f:
            f.add("feat_crc32")
        return f
    if h["os"] == "linux":
        try:
            with open("/proc/cpuinfo") as fh:
                return set(" ".join(re.findall(r"(?m)^(?:flags|Features)\s*:\s*(.*)$", fh.read())).split())
        except OSError:
            return None
    return None


def isa_a64(ins, baseline, problems, is_host):
    """Ask the disassembler itself which extension makes a word decodable."""
    tool = find_tool("llvm-objdump")
    if not tool:
        return None
    rep, every = {}, {}
    for a, raw, t in ins:
        if t != "<unknown>":
            k = re.sub(r"#?-?0x[0-9a-f]+|\d+", "N", t)
            rep.setdefault(k, (a, raw, t))
            every.setdefault(k, []).append(a)
    every = list(every.values())
    rep = list(rep.values())
    if not rep:
        return {}
    items = [("", "", 4 * i, 4, struct.pack("<I", int(raw.replace(" ", ""), 16))) for i, (_, raw, _t) in enumerate(rep)]

    def unknown(opts):
        return {a // 4 for a, _r, t in dis(items, "arm64", opts) if t == "<unknown>"}
    need = unknown(["--mcpu=generic"])
    used = {}
    for i, (_, _r, t) in enumerate(rep):
        if re.match(r"smst(art|op)\b", t):
            used.setdefault("sme", []).append(i)
    left = set(need)
    for f, _n, _l in A64_FEATS:
        if not left:
            break
        got = left - unknown(["--mcpu=generic", "--mattr=+" + f])
        if got:
            used.setdefault(f, []).extend(sorted(got))
            left -= got
    res = {}
    names = {f: n for f, n, _l in A64_FEATS}
    for f, idx in used.items():
        spots = sorted((a, rep[i][2].split()[0]) for i in idx for a in every[i])
        res[names[f]] = ", ".join("%s at 0x%x" % (m, a) for a, m in spots[:6]) + (" and %d more" % (len(spots) - 6) if len(spots) > 6 else "")
    if left:
        i = min(left)
        res["(other)"] = rep[i][2].split()[0] + " at 0x%x" % rep[i][0]
    if baseline:
        bad = unknown(["--mcpu=" + baseline])
        for i in sorted(bad):
            problems.append("%s lacks: %s at 0x%x" % (baseline, rep[i][2], rep[i][0]))
        if "FEAT_SME" in res and not bad and "sme" not in baseline and not re.match(r"apple-(m[4-9]|a18)", baseline):
            problems.append("%s lacks FEAT_SME: %s" % (baseline, res["FEAT_SME"]))
    elif is_host:
        fl = host_flags()
        if fl is not None:
            for f, n, lx in A64_FEATS:
                if n in res and n.lower() not in fl and lx not in fl:
                    problems.append("this CPU lacks %s: %s" % (n, res[n]))
    return res


def isa_x86(ins, baseline, problems, is_host):
    res, level, flag = {}, {}, {}

    def add(n, lv, fl, t, a):
        if n not in res:
            res[n] = "%s at 0x%x" % (t.split()[0], a)
            level[n], flag[n] = lv, fl
    for a, raw, t in ins:
        mn = mnem(t)
        for n, lv, fl, rx in X86_FEATS:
            if re.fullmatch(rx, mn):
                add(n, lv, fl, t, a)
        b0 = re.sub(r"^((66|f2|f3|2e|36|3e|26|64|65|67) )*", "", raw)[:2]
        if b0 == "62" and mn != "<unknown>":
            add("avx512f", 4, "avx512f", t, a)
        elif b0 in ("c4", "c5") and mn.startswith("v"):
            if "ymm" in t and re.match(r"vp(?!erm2f128|ermilp)|vbroadcasti|vextracti|vinserti|vmpsadbw", mn) or re.match(r"vpbroadcast|vp?gather|vps[lr][la]v", mn):
                add("avx2", 3, "avx2", t, a)
            else:
                add("avx", 3, "avx|avx1.0", t, a)
    fl = host_flags() if is_host and not baseline else None
    want = None
    if baseline:
        m = re.fullmatch(r"x86-64(?:-v([1-4]))?", baseline)
        if not m:
            die("x86 baselines: x86-64, x86-64-v2, x86-64-v3, x86-64-v4")
        want = int(m.group(1) or 1)
    for n in res:
        if want and level[n] > want:
            problems.append("%s does not include %s: %s" % (baseline, n, res[n]))
        elif fl is not None and not any(x in fl for x in flag[n].split("|")):
            problems.append("this CPU lacks %s: %s" % (n, res[n]))
    return res


def main(argv):
    p = argparse.ArgumentParser(prog="mc audit", description=HELP, epilog="Exit 1 when a problem is listed.")
    p.add_argument("bin")
    p.add_argument("--baseline", help="apple-m1 ... apple-m4, any LLVM -mcpu name, or x86-64[-v2|-v3|-v4]; default: this host")
    p.add_argument("--top", type=int, default=12, help="histogram entries (default 12)")
    p.add_argument("--diff", metavar="OLD", help="what changed since this older build: size, code, sections, imports")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    if a.diff:
        (o, so), (n, sn) = parse(a.diff), parse(a.bin)
        print("file      %d -> %d bytes (%+d)" % (so, sn, sn - so))
        A, B = ({((s + ",") if s else "") + m: z for s, m, v, z, b in r["sections"]} for r in (o, n))
        for k in sorted(set(A) | set(B)):
            if A.get(k) != B.get(k):
                print("%-28s %s -> %s%s" % (k, A.get(k, "none"), B.get(k, "none"), " (%+d)" % (B[k] - A[k]) if k in A and k in B else ""))
        ia, ib = ({x for _, x in r["imports"]} for r in (o, n))
        print("imports   +%s  -%s" % (" ".join(sorted(ib - ia)) or "none", " ".join(sorted(ia - ib)) or "none"))
        for x in n["problems"]:
            if x not in o["problems"]:
                print("NEW PROBLEM: " + x)
        return 0
    r, size = parse(a.bin)
    pr = r["problems"]
    for n, _v, _s, _f, p_ in r["segments"]:
        if "w" in p_ and "x" in p_ and not r["type"].startswith("object") and not r.get("tiny"):        # an object file has one unnamed rwx segment: the linker splits it
            pr.append("segment %s is writable and executable" % n)
    ins, isa, data, prose, text = [], {}, 0, [], {}
    h = host()
    if r["arch"] in ("arm64", "x86_64"):
        opts = oracle.objdump_opts(r["arch"]) if find_tool("llvm-objdump") or r["arch"] == "x86_64" else []
        roots = r["roots"] + ([r["entry"]] if r["entry"] is not None else [])
        text = text_words(r["sections"]) if r["arch"] == "arm64" else {}
        ins, data, prose = split_text(r["sections"], r["arch"], opts, roots, r["entry"], text)
        is_host = h["arch"] == r["arch"]
        isa = (isa_a64 if r["arch"] == "arm64" else isa_x86)(ins, a.baseline, pr, is_host)
    good = ins
    hist = collections.Counter(mnem(t) for _, _, t in good)
    x18 = [i for i in good if r["arch"] == "arm64" and re.search(r"\b[xw]18\b", i[2])]
    if x18 and r["os"] in ("darwin", "windows"):
        pr.append("x18 is reserved on %s, the OS may overwrite it: %d uses, first `%s` at 0x%x" % (r["os"], len(x18), x18[0][2], x18[0][0]))
    if r["minos"] and r["format"] == "macho" and h["os"] == "darwin" and r.get("platform") == "macOS":
        mine = [int(x) for x in platform.mac_ver()[0].split(".")[:2] if x]
        if mine and [int(x) for x in r["minos"].split(".")] > mine:
            pr.append("needs macOS %s, this is %s" % (r["minos"], platform.mac_ver()[0]))
    if r["signature"] and h["os"] == "darwin" and shutil.which("codesign") and "slice" not in r["type"]:
        c = sh(["codesign", "-v", a.bin])
        r["signature"]["codesign"] = c.returncode == 0
        if c.returncode and r["signature"]["valid"]:
            pr.append("codesign -v: " + c.stderr.strip().splitlines()[0])
    code = sum(len(b) for _, _, _, _, b in r["sections"] if b)
    if a.json:
        print(json.dumps({
            "file": a.bin, "bytes": size, "format": r["format"], "arch": r["arch"], "type": r["type"], "entry": r["entry"],
            "minos": r["minos"],
            "segments": [dict(zip(("name", "addr", "vmsize", "filesize", "prot"), s)) for s in r["segments"]],
            "sections": [{"name": (s + "," if s else "") + n, "addr": v, "size": z} for s, n, v, z, _ in r["sections"]],
            "libs": r["libs"], "imports": [{"lib": l, "symbol": s} for l, s in r["imports"]],
            "code_bytes": code, "instructions": len(good), "data_in_code": data, "text_in_code": [x[0] for x in prose], "histogram": dict(hist.most_common(a.top)),
            "isa": isa, "x18_uses": len(x18), "signature": r["signature"], "problems": pr}))
        return 1 if pr else 0
    print("%s: %s %s %s, %d bytes%s%s" % (a.bin, r["format"], r["arch"], r["type"], size,
                                          ", entry 0x%x" % r["entry"] if r["entry"] is not None else "",
                                          ", min OS " + r["minos"] if r["minos"] else ""))
    for n, v, vs, fs, p_ in r["segments"]:
        print("  seg  %-14s 0x%-11x vm %-10d file %-8d %s" % (n, v, vs, fs, p_))
    for s, n, v, z, b in r["sections"]:
        print("  sect %-26s 0x%-11x %d%s" % ((s + "," if s else "") + n, v, z, " code" if b is not None else ""))
    if r["libs"]:
        print("libs: " + ", ".join(r["libs"]))
    if r["imports"]:
        s = [x for _, x in r["imports"]]
        print("imports (%d): %s%s" % (len(s), " ".join(s[:40]), " ..." if len(s) > 40 else ""))
    print("code: %d bytes, %d instructions%s" % (code - data, len(good), ", plus %d bytes of data or padding in code sections" % data if data else ""))
    if prose:
        print("text in a code section: %d words from 0x%x (%s), not counted as instructions. Move it to __TEXT,__cstring: other tools will read it as code"
              % (len(prose), prose[0][0], json.dumps(text[prose[0][0]][:32])))
    with open(a.bin, "rb") as f:
        raw = f.read()
    gaps = [(m.end() - m.start(), m.start()) for m in re.finditer(rb"\0{256,}", raw)]
    if sum(g for g, _ in gaps) * 4 >= len(raw):
        print("zero fill: %d of %d bytes, longest run %d at file 0x%x (page padding%s)" % ((sum(g for g, _ in gaps), len(raw), *max(gaps), "" if r["sections"] and r["sections"][0][2] & 0xffffff == 0x1000 else ": fewer segments or `mc emit` removes it")))
    if hist:
        print("top: " + " ".join("%s:%d" % x for x in hist.most_common(a.top)))
    if isa is None:
        print("isa: not checked, llvm-objdump is missing")
    else:
        base = "armv8.0-a" if r["arch"] == "arm64" else "x86-64-v1"
        print("isa beyond %s: %s" % (base, "; ".join("%s (%s)" % x for x in isa.items()) or "none"))
        if not a.baseline and h["arch"] != r["arch"]:
            print("isa not compared: this host is %s, pass --baseline" % h["arch"])
    if r["signature"]:
        s = r["signature"]
        print("signature: %s, %d pages, %s" % (s["kind"], s["pages"], "valid" if s["valid"] else "BROKEN"))
    for x in pr:
        print("PROBLEM: " + x)
    if not pr:
        print("no problems")
    return 1 if pr else 0
