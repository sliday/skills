"""mc words: check hand-written instruction words against their stated intent."""
import argparse
import collections
import json
import os
import re
import struct
import sys

from . import fields, oracle
from .common import die, host, norm_arch
from .layout import FORMATS, addresses

HELP = "check a hand-written hex listing (WORD ; intent) and write the raw bytes"

SYNTAX = """listing syntax, one instruction per line:
  d2800540            ; mov x0, #42          arm64: the 32-bit word as a number
  b8 01 00 00 00      ; mov eax, 1           x86-64: bytes in memory order, Intel syntax
  name:                                      label (may share the line with a word)
  54ffffa1 ; b.ne loop                       target = label, +offset, #offset, or bare address
  90007ff0 ; adrp x16, slot_write            page of the symbol is taken for you
  f9400210 ; ldr x16, [x16, slot_write@PAGEOFF]     low 12 bits
  ff 15 fa ef ff 00   ; call [rip + slot_puts]      displacement is taken for you
  .org ADDR | .arch A | .equ NAME EXPR       EXPR: numbers, names, '.', + - * ( )
  .byte .half .word(4) .quad .float .double EXPR, ...   .ascii .asciz "text"   .zero N
  .align N[, fill]                           N in BYTES, not a power-of-two exponent
  .globl NAME                                for build and --s: export only these labels (default: all)
  # comment, or a second ';' after the intent"""

NUM = r"(?:0[xX][0-9a-fA-F]+|0[bB][01]+|\d+)"
SYM = r"[A-Za-z_.$][\w.$]*"
A64_BRANCH = re.compile(r"^(b|bl|b\.\w+|bc\.\w+|cbn?z|tbn?z|cb[bh]?(?:gt|ge|hi|hs|eq|ne|lt|le|lo|ls)|adr|adrp)$")
X86_BRANCH = re.compile(r"^(jmp|call|j[a-z]{1,4}|loop|loopn?e|loopn?z|xbegin)$")
RESERVED = re.compile(r"^([xw]\d+|[vqdshbz]\d+|sp|wsp|xzr|wzr|lr|fp|[re]?[abcd]x|[re]?[sd]i|[re]?[sb]p|r\d+[dwb]?|"
                      r"[abcd][lh]|[xyz]mm\d+|rip|lsl|lsr|asr|ror|uxtw|sxtw|eq|ne|lt|gt|le|ge|hi|lo|ls|hs|cs|cc|mi|pl|vs|vc|al|byte|word|dword|qword|ptr|rel)$", re.I)


LABELS = set()      # labels of the last parsed listing
GLOBALS = set()     # its .globl names
ALIGN = [16]        # its strictest .align
MAX_FILL = 1 << 28


class Bad(Exception):
    pass


def evaluate(expr, syms, here):
    toks = re.findall(r"%s|%s|[()+\-*]|\S" % (NUM, SYM), expr)
    pos = [0]

    def peek():
        return toks[pos[0]] if pos[0] < len(toks) else None

    def atom():
        t = peek()
        pos[0] += 1
        if t is None:
            raise Bad("incomplete expression %r" % expr)
        if t == "(":
            v = add()
            if peek() != ")":
                raise Bad("missing ) in %r" % expr)
            pos[0] += 1
            return v
        if t == "-":
            return -atom()
        if t == "+":
            return atom()
        if re.fullmatch(NUM, t):
            if re.fullmatch(r"0\d+", t) and int(t):
                raise Bad("%r: a leading zero means octal to the assembler, write decimal or 0x" % t)
            return int(t, 0) if not re.fullmatch(r"0\d+", t) else 0
        if t == ".":
            return here
        if re.fullmatch(SYM, t):
            if t in syms:
                return syms[t]
            raise Bad("unknown name %r" % t)
        raise Bad("cannot read %r in %r" % (t, expr))

    def mul():
        v = atom()
        while peek() == "*":
            pos[0] += 1
            v *= atom()
        return v

    def add():
        v = mul()
        while peek() in ("+", "-"):
            op = toks[pos[0]]
            pos[0] += 1
            v = v + mul() if op == "+" else v - mul()
        return v
    v = add()
    if pos[0] != len(toks):
        raise Bad("cannot read expression %r" % expr)
    return v


