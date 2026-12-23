"""Split an instruction word into named fields, so a wrong bit gets a name."""

_R = "Rn:5 Rd:5"
_T = "Rn:5 Rt:5"
_A64 = [
    ("move wide", "sf:1 opc:2 100101 hw:2 imm16:16 Rd:5"),
    ("add/sub immediate", "sf:1 op:1 S:1 100010 sh:1 imm12:12 " + _R),
    ("logical immediate", "sf:1 opc:2 100100 N:1 immr:6 imms:6 " + _R),
    ("bitfield", "sf:1 opc:2 100110 N:1 immr:6 imms:6 " + _R),
    ("extract", "sf:1 00 100111 N:1 0 Rm:5 imms:6 " + _R),
    ("pc-relative address", "op:1 immlo:2 10000 immhi:19 Rd:5"),
    ("branch", "op:1 00101 imm26:26"),
    ("conditional branch", "01010100 imm19:19 o0:1 cond:4"),
    ("compare and branch", "sf:1 011010 op:1 imm19:19 Rt:5"),
    ("test and branch", "b5:1 011011 op:1 b40:5 imm14:14 Rt:5"),
    ("branch to register", "1101011 opc:4 11111 op3:6 Rn:5 op4:5"),
    ("exception", "11010100 opc:3 imm16:16 op2:3 LL:2"),
    ("system", "1101010100 L:1 op0:2 op1:3 CRn:4 CRm:4 op2:3 Rt:5"),
    ("logical register", "sf:1 opc:2 01010 shift:2 N:1 Rm:5 imm6:6 " + _R),
    ("add/sub shifted register", "sf:1 op:1 S:1 01011 shift:2 0 Rm:5 imm6:6 " + _R),
    ("add/sub extended register", "sf:1 op:1 S:1 01011 opt:2 1 Rm:5 option:3 imm3:3 " + _R),
    ("add/sub with carry", "sf:1 op:1 S:1 11010000 Rm:5 000000 " + _R),
    ("conditional compare", "sf:1 op:1 S:1 11010010 Rm/imm5:5 cond:4 imm:1 o2:1 Rn:5 o3:1 nzcv:4"),
    ("conditional select", "sf:1 op:1 S:1 11010100 Rm:5 cond:4 op2:2 " + _R),
    ("2-source (div, shift by register)", "sf:1 0 S:1 11010110 Rm:5 opcode:6 " + _R),
    ("1-source (clz, rev)", "sf:1 1 S:1 11010110 opcode2:5 opcode:6 " + _R),
    ("3-source (madd, umulh)", "sf:1 op54:2 11011 op31:3 Rm:5 o0:1 Ra:5 " + _R),
    ("load literal", "opc:2 011 V:1 00 imm19:19 Rt:5"),
    ("load/store pair", "opc:2 101 V:1 0 mode:2 L:1 imm7:7 Rt2:5 " + _T),
    ("load/store unsigned offset", "size:2 111 V:1 01 opc:2 imm12:12 " + _T),
    ("load/store imm9", "size:2 111 V:1 00 opc:2 0 imm9:9 mode:2 " + _T),
    ("load/store register offset", "size:2 111 V:1 00 opc:2 1 Rm:5 option:3 S:1 10 " + _T),
    ("atomic memory", "size:2 111 V:1 00 A:1 R:1 1 Rs:5 o3:1 opc:3 00 " + _T),
    ("load/store exclusive", "size:2 001000 o2:1 L:1 o1:1 Rs:5 o0:1 Rt2:5 " + _T),
    ("SIMD three same", "0 Q:1 U:1 01110 size:2 1 Rm:5 opcode:5 1 " + _R),
    ("SIMD across lanes", "0 Q:1 U:1 01110 size:2 11000 opcode:5 10 " + _R),
    ("SIMD two-register misc", "0 Q:1 U:1 01110 size:2 10000 opcode:5 10 " + _R),
    ("SIMD three different", "0 Q:1 U:1 01110 size:2 1 Rm:5 opcode:4 00 " + _R),
    ("SIMD copy", "0 Q:1 op:1 01110000 imm5:5 0 imm4:4 1 " + _R),
    ("SIMD table", "0 Q:1 001110000 Rm:5 0 len:2 op:1 00 " + _R),
    ("SIMD permute", "0 Q:1 001110 size:2 0 Rm:5 0 opcode:3 10 " + _R),
    ("SIMD extract", "0 Q:1 101110000 Rm:5 0 imm4:4 0 " + _R),
    ("SIMD modified immediate", "0 Q:1 op:1 0111100000 abc:3 cmode:4 o2:1 1 defgh:5 Rd:5"),
    ("SIMD shift immediate", "0 Q:1 U:1 011110 immh:4 immb:3 opcode:5 1 " + _R),
    ("SIMD by element", "0 Q:1 U:1 01111 size:2 L:1 M:1 Rm:4 opcode:4 H:1 0 " + _R),
    ("SIMD load/store multiple", "0 Q:1 001100 post:1 L:1 0 Rm:5 opcode:4 size:2 " + _T),
    ("SIMD load/store single", "0 Q:1 001101 post:1 L:1 R:1 Rm:5 opcode:3 S:1 size:2 " + _T),
    ("FP 1-source", "00011110 ftype:2 1 opcode:6 10000 " + _R),
    ("FP compare", "00011110 ftype:2 1 Rm:5 op:2 1000 Rn:5 opc2:5"),
    ("FP immediate", "00011110 ftype:2 1 imm8:8 100 imm5:5 Rd:5"),
    ("FP conditional select", "00011110 ftype:2 1 Rm:5 cond:4 11 " + _R),
    ("FP 2-source", "00011110 ftype:2 1 Rm:5 opcode:4 10 " + _R),
    ("FP 3-source", "00011111 ftype:2 o1:1 Rm:5 o0:1 Ra:5 " + _R),
    ("FP/integer convert", "sf:1 0011110 ftype:2 1 rmode:2 opcode:3 000000 " + _R),
]


