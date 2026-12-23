"""Mach-O, ELF and PE writers: raw bytes in, loadable file out. No toolchain."""
import hashlib
import struct

from .layout import CODE_OFF, SLOT_OFF, DATA_OFF, FORMATS, align


class EmitError(Exception):
    pass


def _uleb(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _name16(s):
    return s.encode().ljust(16, b"\0")


# ---------------------------------------------------------------- Mach-O

def sign_adhoc(image, ident, text_filesize):
    """Ad-hoc signature blob for image (bytes up to the signature offset).

    CodeDirectory v0x20400, SHA-256 over 4 KiB pages. The kernel checks these
    hashes when it pages the code in; a wrong one is a SIGKILL, not an error.
    """
    page = 4096
    ident = ident.encode() + b"\0"
    nslots = (len(image) + page - 1) // page
    hash_off = 88 + len(ident)
    cd_len = hash_off + 32 * nslots
    cd = struct.pack(
        ">IIIIIIIIIBBBBIIIIQQQQ",
        0xFADE0C02, cd_len, 0x20400,
        0x20002,              # adhoc | linker-signed, what ld writes
        hash_off, 88, 0, nslots, len(image),
        32, 2, 0, 12,         # hash size, sha256, platform, log2(page)
        0, 0, 0, 0,           # spare2, scatter, team, spare3
        0,                    # codeLimit64
        0, text_filesize, 1)  # execSeg base, limit, CS_EXECSEG_MAIN_BINARY
    cd += ident
    for i in range(nslots):
        cd += hashlib.sha256(image[i * page:(i + 1) * page]).digest()
    total = 20 + len(cd)
    return struct.pack(">IIIII", 0xFADE0CC0, total, 1, 0, 20) + cd


def _chained_fixups(nseg, got_index, page_size, binds, names, slots_off):
    """LC_DYLD_CHAINED_FIXUPS payload: one bind per GOT slot."""
    pages = max(1, align(len(binds) * 8, page_size) // page_size)
    seg = struct.pack("<IHHQIH", 22 + 2 * pages, page_size, 6, slots_off, 0, pages)
    seg += struct.pack("<%dH" % pages, *([0] * pages))
    starts = struct.pack("<I", nseg)
    info_off = align(4 + 4 * nseg, 8)
    starts += b"".join(struct.pack("<I", info_off if i == got_index else 0) for i in range(nseg))
    starts = starts.ljust(info_off, b"\0") + seg
    starts = starts.ljust(align(len(starts), 4), b"\0")
    symtab = bytearray(b"\0")
    imports = b""
    for ordinal, name in binds:
        imports += struct.pack("<I", (ordinal & 0xFF) | (len(symtab) << 9))
        symtab += name.encode() + b"\0"
    imports_off = 32 + len(starts)
    return struct.pack("<7I", 0, 32, imports_off, imports_off + len(imports),
                       len(binds), 1, 0) + b"\0" * 4 + starts + imports + bytes(symtab)


def _got_bytes(n, page_size):
    out = b""
    per = page_size // 8
    for i in range(n):
        last = i == n - 1 or i % per == per - 1
        out += struct.pack("<Q", i | ((0 if last else 2) << 51) | (1 << 63))
    return out


def macho(fmt, code, data, bss, entry, imports, ident, minos, stack=0):
    base, arch, _ = FORMATS[fmt]
    seg_page = 0x4000  # file and vm alignment; also fine for x86_64
    fix_page = 0x4000 if arch == "arm64" else 0x1000
    cpu = (0x0100000C, 0) if arch == "arm64" else (0x01000007, 3)

    dylibs = []
    binds = []
    for lib, sym in imports:
        if lib not in dylibs:
            dylibs.append(lib)
        binds.append((dylibs.index(lib) + 1, sym))
    if "/usr/lib/libSystem.B.dylib" not in dylibs:
        dylibs.append("/usr/lib/libSystem.B.dylib")  # dyld refuses to start without it
    if len(dylibs) > 250:
        raise EmitError("more than 250 dylibs")

    text_size = align(CODE_OFF + len(code), seg_page)
    if CODE_OFF + len(code) > SLOT_OFF:
        raise EmitError("code is over 16 MiB, it would reach the slot table")
    segs = []   # (name, vmaddr, vmsize, fileoff, filesize, prot, flags, sections)
    segs.append(("__PAGEZERO", 0, base, 0, 0, 0, 0, []))
    segs.append(("__TEXT", base, text_size, 0, text_size, 5, 0,
                 [("__text", base + CODE_OFF, len(code), CODE_OFF, 2, 0x80000400, 0)]))
    off = text_size
    got = b""
    got_index = None
    if binds:
        got = _got_bytes(len(binds), fix_page)
        size = align(len(got), seg_page)
        got_index = len(segs)
        # SG_READ_ONLY: dyld writes the slots, then maps them read-only
        segs.append(("__DATA_CONST", base + SLOT_OFF, size, off, size, 3, 0x10,
                     [("__got", base + SLOT_OFF, len(got), off, 3, 6, 0)]))
        off += size
    data_off = off
    if data or bss:
        fsize = align(len(data), seg_page)
        bss_at = align(len(data), 16)
        sects = []
        if data:
            sects.append(("__data", base + DATA_OFF, len(data), off, 4, 0, 0))
        if bss:
            sects.append(("__bss", base + DATA_OFF + bss_at, bss, 0, 4, 1, 0))
        segs.append(("__DATA", base + DATA_OFF, align(bss_at + bss, seg_page),
                     off if fsize else 0, fsize, 3, 0, sects))
        off += fsize
    link_off = off
    link_vm = segs[-1][1] + segs[-1][2]

    # __LINKEDIT: fixups, symbols, indirect symbols, strings, signature
    fix = _chained_fixups(len(segs) + 1, got_index, fix_page, binds, None, SLOT_OFF)
    fix = fix.ljust(align(len(fix), 8), b"\0")
    strs = bytearray(b" \0")
    syms = b""

    def add_sym(name, typ, sect, desc, value):
        nonlocal syms
        syms += struct.pack("<IBBHQ", len(strs), typ, sect, desc, value)
        strs.extend(name.encode() + b"\0")
    add_sym("__mh_execute_header", 0x0F, 1, 0x10, base)
    add_sym("_main", 0x0F, 1, 0, base + CODE_OFF + entry)
    nund = 0
    undef = {}
    for ordinal, name in binds:
        key = (ordinal, name)
        if key not in undef:
            undef[key] = 2 + nund
            add_sym(name, 0x01, 0, ordinal << 8, 0)
            nund += 1
    indirect = b"".join(struct.pack("<I", undef[b]) for b in binds)
    sym_off = link_off + len(fix)
    ind_off = sym_off + len(syms)
    str_off = ind_off + len(indirect)
    strs = bytes(strs).ljust(align(len(strs), 8), b"\0")
    sig_off = align(str_off + len(strs), 16)
    sig_len = len(sign_adhoc(b"\0" * sig_off, ident, text_size))

    segs.append(("__LINKEDIT", link_vm, align(sig_off + sig_len - link_off, seg_page),
                 link_off, sig_off + sig_len - link_off, 1, 0, []))

    cmds = []
    for name, vm, vs, fo, fs, prot, flags, sects in segs:
        c = struct.pack("<II16sQQQQIIII", 0x19, 72 + 80 * len(sects), _name16(name),
                        vm, vs, fo, fs, prot, prot, len(sects), flags)
        for sn, sa, ss, so, al, fl, r1 in sects:
            c += struct.pack("<16s16sQQIIIIIIII", _name16(sn), _name16(name),
                             sa, ss, so, al, 0, 0, fl, r1, 0, 0)
        cmds.append(c)
    cmds.append(struct.pack("<IIII", 0x80000034, 16, link_off, len(fix)))
    cmds.append(struct.pack("<IIIIII", 2, 24, sym_off, 2 + nund, str_off, len(strs)))
    cmds.append(struct.pack("<20I", 0xB, 80, 0, 0, 0, 2, 2, nund, 0, 0, 0, 0, 0, 0,
                            ind_off if binds else 0, len(binds), 0, 0, 0, 0))
    cmds.append(struct.pack("<III", 0xE, 32, 12) + b"/usr/lib/dyld".ljust(20, b"\0"))
    uuid = bytearray(hashlib.sha256(code + data + repr(imports).encode()).digest()[:16])
    uuid[6] = uuid[6] & 0x0F | 0x30
    uuid[8] = uuid[8] & 0x3F | 0x80
    cmds.append(struct.pack("<II", 0x1B, 24) + bytes(uuid))
    ver = minos << 16
    cmds.append(struct.pack("<IIIIII", 0x32, 24, 1, ver, ver, 0))
    cmds.append(struct.pack("<IIQQ", 0x80000028, 24, CODE_OFF + entry, stack))
    for lib in dylibs:
        p = lib.encode() + b"\0"
        size = align(24 + len(p), 8)
        cmds.append(struct.pack("<IIIIII", 0xC, size, 24, 2, 0x10000, 0x10000)
                    + p.ljust(size - 24, b"\0"))
    cmds.append(struct.pack("<IIII", 0x1D, 16, sig_off, sig_len))
    body = b"".join(cmds)
    # NOUNDEFS | DYLDLINK | TWOLEVEL | PIE
    head = struct.pack("<IIIIIIII", 0xFEEDFACF, cpu[0], cpu[1], 2, len(cmds), len(body),
                       0x200085, 0) + body
    if len(head) > CODE_OFF:
        raise EmitError("load commands need %d bytes, only %d fit before the code" % (len(head), CODE_OFF))

    img = bytearray(sig_off)
    img[0:len(head)] = head
    img[CODE_OFF:CODE_OFF + len(code)] = code
    if got:
        img[text_size:text_size + len(got)] = got
    img[data_off:data_off + len(data)] = data
    img[link_off:link_off + len(fix)] = fix
    img[sym_off:sym_off + len(syms)] = syms
    img[ind_off:ind_off + len(indirect)] = indirect
    img[str_off:str_off + len(strs)] = strs
    slots = [(base + SLOT_OFF + 8 * i, s) for i, (_, s) in enumerate(binds)]
    return bytes(img) + sign_adhoc(bytes(img), ident, text_size), slots


# ---------------------------------------------------------------- ELF

def elf(fmt, code, data, bss, entry):
    base, arch, _ = FORMATS[fmt]
    # arm64 kernels may run 64 KiB pages: keep offset == vaddr modulo 64 KiB
    page = 0x10000 if arch == "arm64" else 0x1000
    if CODE_OFF + len(code) > DATA_OFF:
        raise EmitError("code is over 32 MiB, it would reach the data segment")
    text_end = CODE_OFF + len(code)
    ph = [struct.pack("<IIQQQQQQ", 1, 5, 0, base, base, text_end, text_end, page)]
    blob = bytearray(text_end)
    blob[CODE_OFF:] = code
    if data or bss:
        off = align(text_end, page) if data else 0
        bss_at = align(len(data), 16)
        mem = bss_at + bss if bss else len(data)
        ph.append(struct.pack("<IIQQQQQQ", 1, 6, off, base + DATA_OFF, base + DATA_OFF,
                              len(data), mem, page))
        if data:
            blob = blob.ljust(off, b"\0") + data
    ph.append(struct.pack("<IIQQQQQQ", 0x6474E551, 6, 0, 0, 0, 0, 0, 16))  # GNU_STACK: no exec

    # section headers are only for disassemblers; the kernel ignores them
    shstr = b"\0.text\0.data\0.bss\0.shstrtab\0"
    secs = [bytes(64)]

    def sh(name, typ, flags, addr, off, size, al):
        secs.append(struct.pack("<IIQQQQIIQQ", shstr.index(name.encode() + b"\0"), typ, flags,
                                addr, off, size, 0, 0, al, 0))
    sh(".text", 1, 6, base + CODE_OFF, CODE_OFF, len(code), 4 if arch == "arm64" else 1)
    if data:
        sh(".data", 1, 3, base + DATA_OFF, off, len(data), 16)
    if bss:
        sh(".bss", 8, 3, base + DATA_OFF + bss_at, len(blob), bss, 16)
    str_off = len(blob)
    blob += shstr
    blob = blob.ljust(align(len(blob), 8), b"\0")
    sh(".shstrtab", 3, 0, 0, str_off, len(shstr), 1)
    sh_off = len(blob)
    blob += b"".join(secs)
    eh = b"\x7fELF" + bytes([2, 1, 1, 0]) + bytes(8)
    eh += struct.pack("<HHIQQQIHHHHHH", 2, 183 if arch == "arm64" else 62, 1,
                      base + CODE_OFF + entry, 64, sh_off, 0, 64, 56, len(ph), 64,
                      len(secs), len(secs) - 1)
    blob[0:64] = eh
    blob[64:64 + 56 * len(ph)] = b"".join(ph)
    return bytes(blob), []


# ---------------------------------------------------------------- PE

def pe(fmt, code, data, bss, entry, imports, subsystem=3):
    base = FORMATS[fmt][0]
    fa, sa = 0x200, 0x1000
    if CODE_OFF + len(code) > SLOT_OFF:
        raise EmitError("code is over 16 MiB, it would reach the slot table")

    # The IAT sits first in .idata so slot addresses never depend on name lengths.
    order = []
    for lib, _ in imports:
        if lib not in order:
            order.append(lib)
    by = [(lib, [(i, s) for i, (l, s) in enumerate(imports) if l == lib]) for lib in order]
    table_len = sum(len(v) + 1 for _, v in by) * 8
    desc_off = align(table_len, 16)
    ilt_off = desc_off + 20 * (len(by) + 1)
    ilt_off = align(ilt_off, 8)
    names_off = ilt_off + table_len
    names = bytearray()
    thunks = b""
    desc = b""
    slots = [None] * len(imports)
    pos = 0
    for lib, syms in by:
        iat_rva = SLOT_OFF + pos
        ilt_rva = SLOT_OFF + ilt_off + pos
        for i, s in syms:
            names += b"\0" * (len(names) & 1)
            thunks += struct.pack("<Q", SLOT_OFF + names_off + len(names))
            names += b"\0\0" + s.encode() + b"\0"
            slots[i] = (base + SLOT_OFF + pos, s)
            pos += 8
        thunks += bytes(8)
        pos += 8
        desc += struct.pack("<IIIII", ilt_rva, 0, 0, SLOT_OFF + names_off + len(names), iat_rva)
        names += lib.encode() + b"\0"
    desc += bytes(20)
    idata = b""
    if imports:
        idata = thunks.ljust(desc_off, b"\0") + desc
        idata = idata.ljust(ilt_off, b"\0") + thunks + bytes(names)

    # The loader wants sections adjacent in memory, so each virtual size is
    # stretched to the next fixed offset; the tail is demand-zero.
    secs = [(b".text", CODE_OFF, code, 0x60000020)]
    if imports:
        secs.append((b".idata", SLOT_OFF, idata, 0xC0000040))
    bss_at = align(len(data), 16)
    if data or bss:
        secs.append((b".data", DATA_OFF, data, 0xC0000040))
    raw = align(0x40 + 4 + 20 + 240 + 40 * len(secs), fa)
    hdr_size = raw
    table = b""
    body = b""
    for i, (n, rva, blob, flags) in enumerate(secs):
        if i + 1 < len(secs):
            vsize = secs[i + 1][1] - rva
        elif n == b".data":
            vsize = bss_at + bss if bss else len(data)
        else:
            vsize = len(blob)
        rsize = align(len(blob), fa)
        table += struct.pack("<8sIIIIIIHHI", n, vsize, rva, rsize, raw if rsize else 0,
                             0, 0, 0, 0, flags)
        body += blob.ljust(rsize, b"\0")
        raw += rsize
        end = rva + vsize
    dirs = [(0, 0)] * 16
    if imports:
        dirs[1] = (SLOT_OFF + desc_off, len(desc))
        dirs[12] = (SLOT_OFF, table_len)
    opt = struct.pack("<HBBIIIII", 0x20B, 14, 0, align(len(code), fa),
                      align(len(data), fa) + align(len(idata), fa), align(bss, fa),
                      CODE_OFF + entry, CODE_OFF)
    opt += struct.pack("<QIIHHHHHHIIIIHH", base, sa, fa, 6, 0, 0, 0, 6, 0, 0,
                       align(end, sa), hdr_size, 0, subsystem,
                       0x8100)  # NX_COMPAT | TERMINAL_SERVER_AWARE, no ASLR: there are no relocs
    opt += struct.pack("<QQQQII", 0x100000, 0x1000, 0x100000, 0x1000, 0, 16)
    opt += b"".join(struct.pack("<II", *d) for d in dirs)
    # RELOCS_STRIPPED | EXECUTABLE | LARGE_ADDRESS_AWARE
    coff = struct.pack("<HHIIIHH", 0x8664, len(secs), 0, 0, 0, len(opt), 0x23)
    dos = b"MZ".ljust(0x3C, b"\0") + struct.pack("<I", 0x40)
    img = (dos + b"PE\0\0" + coff + opt + table).ljust(hdr_size, b"\0") + body
    return img, slots