def split_ops(s):
    out, depth, cur = [], 0, ""
    for c in s:
        if c in "[({":
            depth += 1
        elif c in "])}":
            depth -= 1
        if c == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += c
    if cur.strip():
        out.append(cur.strip())
    return out


def split_quoted(s):
    """Operands of .byte style directives; commas inside quotes survive."""
    return [x.strip() for x in re.findall(r"""(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])'|[^,])+""", s)]


def strip_comment(s):
    """Cut '//' and '# ' comments, outside quotes. '#42' is an immediate."""
    q = None
    i = 0
    while i < len(s):
        c = s[i]
        if q:
            if c == "\\":
                i += 1
            elif c == q:
                q = None
        elif c == '"':
            q = c
        elif s.startswith("//", i) or (c == "#" and (i == 0 or s[i - 1].isspace()) and (i + 1 == len(s) or s[i + 1].isspace())):
            return s[:i]
        i += 1
    return s


DATA = {".byte": 1, ".half": 2, ".hword": 2, ".short": 2, ".word": 4, ".long": 4, ".quad": 8, ".xword": 8}
FLOAT = {".float": "<f", ".double": "<d"}


class Item:
    __slots__ = ("line", "kind", "addr", "raw", "intent", "src", "oracle", "wtext", "ntext", "status", "msg", "size", "fill")

    def __init__(self, line, kind, addr, size):
        self.line, self.kind, self.addr, self.size = line, kind, addr, size
        self.raw = self.oracle = self.intent = self.wtext = self.ntext = self.fill = None
        self.status, self.msg, self.src = "ok", [], ""