def _compile(spec):
    pos, mask, val, fl = 32, 0, 0, []
    for tok in spec.split():
        if ":" in tok:
            name, n = tok.rsplit(":", 1)
            pos -= int(n)
            fl.append((name, pos, int(n)))
        else:
            pos -= len(tok)
            mask |= ((1 << len(tok)) - 1) << pos
            val |= int(tok, 2) << pos
    assert pos == 0, spec
    return mask, val, fl


_TABLE = [(name,) + _compile(spec) for name, spec in _A64]


def const_move(w):
    """(sf, Rd, value) when the word only loads a constant: movz, movn or orr from zr."""
    name, f = classify(w)
    f = {k: v[0] for k, v in f.items()}
    if not name or f.get("Rd") == 31:       # orr Rd=31 writes sp, movz Rd=31 writes nothing
        return None
    size = 64 if f.get("sf") else 32
    ones = (1 << size) - 1
    if name == "move wide" and f["opc"] in (0, 2) and (size == 64 or f["hw"] < 2):
        v = f["imm16"] << 16 * f["hw"]
        return f["sf"], f["Rd"], v if f["opc"] == 2 else ~v & ones
    if name == "logical immediate" and f["opc"] == 1 and f["Rn"] == 31 and (f["sf"] or not f["N"]):
        n = (f["N"] << 6 | ~f["imms"] & 63).bit_length() - 1
        if n < 1:
            return None
        e = 1 << n
        s, r = f["imms"] & e - 1, f["immr"] & e - 1
        if s == e - 1:
            return None
        x = (1 << s + 1) - 1
        x = (x >> r | x << e - r) & (1 << e) - 1
        return f["sf"], f["Rd"], sum(x << i for i in range(0, size, e))
    return None


_SIGNED = {"imm26", "imm19", "imm14", "imm9", "imm7"}


def classify(word):
    for name, mask, val, fl in _TABLE:
        if word & mask == val:
            return name, {n: (word >> p & (1 << w) - 1, p, w) for n, p, w in fl}
    return None, {}


def _show(name, v, w, addr, names):
    s = "%d" % v
    if name in _SIGNED and v >> (w - 1):
        v -= 1 << w
        s = "%d" % v
    if name in ("imm26", "imm19", "imm14") and addr is not None:
        t = addr + 4 * v
        s += " (%+d -> %s)" % (4 * v, names.get(t, hex(t)))
    elif v > 9 or name in ("imm16", "imm12"):
        s += " (0x%x)" % v if v >= 0 else ""
    return s