def parse(text, arch, org):
    """Two passes: addresses first, then expressions. -> items, syms, arch, org, errors"""
    errs, items, syms, equs = [], [], {}, []
    LABELS.clear()
    GLOBALS.clear()
    ALIGN[0] = 16
    forced_org = org is not None
    forced_arch = arch is not None
    arch = norm_arch(arch) if forced_arch else host()["arch"]
    base = org if forced_org else 0
    pc = base
    for n, line in enumerate(text.splitlines(), 1):
        line = line.replace("\u00a0", " ")
        if line.lstrip().startswith(("#", "//")):
            continue
        s = strip_comment(line).strip()
        while True:
            m = re.match(r"^(%s):\s*" % SYM, s)
            if not m:
                break
            name = m.group(1)
            if RESERVED.match(name):
                errs.append((n, "label %r is a register or operand keyword, rename it" % name))
            elif name in syms:
                errs.append((n, "label %r defined twice" % name))
            syms[name] = pc
            LABELS.add(name)
            s = s[m.end():]
        if not s or s.startswith(";"):
            continue
        try:
            if s.startswith("."):
                parts = s.split(None, 1)
                d, rest = parts[0].lower(), (parts[1] if len(parts) > 1 else "")
                if not re.search(r'"', rest):
                    rest = rest.split(";")[0].strip()
                if d in (".org", ".arch"):
                    if items:
                        raise Bad("%s must come before the first word" % d)
                    if d == ".arch":
                        if not forced_arch:
                            arch = norm_arch(rest)
                        elif norm_arch(rest) != arch:
                            raise Bad("listing says .arch %s, command line says %s" % (rest, arch))
                    elif not forced_org:
                        base = evaluate(rest, syms, pc)
                        for k in syms:
                            if syms[k] == pc:
                                syms[k] = base
                        pc = base
                    continue
                if d in (".equ", ".set"):
                    m = re.match(r"(%s)\s*[,=\s]\s*(.+)$" % SYM, rest)
                    if not m:
                        raise Bad(".equ wants NAME EXPR")
                    if RESERVED.match(m.group(1)):
                        raise Bad("name %r is a register or operand keyword, rename it" % m.group(1))
                    if m.group(1) in syms:
                        raise Bad("%r defined twice" % m.group(1))
                    equs.append((n, m.group(1), m.group(2), pc))
                    continue
                if d in (".globl", ".global"):
                    GLOBALS.update(x for x in re.split(r"[\s,]+", rest) if x)
                    continue
                if d == ".text":
                    continue
                if d in (".align", ".balign"):
                    a = split_ops(rest)
                    al = evaluate(a[0], syms, pc) if a else 0
                    if al <= 0 or al & (al - 1):
                        raise Bad(".align wants a power of two, in bytes")
                    if al > MAX_FILL:
                        raise Bad(".align %d is too large" % al)
                    ALIGN[0] = max(ALIGN[0], al)
                    it = Item(n, "data", pc, -pc % al)
                    it.raw = bytes([evaluate(a[1], syms, pc) & 255 if len(a) > 1 else 0]) * it.size
                elif d in (".zero", ".space", ".skip"):
                    z = evaluate(rest, syms, pc)
                    if not 0 <= z <= MAX_FILL:
                        raise Bad("%s %d: size must be 0 to 0x%x" % (d, z, MAX_FILL))
                    it = Item(n, "data", pc, z)
                    it.raw = bytes(it.size)
                elif d in (".ascii", ".asciz", ".string"):
                    q = re.findall(r'"((?:\\.|[^"\\])*)"', rest)
                    if not re.fullmatch(r'"(?:\\.|[^"\\])*"(?:[\s,]*"(?:\\.|[^"\\])*")*\s*(?:;.*)?', rest):
                        raise Bad('%s wants "text", with inner quotes written \\"' % d)
                    raw = b""
                    for x in q:
                        raw += re.sub(rb"\\(x[0-9a-fA-F]{1,2}|[0-7]{1,3}|.)", _esc, x.encode("utf-8"))
                        if d != ".ascii":
                            raw += b"\0"
                    it = Item(n, "data", pc, len(raw))
                    it.raw = raw
                elif d in DATA or d in FLOAT:
                    ops = split_quoted(rest)
                    if not ops or re.search(r"^\s*,|,\s*(,|$)", re.sub(r"'(?:\\.|[^'\\])'", "x", rest)):
                        raise Bad("%s wants values, and one is empty" % d)
                    w = DATA.get(d) or (4 if d == ".float" else 8)
                    it = Item(n, "data", pc, w * len(ops))
                    it.fill = (d, ops)
                else:
                    raise Bad("unknown directive %s" % d)
                it.src = s
                items.append(it)
                pc += it.size
                continue
            # an instruction
            hexs, sep, intent = s.partition(";")
            intent = intent.split(";")[0].strip()
            h = hexs.strip().lower()
            if arch == "arm64":
                h = re.sub(r"^0x", "", h).replace("_", "")
                if not re.fullmatch(r"[0-9a-f]{8}", h):
                    raise Bad("want one 8-digit hex word before ';', got %r%s" % (hexs.strip(), " (x86 bytes? put .arch x86_64 first)"
                              if re.fullmatch(r"(?:[0-9a-f]{2}\s*)+", h) else ""))
                raw = struct.pack("<I", int(h, 16))
                if pc % 4:
                    raise Bad("instruction at 0x%x is not 4-byte aligned, add .align 4 after the data" % pc)
            else:
                h = re.sub(r"0x|[\s,_]", "", h)
                if not re.fullmatch(r"(?:[0-9a-f]{2})+", h):
                    raise Bad("want hex byte pairs before ';', got %r" % hexs.strip())
                raw = bytes.fromhex(h)
            it = Item(n, "insn", pc, len(raw))
            it.raw, it.intent, it.src = raw, intent, s
            items.append(it)
            pc += len(raw)
        except Bad as e:
            errs.append((n, str(e)))
            if arch == "arm64" and not s.startswith("."):
                pc += 4         # keep later addresses meaningful
    for g in sorted(GLOBALS - LABELS):
        errs.append((0, ".globl %s: no such label" % g))
    pend = equs
    while pend:
        rest_ = []
        for e in pend:
            try:
                syms[e[1]] = evaluate(e[2], syms, e[3])
            except Bad as x:
                rest_.append(e + (str(x),))
        if len(rest_) == len(pend):
            errs += [(e[0], e[-1]) for e in rest_]
            break
        pend = [e[:4] for e in rest_]
    for it in items:
        if it.fill:
            d, ops = it.fill
            try:
                if d in FLOAT:
                    it.raw = b"".join(struct.pack(FLOAT[d], float(o)) for o in ops)
                else:
                    w, raw = DATA[d], b""
                    for o in ops:
                        m = re.fullmatch(r"'(\\.|[^'\\])'", o)
                        if m:
                            v = re.sub(rb"\\(.)", _esc, m.group(1).encode())[0]
                        else:
                            v = evaluate(o, syms, it.addr)
                        if not -(1 << 8 * w - 1) <= v < 1 << 8 * w:
                            raise Bad("%s does not fit %s" % (o, d))
                        raw += (v & (1 << 8 * w) - 1).to_bytes(w, "little")
                    it.raw = raw
            except (Bad, ValueError) as e:
                errs.append((it.line, str(e)))
                it.raw = bytes(it.size)
    return items, syms, arch, base, errs


def _esc(m):
    x = m.group(1)
    if x[:1] == b"x" and len(x) > 1:
        return bytes([int(x[1:], 16)])
    if x.isdigit():
        return bytes([int(x, 8) & 255])
    return {b"n": b"\n", b"t": b"\t", b"r": b"\r", b"0": b"\0", b"e": b"\x1b", b"a": b"\a", b"b": b"\b"}.get(x, x)


def target(op, syms, addr):
    """Branch operand -> absolute address."""
    op = op.strip()
    op = re.sub(r"@PAGE$", "", op, flags=re.I)
    if re.match(r"^#?\s*[+-]", op) or op.startswith("#"):
        return addr + evaluate(op.lstrip("#"), syms, addr)
    return evaluate(op, syms, addr)


def subst(text, syms, addr):
    """Replace listing names by numbers in an ordinary operand list."""
    def lo12(m):
        return str(evaluate(m.group(1), syms, addr) & 0xFFF)
    text = re.sub(r":lo12:\s*(%s(?:\s*[+-]\s*%s)?)" % (SYM, NUM), lo12, text)
    text = re.sub(r"(%s)@PAGEOFF" % SYM, lo12, text, flags=re.I)

    def one(m):
        t = m.group(0)
        return str(syms[t]) if t in syms and not RESERVED.match(t) else t
    return re.sub(r"(?<![\w.$%%])%s" % SYM, one, text)