def diff_a64(wrote, need, addr, names):
    """Explain wrote != need. -> list of lines."""
    cw, fw = classify(wrote)
    cn, fn = classify(need)
    if cw and cw == cn:
        out = []
        for n, (v, p, w) in fn.items():
            if fw[n][0] != v:
                bits = "bits %d:%d" % (p + w - 1, p) if w > 1 else "bit %d" % p
                out.append("%s [%s]: wrote %s, need %s" % (
                    n, bits, _show(n, fw[n][0], w, addr, names), _show(n, v, w, addr, names)))
        return out
    x, runs, i = wrote ^ need, [], 31
    while i >= 0:
        if x >> i & 1:
            j = i
            while j > 0 and x >> (j - 1) & 1:
                j -= 1
            runs.append("%d" % i if i == j else "%d:%d" % (i, j))
            i = j
        i -= 1
    return ["encoding class: wrote %s, need %s; bits differ: %s" % (
        cw or "unlisted", cn or "unlisted", ", ".join(runs))]


# ---------------------------------------------------------------- x86-64
_NO_MODRM_0F = set([0x05, 0x06, 0x07, 0x08, 0x09, 0x0B, 0x0E, 0x77, 0xA0, 0xA1, 0xA2, 0xA8, 0xA9, 0xAA]
                   + list(range(0x30, 0x38)) + list(range(0x80, 0x90)) + list(range(0xC8, 0xD0)))


def _modrm1(op):
    if op < 0x40:
        return op & 7 < 4
    return op in (0x63, 0x69, 0x6B, 0xC0, 0xC1, 0xC6, 0xC7, 0xF6, 0xF7, 0xFE, 0xFF) \
        or 0x80 <= op <= 0x8F or 0xD0 <= op <= 0xD3 or 0xD8 <= op <= 0xDF


def split_x86(b):
    """-> ordered dict of byte-level parts."""
    d, i, b = {}, 0, bytes(b)
    while i < len(b) and b[i] in (0x66, 0xF2, 0xF3, 0xF0, 0x2E, 0x36, 0x3E, 0x26, 0x64, 0x65, 0x67):
        i += 1
    if i:
        d["prefix"] = b[:i].hex(" ")
    if i >= len(b):
        return d
    modrm = True
    if b[i] in (0xC4, 0xC5, 0x62):
        n = {0xC5: 2, 0xC4: 3, 0x62: 4}[b[i]]
        d["VEX/EVEX"] = b[i:i + n].hex(" ")
        i += n
        d["opcode"] = b[i:i + 1].hex()
        modrm = b[i:i + 1] != b"\x77"
        i += 1
    else:
        if b[i] & 0xF0 == 0x40:
            r = b[i]
            d["REX"] = "%02x (W%d R%d X%d B%d)" % (r, r >> 3 & 1, r >> 2 & 1, r >> 1 & 1, r & 1)
            i += 1
        j = i + 1
        if b[i:i + 1] == b"\x0f":
            j = i + (3 if b[i + 1:i + 2] in (b"\x38", b"\x3a") else 2)
            modrm = j - i == 3 or (len(b) > i + 1 and b[i + 1] not in _NO_MODRM_0F)
        else:
            modrm = i < len(b) and _modrm1(b[i])
        d["opcode"] = b[i:j].hex(" ")
        i = j
    if modrm and i < len(b):
        m = b[i]
        mod, rm = m >> 6, m & 7
        d["ModRM"] = "%02x (mod%d reg%d rm%d)" % (m, mod, m >> 3 & 7, rm)
        i += 1
        base = None
        if mod != 3 and rm == 4 and i < len(b):
            s = b[i]
            base = s & 7
            d["SIB"] = "%02x (scale%d index%d base%d)" % (s, 1 << (s >> 6), s >> 3 & 7, base)
            i += 1
        n = {1: 1, 2: 4}.get(mod, 0)
        if mod == 0 and (rm == 5 or base == 5):
            n = 4
        if n:
            d["disp%d" % (8 * n)] = "%s (%d)" % (b[i:i + n].hex(" "), int.from_bytes(b[i:i + n], "little", signed=True))
            i += n
    if i < len(b):
        d["imm/rel"] = "%s (%d)" % (b[i:].hex(" "), int.from_bytes(b[i:], "little", signed=True))
    return d


def diff_x86(wrote, need):
    a, b = split_x86(wrote), split_x86(need)
    keys = list(b) + [k for k in a if k not in b]
    out = ["%s: wrote %s, need %s" % (k, a.get(k, "none"), b.get(k, "none"))
           for k in keys if a.get(k) != b.get(k)]
    if len(wrote) != len(need):
        out.append("length: wrote %d bytes, need %d (later addresses shift, recheck every displacement that crosses here)"
                   % (len(wrote), len(need)))
    return out