def prepare(it, syms, arch):
    """Intent -> (asm text, position independent) or bytes computed here."""
    s = re.sub(r"\s+", " ", it.intent)
    mn, _, rest = s.partition(" ")
    m = mn.lower()
    ops = split_ops(rest)
    if mn.startswith("."):
        raise Bad("%s is a directive and checks nothing: name the instruction, or put raw data on its own .word/.byte line" % mn)
    z = re.search(r"(?<![\w.$%])0\d+(?![\w.])", rest)
    if z and int(z.group(0)):
        raise Bad("%r: a leading zero means octal to the assembler, write decimal or 0x" % z.group(0))
    if arch == "arm64":
        if m.startswith("ldr") and re.search(r",\s*=", rest):
            raise Bad("ldr = needs a literal pool: place the value yourself (name: .quad V) and write `ldr %s, name`" % ops[0])
        lit = m in ("ldr", "ldrsw", "prfm") and len(ops) == 2 and not ops[1].startswith(("[", "="))
        if (A64_BRANCH.match(m) or lit) and ops:
            t = target(ops[-1], syms, it.addr)
            if m == "adrp":
                r = re.fullmatch(r"x(\d+)|(xzr)", ops[0].lower())
                if not r or int(r.group(1) or 31) > (30 if r.group(1) else 31):
                    raise Bad("adrp wants an x register")
                d = (t >> 12) - (it.addr >> 12)
                if not -(1 << 20) <= d < 1 << 20:
                    raise Bad("adrp target 0x%x is out of reach (+-4 GiB)" % t)
                d &= 0x1FFFFF
                return struct.pack("<I", 0x90000000 | (d & 3) << 29 | (d >> 2) << 5 | int(r.group(1) or 31))
            ops[-1] = ".%+d" % (t - it.addr)
            return mn + " " + ", ".join(ops[:-1] + [ops[-1]])
        return mn + " " + subst(rest, syms, it.addr)
    bare = re.sub(r"^(short|near ptr|near)\s+", "", rest.strip(), flags=re.I)
    if X86_BRANCH.match(m) and bare and "[" not in bare and not bare.startswith("*") \
            and "(" not in bare and "%" not in bare and not (RESERVED.match(bare)):
        t = target(bare, syms, it.addr)
        return ".att_syntax; %s .%+d; .intel_syntax noprefix" % (mn, t - it.addr)
    end = it.addr + len(it.raw)
    s = re.sub(r"\[\s*rel\s+", "[rip + ", s, flags=re.I)

    def rip(mm):
        inner = mm.group(1)
        names = [x for x in re.findall(SYM, inner) if x in syms]
        v = evaluate(inner, syms, it.addr)
        return "[rip %+d]" % (v - end if names else v)
    s = re.sub(r"\[\s*rip\s*([+-][^\]]+)\]", rip, s, flags=re.I)
    s = re.sub(r"(%s(?:\s*[+-]\s*%s)?)\(%%rip\)" % (SYM, NUM),
               lambda mm: "%d(%%rip)" % (evaluate(mm.group(1), syms, it.addr) - end), s)
    s = re.sub(r"\b(byte|word|dword|qword|xmmword|ymmword|zmmword)\s+\[", r"\1 ptr [", s, flags=re.I)
    mn, _, rest = s.partition(" ")      # a label may share its name with the mnemonic
    s = mn + " " + subst(rest, syms, it.addr)
    if "%" in s:
        s = ".att_syntax; %s; .intel_syntax noprefix" % s
    return s


def check(items, syms, arch):
    insns = [i for i in items if i.kind == "insn"]
    names = {}
    for k, v in syms.items():
        names.setdefault(v, k)
    todo = []
    for it in insns:
        if not it.intent:
            it.status, it.msg = "bad", ["no intent: write what you meant after ';'"]
            continue
        try:
            p = prepare(it, syms, arch)
        except Bad as e:
            it.status, it.msg = "bad", ["intent: %s" % e]
            continue
        if isinstance(p, bytes):
            it.oracle = p
        else:
            todo.append((it, p))
    for (it, _), r in zip(todo, oracle.asm_each([p for _, p in todo], arch)):
        if isinstance(r, str):
            it.status, it.msg = "bad", ["intent does not assemble: %s" % r]
        elif not r:
            it.status, it.msg = "bad", ["intent is not an instruction"]
        elif arch == "arm64" and len(r) != 4:
            it.status, it.msg = "bad", ["intent is %d bytes, not one instruction" % len(r)]
        else:
            it.oracle = r
    if arch == "arm64":         # movprfx is only legal with the right partner after it
        pairs = [(y, "%s; %s" % (p, q)) for (x, p), (y, q) in zip(todo, todo[1:])
                 if x.intent.lower().startswith("movprfx") and x.oracle and y.oracle and y.addr == x.addr + 4]
        for (y, _), r in zip(pairs, oracle.asm_each([p for _, p in pairs], arch) if pairs else []):
            if isinstance(r, str) and "movprfx" in r:
                y.status, y.msg, y.oracle = "bad", ["after that movprfx: %s" % r], None
    if not insns:
        return
    wt = oracle.dis_each([(i.addr, i.raw) for i in insns], arch)
    for it, t in zip(insns, wt):
        it.wtext = " ; ".join(t)
    diff = [i for i in insns if i.oracle is not None and i.oracle != i.raw]
    for it, t in zip(diff, oracle.dis_each([(i.addr, i.oracle) for i in diff], arch) if diff else []):
        it.ntext = " ; ".join(t)
        same = it.ntext == it.wtext and "<unknown>" not in it.wtext
        if same and reserved(it.raw, it.oracle, arch, it.wtext):
            it.status = "bad"
            it.msg = ["reads the same, but it sets reserved bits: the CPU may fault on it. Use %s" % show(it.oracle, arch)]
            continue
        if arch == "arm64" and not same:
            c = fields.const_move(struct.unpack("<I", it.raw)[0])
            same = c is not None and c == fields.const_move(struct.unpack("<I", it.oracle)[0])
        if same:
            it.status = "note"
            it.msg = ["same instruction, other encoding: the assembler picks %s" % show(it.oracle, arch)
                      + (" (%d bytes, yours is %d)" % (len(it.oracle), len(it.raw)) if len(it.oracle) != len(it.raw) else "")]
            continue
        it.status = "bad"
        if arch == "arm64":
            it.msg = fields.diff_a64(*(struct.unpack("<I", x)[0] for x in (it.raw, it.oracle)), addr=it.addr, names=names)
            (k1, f1), (k2, f2) = (fields.classify(struct.unpack("<I", x)[0]) for x in (it.raw, it.oracle))
            if k1 == k2 and any(n in f1 and abs(f1[n][0] - f2[n][0]) == 1 for n in ("imm26", "imm19", "imm14")) and re.match(r"(b|bl|b\.\w+|cbn?z|tbn?z)\s", it.wtext):
                it.msg.append("one instruction off: count from the branch itself, it is 0")
        else:
            it.msg = fields.diff_x86(it.raw, it.oracle)


def reserved(raw, need, arch, text=""):
    """LLVM's disassembler ignores should-be-one bits (arm64 exclusives, fcmp #0)
    and reserved EVEX bits, so equal text proves nothing for these."""
    if arch == "x86_64":
        return len(raw) == len(need) and raw[:1] == need[:1] == b"\x62"
    if re.match(r"(ldt|ldat|stt|stlt)\w*xr|cas\w*t\b|addg|subg", text):
        return True
    a, b = (fields.classify(struct.unpack("<I", x)[0])[0] for x in (raw, need))
    return a == b and a in ("load/store exclusive", "FP compare")


def show(raw, arch):
    if arch == "arm64" and len(raw) == 4:
        return "%08x" % struct.unpack("<I", raw)[0]
    return raw.hex(" ")


def to_asm(items, syms, arch, base):
    """Listing -> .s of .inst/.byte lines, to link hand words with a C harness."""
    by = {}
    for k, v in syms.items():
        by.setdefault(v, []).append(k)
    out = [".text", ".p2align %d" % (ALIGN[0].bit_length() - 1)]
    end = items[-1].addr + items[-1].size if items else base
    labels = {a: [k for k in by.get(a, []) if k in LABELS] for a in [i.addr for i in items] + [end]}
    done = set()
    for it in items + [None]:
        a = it.addr if it else end
        if a not in done:
            done.add(a)
            for k in labels.get(a, []):
                if k in GLOBALS if GLOBALS else not k.startswith((".", "L")):
                    out.append(".globl " + k)
                out.append(k + ":")
        if it is None:
            break
        if it.kind == "insn" and arch == "arm64":
            out.append("    .inst 0x%s" % show(it.raw, arch) + ("  // " + it.intent if it.intent else ""))
        elif it.raw:
            for k in range(0, len(it.raw), 16):
                out.append("    .byte " + ", ".join("0x%02x" % x for x in it.raw[k:k + 16]))
    return "\n".join(out) + "\n"


def immovable(r):
    """Why this code breaks when a linker moves it: check it again at a shifted
    address. -> [(line, message)]"""
    out = [(i.line, "adrp depends on the final page, and linked code moves: use adr") for i in r["items"]
           if i.kind == "insn" and i.intent and i.intent.lower().startswith("adrp")]
    if r["base"] % ALIGN[0]:
        out.append((0, ".org 0x%x is not a multiple of .align %d, so padding changes when linked" % (r["base"], ALIGN[0])))
        return out
    new = r["base"] + 0x100000 + ALIGN[0]
    items, syms, arch, _b, errs = parse(r["text"], r["arch"], new)
    check(items, syms, arch)
    seen = {n for n, _ in out}
    for a, b in zip(r["items"], items):
        if a.line not in seen and (b.status == "bad" or a.raw != b.raw):
            out.append((a.line, "%s holds an absolute address, and linked code moves: refer to labels with adr/rip/branches, "
                        "or use `mc emit`, which keeps addresses" % (a.intent or a.src)))
    return out + [e for e in errs if e[0] not in seen]


def out_path(out, inputs):
    """Refuse outputs that would destroy an input or cannot be written."""
    if os.path.isdir(out):
        die("-o %s is a directory, name a file in it" % out)
    d = os.path.dirname(os.path.abspath(out))
    if not os.path.isdir(d):
        die("-o %s: no directory %s" % (out, d))
    for i in inputs:
        if i and os.path.exists(out) and os.path.exists(i) and os.path.samefile(out, i):
            die("-o %s would overwrite the input" % out)


def drop(out):
    """A failed run must not leave the last good output: the next step would use it."""
    if out and os.path.isfile(out):
        os.unlink(out)
        return ["removed stale %s" % out]
    return []


def load(path, arch=None, org=None):
    """Parse and check a listing. -> dict(items, syms, arch, base, errors, code)"""
    try:
        with (sys.stdin if path == "-" else open(path, encoding="utf-8-sig")) as f:
            text = f.read().lstrip("\ufeff")
    except (OSError, UnicodeDecodeError) as e:
        die("cannot read listing %s: %s" % (path, e))
    items, syms, arch, base, errs = parse(text, arch, org)
    check(items, syms, arch)
    return {"items": items, "syms": syms, "arch": arch, "base": base, "errors": errs, "text": text,
            "code": b"".join(i.raw for i in items)}


def failures(r, path):
    """-> printable failure and note lines, number of failures"""
    out = []
    ev = [(n, None, m) for n, m in r["errors"]] + [(i.line, i, None) for i in r["items"] if i.status != "ok"]
    bad = 0
    for n, it, m in sorted(ev, key=lambda e: e[0]):
        if it is None:
            out.append("%s:%d: BAD %s" % (path, n, m))
            bad += 1
            continue
        w = show(it.raw, r["arch"])
        real = "not an instruction" if it.wtext == "<unknown>" else it.wtext
        if it.status == "note":
            out.append("%s:%d: note %s: %s" % (path, n, it.intent, it.msg[0]))
            continue
        bad += 1
        out.append("%s:%d: BAD at 0x%x" % (path, n, it.addr))
        out.append("    wrote  %s = %s" % (w, real))
        if it.oracle is not None:
            out.append("    intent %s = %s" % (it.intent, show(it.oracle, r["arch"])))
        out += ["    " + x for x in it.msg]
    return out, bad


def fix(src, dst, bad, arch):
    with open(src) as f:
        L = f.read().split("\n")
    n = 0
    for i in bad:
        left, semi, right = L[i.line - 1].partition(";")
        if semi and re.sub(r"\s|0x", "", left.lower()) == show(i.raw, arch).replace(" ", ""):
            L[i.line - 1] = left[:len(left) - len(left.lstrip())] + show(i.oracle, arch) + " " + semi + right
            n += 1
    with open(dst, "w") as f:
        f.write("\n".join(L))
    return "fixed %d of %d wrong words -> %s. Run `mc words` on it: the intent may be the wrong side" % (n, len(bad), dst)


def main(argv):
    p = argparse.ArgumentParser(prog="mc words", description=HELP, epilog=SYNTAX,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("listing", help="file, or - for stdin")
    p.add_argument("-o", "--out", help="write raw bytes (only when every line passes)")
    p.add_argument("--s", dest="asm", metavar="OUT.s", help="also write a .s of .inst/.byte lines, for `mc race` or a C harness")
    p.add_argument("--arch")
    p.add_argument("--org", type=lambda s: int(s, 0), help="address of the first byte (beats .org)")
    p.add_argument("--format", choices=sorted(FORMATS), help="take arch and org from an `mc emit` format")
    p.add_argument("--fix", metavar="OUT", help="also write the listing with each wrong word replaced by the one its intent asks for")
    p.add_argument("--stats", action="store_true", help="count loads, stores, simd, branches")
    p.add_argument("-v", "--verbose", action="store_true", help="print every line with its address")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    arch, org = a.arch, a.org
    if a.format:
        arch = arch or FORMATS[a.format][1]
        org = org if org is not None else addresses(a.format)["code"]
    for o in (a.out, a.asm):
        if o:
            out_path(o, [a.listing])
    r = load(a.listing, arch, org)
    if a.asm and not r["errors"] and all(i.status != "bad" for i in r["items"]):
        r["errors"] += immovable(r)
    lines, bad = failures(r, a.listing)
    items = r["items"]
    n = sum(i.kind == "insn" for i in items)
    if not items and not bad:
        die("%s holds no words" % a.listing)
    if bad:
        lines += drop(a.out) + drop(a.asm)
    else:
        if a.out:
            with open(a.out, "wb") as f:
                f.write(r["code"])
        if a.asm:
            with open(a.asm, "w") as f:
                f.write(to_asm(items, r["syms"], r["arch"], r["base"]))
    if a.fix:
        out_path(a.fix, [a.listing])
        print(fix(a.listing, a.fix, [i for i in items if i.kind == "insn" and i.status == "bad" and i.oracle], r["arch"]), file=sys.stderr)
    if a.json:
        print(json.dumps({
            "ok": not bad, "arch": r["arch"], "org": r["base"], "bytes": len(r["code"]), "instructions": n,
            "labels": {k: v for k, v in r["syms"].items() if k in LABELS},
            "errors": [{"line": ln, "message": m} for ln, m in r["errors"]],
            "lines": [{"line": i.line, "addr": i.addr, "wrote": show(i.raw, r["arch"]), "is": i.wtext,
                       "intent": i.intent, "need": show(i.oracle, r["arch"]) if i.oracle else None,
                       "status": i.status, "why": i.msg} for i in items if i.kind == "insn"]}))
        return 1 if bad else 0
    if a.verbose:
        back = {}
        for k, v in r["syms"].items():
            if k in LABELS:
                back.setdefault(v, []).append(k)
        for i in items:
            for k in back.pop(i.addr, []):
                print("%s:" % k)
            print("  %x  %-24s %s" % (i.addr, show(i.raw, r["arch"]) if i.kind == "insn" else i.raw[:8].hex(" "),
                                      i.wtext if i.kind == "insn" else i.src))
    for x in lines:
        print(x)
    print("%s: %d instructions, %d bytes at 0x%x, %d wrong%s" % (
        "FAIL" if bad else "ok", n, len(r["code"]), r["base"], bad,
        "" if bad or not a.out else " -> " + a.out))
    if not bad and len(r["code"]) > 64:
        print("    %d cache lines of 64 bytes%s" % (-(-len(r["code"]) // 64), "" if r["base"] % 64 == 0 else ", start not aligned to 64"))
    if a.stats:
        from .cmd_rival import kind
        c = collections.Counter(kind(i.wtext, r["arch"]) for i in items if i.kind == "insn")
        print("    " + ", ".join("%d %s" % (v, k) for k, v in c.most_common()))
    return 1 if bad else 0
