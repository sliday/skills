"""mc floor: lower bound in cycles of every loop in a piece of AArch64 code, and what sets it."""
import argparse
import contextlib
import io
import json
import math
import os
import re

from .common import ARCHES, assemble_object, die, disassemble, host, norm_arch, read_object

HELP = "theoretical cycles per iteration of each loop, and the bottleneck (chain or resource)"

DOC = """input: .s, .words listing, .o (or linked Mach-O/ELF), .bin (raw arm64 bytes, load address --org)
floor = max(every resource / its width, longest loop-carried chain, 1 taken branch per cycle).
It assumes L1 hits, perfect prediction and perfect scheduling, so real loops run at or above it. Worst case the other way: an
x-to-v-to-x round trip ran 5% under it. With an ASSUMED table it is an estimate, not a bound.

widths for --width (per cycle): issue int flag flagset mul bit crc idiv neon nmul fcmp fdiv sha struct twice load store mem branch sme smeload
latencies for --lat: alu shifted mul madd div crc load loadfp neon neon3 fadd fmul fma fmaelem fdivs fdivd
  fsqrts fsqrtd fcmp tbl3 tbl4 fmov_xd fmov_dx ins_x cvt_x fwd fwdfp fl_f2i fl_i2f shift_rn elem_acc, and slots: v2x_int v2x_nmul fcmp_nmul
  fcsel_fcmp cvt_neon cvt_issue madd_issue extr_issue bit_mul cmp_set same_src in3_nmul div_q struct3 mov_w x2v_load fuse_fcsel fuse_fsign; extra cycles: fadd_out fmul_out acc_in

chips: m4 (P core) measured on M4 Max, macOS 26.6. m4-e: the same on an E core.
m1 m2 m3 generic: ASSUMED, never run here. `mc insn --table` (20 s) measures your chip; `mc floor` then uses that table.

floor / measured with `mc insn --raw` (M4 Max P core, real loops in L1; rerun: tests/test_floor.sh):
  dotf32 5.33/5.35  b64enc 7.75/8.03  jsonscan 5.25/5.25  sgemm inner 4.00/4.00  12 loads 4.00/4.02
  4 stores 2.00/2.00  int chain 4.00/4.00  mul chain 3.00/3.00  fmla chain 3.00/3.37  fmov round trip 11.0/10.5
random loops of 130 kinds, 1200 not used to build the model: one ran under 0.98 of its floor (that round trip); 90% (P) and 82% (E) were within 15% of it,
the worst took 2.3x (tests/test_floor_random.sh; operand latencies: tests/test_floor_chains.sh). At the floor means done. Above it, these are the usual reasons, and order seldom helps:
  P: a register read on both operand sides (int work up to a third slower; mc prints the swap); fmla, fadd, aese chains beside other work (15 to 35%);
     fmov x,d beside fdiv, frecpe or sha256su0 (up to 2x)
  E: cmp/adds/ccmp beside other work; fmov x,d beside mul or crc32 (1.8x)
known misses, more than 15%:
  serial fadd chain 2.00/2.40: the 2-cycle bypass is not hit every time
  ldr, mul, str to one address 3.00/6.34: forwarding is modelled as free (int) or 6 cycles (fp), it costs 0 to 9 more
not modelled: cache misses, mispredicts, calls (callee cost), window size, unequal ports, SVE/SME beyond a few ops.
A loop with inner branches is costed on its fall-through path; a nested loop counts one pass of the inner loop.

examples:
  mc floor dotf32.s --sym _dot_f32
  mc floor core.words --json
  mc floor kernel.o --chip m1 --width neon=4 --lat fadd=3"""

# ---------------------------------------------------------------- chips
# Units: `width` = slots per cycle of each resource. `lat` = cycles.
M4P = {
    "name": "Apple M4 P core", "basis": "measured (M4 Max, macOS 26.6)",
    "width": dict(issue=10, int=8, flag=4, flagset=4, mul=3, bit=1, crc=1, idiv=0.5, neon=4, nmul=4, fcmp=2, fdiv=1, sha=1, struct=1, twice=4, load=3,
                  store=2, mem=4, branch=3, sme=1, smeload=1),
    "lat": dict(alu=1, shifted=2, mul=3, madd=4, div=7, crc=3, load=4, loadfp=5, neon=2, neon3=3, fadd=2, fmul=3, fma=3,
                fmaelem=4, fdivs=8, fdivd=10, fsqrts=10, fsqrtd=13, fcmp=2, tbl3=4, tbl4=4, fmov_xd=5, fmov_dx=5, ins_x=7,
                cvt_x=8, fwd=0, fwdfp=6, fl_f2i=4, fl_i2f=3, shift_rn=1, elem_acc=4,        # shift_rn: the operand that is not shifted; elem_acc: accumulator of fmla by element
                # slots, not latencies: what one op takes of a resource besides its own, where P and E cores differ
                v2x_int=1.8, v2x_nmul=0, fcmp_nmul=0, fcsel_fcmp=1, cvt_neon=2, cvt_issue=1, madd_issue=1, extr_issue=0, bit_mul=0, cmp_set=1, same_src=1, in3_nmul=0, div_q=1, struct3=1, mov_w=1, x2v_load=1, fuse_fcsel=1, fuse_fsign=0,
                fadd_out=1, fmul_out=1, acc_in=0)}          # cycles on top when the reader is no plain fadd, fmul or fma (they get the result early)


def _chip(base, name, basis, width, lat):
    return {"name": name, "basis": basis, "width": dict(base["width"], **width), "lat": dict(base["lat"], **lat)}


_OLD = dict(fadd=3, fmul=4, fma=4, fadd_out=0, fmul_out=0)
CHIPS = {
    "m4": M4P,
    "m4-e": _chip(M4P, "Apple M4 E core", "measured (M4 Max, macOS 26.6), memory latencies copied from P",
                  dict(issue=5, int=4, flag=4, flagset=2, mul=1, idiv=0.14, neon=3, nmul=2, load=2, store=1, mem=2, branch=2),
                  dict(madd=3, div=8, fadd=2.3, fmul=4, fmov_xd=3.5, fmov_dx=3.5, ins_x=5.5, cvt_x=6, shift_rn=2, elem_acc=3, v2x_int=0, v2x_nmul=1, fcmp_nmul=1, fcsel_fcmp=0, cvt_neon=1,
                       cvt_issue=0, madd_issue=0, extr_issue=1, bit_mul=1, cmp_set=0.66, same_src=0, in3_nmul=1, div_q=2, struct3=2, mov_w=0, fuse_fcsel=0, fuse_fsign=1, fadd_out=0.7, fmul_out=0, acc_in=1)),
    "m1": _chip(M4P, "Apple M1 P core", "ASSUMED", dict(issue=8, int=6, flag=3, flagset=3, mul=2, branch=2), _OLD),
    "m2": _chip(M4P, "Apple M2 P core", "ASSUMED", dict(issue=8, int=6, flag=3, flagset=3, mul=2, branch=2), _OLD),
    "m3": _chip(M4P, "Apple M3 P core", "ASSUMED", dict(issue=9), _OLD),
    "generic": _chip(M4P, "generic wide arm64 core", "ASSUMED",
                     dict(issue=8, int=6, flag=3, flagset=3, mul=2, branch=2, fcmp=1), dict(_OLD, fadd=2)),
}


def own_chip(e=""):
    """The table `mc insn --table` kept for this machine, on top of the M4 one. None if there is none for this chip and OS."""
    from .common import cache_dir
    from .cmd_insn import chip
    try:
        with open(os.path.join(cache_dir(), "chip%s.json" % e)) as f:
            t = json.load(f)
    except (OSError, ValueError):
        return None
    if t.get("chip") != chip():
        return None
    n = len(t["width"]) + len(t["lat"])
    CHIPS["here" + e] = _chip(CHIPS["generic"] if not t["chip"].startswith("Apple M4") else CHIPS["m4" + e], t["chip"] + (" E core" if e else ""),
                              "measured here by mc insn --table (%d numbers; memory numbers assumed)" % n, t["width"], t["lat"])
    return "here" + e


def pick_chip(want):
    if (want or "").lower() in ("here", "here-e"):
        e = want.lower()[4:]
        return own_chip(e) or die("no table for this machine yet. Make it (20 s): mc insn --table" + (" --ecore" if e else ""))
    if want:
        if want.lower() not in CHIPS:
            die("unknown chip %r. Known: %s" % (want, " ".join(CHIPS)))
        return want.lower()
    if host()["arch"] == "arm64":
        try:
            from .cmd_probe import cpu_name
            m = re.match(r"Apple (M\d+)", cpu_name() or "")
            if not m or m.group(1) != "M4":
                own = own_chip()
                if own:
                    return own
            if m and m.group(1).lower() in CHIPS:
                return m.group(1).lower()
        except Exception:
            pass
    return "generic"


# ------------------------------------------------- instruction semantics
REG = re.compile(r"(?<![\w.#])(?:([xw])(\d+)|([vqdshbz])(\d+)|(pn?)(\d+)|(w?sp)|(za)\w*)(?![\w])", re.I)


def regs(text):
    """Registers in an operand, in order, lists and ranges expanded: x3 sp v7 p1 za."""
    text = re.sub(r"#\S+", "", text)
    out = []
    for part in re.split(r"(\{[^}]*\})", text):
        hits = [(m, "x" + m[2] if m[1] else "v" + m[4] if m[3] else "p" + m[6] if m[5] else "sp" if m[7] else "za")
                for m in REG.finditer(part)]
        if part.startswith("{") and re.search(r"\d[\w.]*\s*-\s*[vzp]", part) and len(hits) == 2:
            c, a, b = hits[0][1][0], int(hits[0][1][1:]), int(hits[1][1][1:])
            out += ["%s%d" % (c, (a + k) % 32) for k in range((b - a) % 32 + 1)]
        else:
            out += [h[1] for h in hits]
    return out


def operands(s):
    out, depth, cur = [], 0, ""
    for ch in s:
        depth += (ch in "[{") - (ch in "]}")
        if ch == "," and not depth:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    return out + ([cur.strip()] if cur.strip() else [])


def words(s):
    return frozenset(s.split())


INT = words("add sub and orr eor bic orn eon lsl lsr asr ror lslv lsrv asrv rorv ubfx sbfx ubfiz sbfiz clz cls rbit rev rev16 "
            "rev32 rev64 neg mvn sxtb sxth sxtw uxtb uxth uxtw ubfm sbfm addvl addpl cntb cnth cntw cntd incb inch incw incd "
            "abs smax smin umax umin cnt ctz rdvl addsvl rdsvl")
SETS = words("adds subs ands bics adcs sbcs negs ngcs cmp cmn tst ccmp ccmn")
SEL = words("csel csinc csinv csneg cset csetm cinc cinv cneg adc adcs sbc sbcs ngc ngcs ccmp ccmn")
MUL = words("mul mneg smull umull smnegl umnegl smulh umulh")
MADD = words("madd msub smaddl umaddl smsubl umsubl")
NOTHING = words("nop hint yield prfm prfum dmb dsb isb bti csdb sev wfe dc ic pacia autia paciasp autiasp pacibsp autibsp xpaclri")
UNCOND = words("b br ret retaa retab braa brab brk udf")
RMW = words("mla mls fmla fmls fmlal fmlsl fmlal2 fmlsl2 fcmla smlal smlsl umlal umlsl smlal2 smlsl2 umlal2 umlsl2 sqdmlal sqdmlsl "
            "sqdmlal2 sqdmlsl2 sqrdmlah sqrdmlsh saba uaba sabal uabal sabal2 uabal2 sdot udot usdot sudot smmla ummla usmmla "
            "bfmmla bfdot bfmlalb bfmlalt bsl bit bif sli sri tbx ssra usra srsra ursra sadalp uadalp suqadd usqadd aese aesd ins "
            "sha1c sha1p sha1m sha1su0 sha1su1 sha256h sha256h2 sha256su0 sha256su1 sha512h sha512h2 sha512su0 sha512su1 movk bfi "
            "bfxil bfm bfc fmopa fmops smopa umopa bfmopa usmopa")
NEON2 = words("add sub and orr eor bic orn mvn not neg addp cmeq cmge cmgt cmhi cmhs cmle cmlt cmtst smax smin umax umin smaxp "
              "sminp umaxp uminp shl sshl ushl sshr ushr sshll ushll sshll2 ushll2 shll shll2 sxtl uxtl sxtl2 uxtl2 sqshl uqshl xtn xtn2 shadd uhadd shsub "
              "uhsub srhadd urhadd saddl uaddl saddl2 uaddl2 ssubl usubl ssubl2 usubl2 saddw uaddw saddw2 uaddw2 ssubw usubw ssubw2 usubw2 saddlp uaddlp clz cls cnt rbit rev16 rev32 rev64 "
              "uzp1 uzp2 zip1 zip2 trn1 trn2 ext dup mov movi mvni fmov ins bsl bit bif sli sri tbl tbx fmax fmin fmaxnm "
              "fminnm fmaxp fminp fmaxnmp fminnmp fabs fneg fcmeq fcmge fcmgt fcmle fcmlt facge facgt eor3 bcax rax1 xar aese aesd aesmc "
              "aesimc sha256su0 sha1h sha1c sha1p sha1m sha1su0 sha1su1 sha512h sha512h2 sha512su0")
NEON3 = words("shrn shrn2 rshrn rshrn2 sqshrn sqshrn2 uqshrn uqshrn2 sqrshrn uqrshrn sqshrun sqshrun2 sqrshrun sqxtn uqxtn "
              "sqxtun sqxtn2 uqxtn2 sqxtun2 addhn addhn2 raddhn raddhn2 subhn subhn2 srshl urshl srshr urshr sqrshl uqrshl uabd sabd "
              "uabdl sabdl uabdl2 sabdl2 saba uaba sabal uabal sabal2 uabal2 sqadd uqadd sqsub uqsub sqneg sqabs abs suqadd usqadd addv saddlv uaddlv smaxv "
              "sminv umaxv uminv fmaxv fminv fmaxnmv fminnmv ssra usra srsra ursra sadalp uadalp faddp fcadd fcvt fcvtl fcvtl2 fcvtn fcvtn2 fcvtxn "
              "fcvtzs fcvtzu fcvtas fcvtau fcvtms fcvtmu fcvtns fcvtnu fcvtps fcvtpu scvtf ucvtf frintn frintm frintp frintz frinta frintx "
              "frinti frecpe frsqrte frecps frsqrts urecpe ursqrte")
NMUL = words("mul mla mls smull umull smull2 umull2 pmul pmull pmull2 smlal umlal smlsl umlsl smlal2 umlal2 smlsl2 umlsl2 sqdmull sqdmull2 sqdmulh "
             "sqrdmulh sqrdmlah sqrdmlsh sqdmlal sqdmlsl sdot udot usdot sudot")
FMA = words("fmla fmls fmadd fmsub fnmadd fnmsub")
IN3 = words("eor3 bcax bsl bit bif tbx saba uaba sabal uabal sabal2 uabal2 frecps frsqrts")        # E core: these share the 2 multiply slots
DIVU = words("frecpe frsqrte urecpe ursqrte sha256su0 sha256su1 fjcvtzs")                          # these go through the divide unit
SHA = words("sha256h sha256h2 sha512h sha512h2")
FADD = words("fadd fsub fabd")
STRUCT = {"ld2": 2, "ld3": 3, "ld4": 8, "st2": 2, "st3": 3, "st4": 8}     # NEON slots of whole-register forms


class Ins:
    """dst: {reg: [(src, latency, role)]}. use: {resource: slots}. role "addr" = plain base address of a load."""

    def __init__(self, addr, text):
        self.addr, self.text = addr, text
        m = re.match(r"(\S+)\s*(.*)$", text)
        self.mn = m.group(1).lower()
        self.ops = operands(m.group(2))
        self.dst, self.use, self.dom = {}, {"issue": 1}, {}
        self.known, self.mems, self.step, self.copy, self.twice = True, [], {}, None, None
        self.target = None
        if self.mn in ("b", "cbz", "cbnz", "tbz", "tbnz") or self.mn.startswith(("b.", "bc.")):
            t = re.match(r"^#?(-?0x[0-9a-f]+|\d+)$", self.ops[-1]) if self.ops else None
            self.target = int(t.group(1), 16) if t else None
        self.stop = self.mn in UNCOND or self.mn.startswith(".")

    def put(self, d, srcs, lat, dom=None, role=None):
        self.dst.setdefault(d, [])
        for s in srcs:
            self.dst[d].append((s, lat, role))
        if dom:
            self.dom[d] = dom

    def add(self, **k):
        for r, n in k.items():
            self.use[r] = self.use.get(r, 0) + n


def imm(s):
    m = re.match(r"^#?(-?)(0x[0-9a-f]+|\d+)$", s.strip(), re.I)
    return (-1 if m.group(1) else 1) * int(m.group(2), 0) if m else None


def decode(addr, text, L):
    i = Ins(addr, text)
    mn, ops = i.mn, i.ops
    if i.target is not None or mn in UNCOND or mn in ("blr", "bl"):
        i.add(branch=1)
        if mn in ("bl", "blr"):
            for r in ["x%d" % k for k in range(18)] + ["x30", "nzcv"] + ["v%d" % k for k in list(range(8)) + list(range(16, 32))]:
                i.put(r, [], 0)
        return i
    if mn.startswith("."):
        i.known = False
        return i
    if mn in NOTHING:
        return i
    if mn in ("msr", "mrs"):
        d = regs(ops[0])
        if d:
            i.put(d[0], ["nzcv"] if "nzcv" in text.lower() else [], 1)
        elif "nzcv" in text.lower():
            i.put("nzcv", regs(ops[1]), 1, "int")
        return i
    if re.match(r"^(ld|st)", mn) and "[" in text:
        memory(i, L)
        return i
    if mn.startswith(("cas", "swp")) and "[" in text:
        memory(i, L)
        return i
    R = [regs(o) for o in ops]
    allr = [r for rr in R for r in rr]
    if re.search(r"(?<![\w.])(z\d+\.|za|p\d+[./]|pn\d+)", text):
        sve(i, R, L)
        return i
    d = R[0][0] if R and R[0] else None
    srcs = [r for rr in R[1:] for r in rr]
    if any(r[0] == "v" for r in allr):
        vector(i, d, R, srcs, L)
    else:
        integer(i, d, R, srcs, L)
    return i


def integer(i, d, R, srcs, L):
    mn, ops = i.mn, i.ops
    if mn in ("mov", "movz", "movn", "movk", "adr", "adrp"):
        wide = ops[0][0] == "x" or ops[0] == "sp"
        if mn == "movk":
            i.put(d, [d], 1)
        elif mn == "mov" and srcs:
            i.put(d, srcs, 0 if wide else L["mov_w"])        # mov w,w is free on the E core only
            i.copy = srcs[0] if wide else None
            if not wide:
                i.add(int=L["mov_w"])
        elif d:
            i.put(d, [], 0)                         # constants cost a decode slot only
        return
    shifted = bool(re.search(r"(lsl|lsr|asr|ror|[su]xt[bhwx]) #(0x)?[1-9a-f]", ops[-1])) and len(ops) > 2 and bool(R[-2] or mn in SETS)
    if len(ops) == 3 and shifted and mn in ("cmp", "cmn", "tst", "mvn", "neg", "negs"):
        pass
    elif shifted and len(ops) < 4:
        shifted = False
    compare = mn in ("cmp", "cmn", "tst", "ccmp", "ccmn")
    if compare:
        srcs, d = [r for rr in R for r in rr], None
    if mn in MUL or mn in MADD:
        i.add(int=2 if mn in MADD else 1, mul=1)
        if mn in MADD:
            i.add(issue=L["madd_issue"])
            i.put(d, R[1] + R[2], L["madd"])
            i.put(d, R[3], 1)
        else:
            i.put(d, srcs, L["mul"])
        return
    if mn in ("udiv", "sdiv"):
        i.add(int=1, idiv=1)
        i.put(d, srcs, L["div"])
        return
    if mn.startswith("crc32"):
        i.add(crc=1, mul=L["bit_mul"])
        i.put(d, srcs, L["crc"])
        return
    if mn in ("bfi", "bfxil", "bfm", "bfc", "extr"):
        i.add(int=2, bit=1, mul=L["bit_mul"], issue=L["extr_issue"] if mn == "extr" else 0)
        if mn == "extr" and R[1] != R[2]:
            i.put(d, R[1], 1)
            i.put(d, R[2], 2)
        else:
            i.put(d, srcs + ([d] if mn != "extr" else []), 1)
        return
    if not (mn in INT or mn in SETS or mn in SEL):
        i.known = False
    i.add(int=2 if shifted else 1)
    if not shifted and len(srcs) > 1 and srcs[0] == srcs[1]:
        i.twice = srcs[0]                        # P core: add x0, x1, x1 runs 4 per cycle when the loop never writes x1, lsl x0, x1, #1 runs 8
    if mn in SETS or mn in SEL:
        i.add(flag=1, **({"flagset": L["cmp_set"] if compare else 1} if mn in SETS else {}))        # E core: csel 4 per cycle, cmp 3, adds 2
    lat = [(r, L["shifted"] if shifted and r in (R[-2] if not compare else R[1]) and r not in (R[1] if not compare else R[0]) else L["shift_rn"] if shifted else 1) for r in srcs]
    if shifted and not compare and (len(R) == 3 or R[1] == R[2]):
        lat = [(r, L["shifted"]) for r, _ in lat]
    outs = ([d] if d else []) + (["nzcv"] if mn in SETS else [])
    for o in outs:
        for r, n in lat:
            i.put(o, [r], n)
        if mn in SEL:
            i.put(o, ["nzcv"], 1, None, "iflag")
        i.dst.setdefault(o, [])
    if mn in SETS:
        i.dom["nzcv"] = "int"
    if mn in ("add", "sub", "adds", "subs") and d and len(R[1]) == 1 and not (len(R) > 2 and R[2]):
        n = imm(ops[2])
        if n is not None:
            if len(ops) > 3:
                sh = re.search(r"lsl #(\w+)", ops[3])
                n <<= int(sh.group(1), 0) if sh else 0
            i.step[d] = (R[1][0], n if mn.startswith("add") else -n)


def vector(i, d, R, srcs, L):
    mn, ops, text = i.mn, i.ops, i.text
    to_x = bool(d) and d[0] in "xs" and d[0] != "v"
    from_x = bool(d) and d[0] == "v" and any(r[0] == "x" for r in srcs)
    if mn in ("fcmp", "fcmpe", "fccmp", "fccmpe"):
        i.add(neon=1, fcmp=1, nmul=L["fcmp_nmul"])
        i.put("nzcv", [r for rr in R for r in rr], L["fcmp"], "fp")
        if mn.startswith("fcc"):
            i.put("nzcv", ["nzcv"], 2, "fp", "fflag")
        return
    if mn == "fcsel":
        i.add(neon=1, fcmp=L["fcsel_fcmp"])
        i.put(d, srcs, 2)
        i.put(d, ["nzcv"], 2, None, "fflag")
        return
    if to_x:
        cvt = mn.startswith("fcvt") or mn.startswith("fjcvt")
        i.known = cvt or mn in ("fmov", "umov", "smov", "mov")
        i.add(neon=L["cvt_neon"] if cvt else 1, int=L["v2x_int"], fcmp=1, nmul=L["v2x_nmul"], issue=L["cvt_issue"] if cvt else 0)       # measured: 8 fmov x,d + 8 fcmp take 8 cycles, the same 2 slots
        i.put(d, srcs, L["cvt_x"] if cvt else L["fmov_xd"])
        return
    if from_x:
        cvt = mn in ("scvtf", "ucvtf")
        lane = "[" in ops[0]
        i.known = cvt or mn in ("fmov", "mov", "ins", "dup")
        i.add(load=L["x2v_load"], mem=L["x2v_load"], **({} if mn == "fmov" else {"neon": 1, "issue": 1}))        # measured: 12 ldr + 12 fmov d,x take 24 load slots
        i.put(d, srcs, L["cvt_x"] if cvt else L["fmov_dx"] if mn == "fmov" and not lane else L["ins_x"])
        if lane:
            i.put(d, [d], L["neon"])
        return
    scalar_double = bool(re.search(r"\.2d|^\S+ d\d", text))
    if mn == "mov" and len(ops) == 2 and "[" not in text and ops[0].endswith(".16b"):
        i.put(d, srcs, 0, None, "copy")
        i.copy = srcs[0]
        return
    if mn in ("movi", "fmov") and not srcs and re.search(r"#0x0+$|#0+(\.0+)?$", ops[-1]) and ".2d" in ops[0]:
        i.put(d, [], 0)
        return
    i.add(neon=1)
    wide = L["div_q"] if re.search(r"\.(4s|2d|8h|16b)", ops[0]) else 1
    if mn in DIVU:
        i.add(fdiv=1 if mn.startswith("sha") else wide)
    elif mn in SHA:
        i.add(sha=2, fdiv=1)
    if mn in IN3 or (mn == "tbl" and len(R[1]) > 1):
        i.add(nmul=L["in3_nmul"] * (max(1, len(R[1]) + (mn == "tbx") - 1) if mn in ("tbl", "tbx") else 1))
    if mn in ("fdiv", "fsqrt"):
        i.add(fdiv=wide * (2 if mn == "fsqrt" else 1))
        i.put(d, srcs, L[mn + ("d" if scalar_double else "s")])
        return
    elem = bool(R) and "[" in ops[-1]
    if mn in FADD:
        lat = L["fadd"]
    elif mn in FMA or mn in ("fmul", "fmulx", "fnmul"):
        i.add(nmul=1)
        lat = L["fmaelem"] if elem else L["fmul"]
    elif mn in ("fmlal", "fmlsl", "fmlal2", "fmlsl2", "fcmla"):
        i.add(nmul=1)
        lat = L["fmaelem"]
    elif mn in ("smmla", "ummla", "usmmla"):
        i.add(neon=1, nmul=2)
        lat = 6
    elif mn in NMUL:
        i.add(nmul=1)
        lat = L["neon3"]
    elif mn in ("tbl", "tbx"):
        n = len(R[1]) + (mn == "tbx")
        i.add(neon={1: 0, 2: 0, 3: 1}.get(n, 2), issue={1: 0, 2: 0, 3: 1}.get(n, 3))
        lat = L["tbl3"] if n == 3 else L["tbl4"] if n > 3 else L["neon"]
    elif mn in ("sha256h", "sha256h2"):
        lat = 5
    elif mn in ("frecps", "frsqrts"):
        lat = L["fmul"]
    elif mn in NEON3 or mn in ("sha256su1", "addv", "aese", "aesd"):        # aese: 3 through the key, 2 through the state (below)
        lat = L["neon3"]
    elif mn in NEON2:
        lat = L["neon"]
    else:
        lat, i.known = L["neon"], False
    if mn in ("fmadd", "fmsub", "fnmadd", "fnmsub"):
        i.put(d, R[3], lat if scalar_double else L["fma"], None, "M" if scalar_double else "MA")
        srcs = R[1] + R[2]
    plain = mn in FADD or mn in ("fmul", "fmulx", "fnmul", "frecps", "frsqrts") or mn in FMA
    role = None if elem or not plain else "A" if mn in FADD else "M"
    i.put(d, srcs, lat, {"A": "A", "M": "MA" if mn in FMA else "M"}.get(role) or ("XA" if mn in FMA or mn.startswith(("fmlal", "fmlsl", "fcmla")) else None), role)
    keep = mn in RMW or "[" in ops[0] or (mn.endswith("2") and mn in ("xtn2", "shrn2", "rshrn2", "sqshrn2", "uqshrn2", "sqshrun2",
                                          "sqxtn2", "uqxtn2", "sqxtun2", "addhn2", "raddhn2", "subhn2", "fcvtn2"))
    if not srcs and mn in ("orr", "bic"):
        keep = True
    if keep:
        acc = lat
        if mn in ("aese", "aesd"):
            acc = 2
        elif mn in SHA and mn.startswith("sha256"):
            acc = 4
        elif mn in FMA or mn.startswith(("fmlal", "fmlsl", "fcmla")):
            acc = lat if scalar_double else L["elem_acc"] if elem or mn not in FMA else L["fma"]        # E core: 3 for singles, 4 for doubles
        i.put(d, [d], acc, None, None if mn not in FMA and not mn.startswith(("fmlal", "fmlsl", "fcmla")) else "M" if scalar_double else "XA" if elem or mn not in FMA else "MA")


def sve(i, R, L):
    """Streaming SVE/SME on M4: only the ops measured in references/apple-silicon-tuning.md."""
    mn = i.mn
    d = R[0][0] if R and R[0] else None
    allr = [r for rr in R for r in rr]
    if mn.startswith(("whilel", "whileg", "ptrue", "ptest", "cntp", "pext")) or (d and d[0] == "p"):
        for r in R[0]:
            i.put(r, [x for rr in R[1:] for x in rr], 2)
        if mn.startswith("while") or mn in ("ptest", "ptrues"):
            i.put("nzcv", [x for rr in R[1:] for x in rr], 2, "int")
        return
    cost = {"fmopa": 1, "fmops": 1, "smopa": 2, "umopa": 2, "bfmopa": 2, "mova": 4, "add": 1, "eor": 1, "and": 1, "orr": 1,
            "tbl": 1, "fadd": 1, "zero": 4}.get(mn)
    if mn == "mov":
        cost = 4 if "za" in i.text else 1
    if mn in ("fmla", "fmls"):
        cost = 2 if d == "za" else 4
    if cost is None:
        cost, i.known = 1, False
    i.add(sme=cost)
    if d == "za":                     # tiles and slices are not told apart, so no chain is claimed through za
        return
    lat = 8 if mn in ("fmla", "fmls", "fadd") else 3
    for r in R[0]:
        i.put(r, allr[len(R[0]):] + ([r] if mn in ("fmla", "fmls") or "/m" in i.text else []), lat)


def memory(i, L):
    mn, text = i.mn, i.text
    store = mn.startswith("st")
    k = next(n for n, o in enumerate(i.ops) if o.startswith("["))
    data, mem, after = i.ops[:k], i.ops[k], i.ops[k + 1:]
    dr = [regs(o) for o in data]
    vals = [r for rr in dr for r in rr if r[0] != "p"]
    mr = regs(mem)
    base, idx = mr[0], mr[1:]
    pre = mem.endswith("!")
    vec = bool(vals) and vals[0][0] == "v"
    size = {"q": 16, "d": 8, "s": 4, "h": 2, "b": 1, "x": 8, "w": 4}.get(data[0][0], 16) if data else 0
    size = {"b": 1, "h": 2}.get(mn[-1], size) if not mn.startswith(("ld1", "st1")) and data and data[0][0] in "xw" else size
    size = 4 if mn.endswith("sw") else size
    if "z" in "".join(re.findall(r"(?<![\w.])z(?=\d)|za", " ".join(data))) or mn.startswith(("ld1b", "ld1h", "ld1w", "ld1d", "st1b", "st1h", "st1w", "st1d")):
        i.add(smeload=1)
        if not store:
            for v in vals:
                i.put(v, mr, 8)
        return
    st = re.match(r"^(ld|st)([1-4])(r?)$", mn)
    pair = mn in ("ldp", "stp", "ldnp", "stnp", "ldpsw")
    n = 1
    if st:
        e, lane = int(st.group(2)), "[" in data[0]
        n = 1 if lane or st.group(3) else len(vals)
        if lane or st.group(3):
            i.add(neon=e)
        elif e > 1:
            half = e == 4 and bool(re.search(r"\.(8b|4h|2s)", data[0]))
            n = 2 if half else n
            i.add(neon=STRUCT[mn] // (2 if half else 1), issue=0 if half else {2: 3, 3: 7, 4: 12}[e], struct=1 if e == 2 or half else L["struct3"] + (e == 4))
        else:
            i.add(issue={1: 0, 2: 1, 3: 3}.get(n, 9))
        if lane and not store:
            for v in vals:
                i.put(v, [v], L["neon"])
    elif pair:
        n = 2 if size == 16 else 1
        if n == 2 or not store:
            i.add(issue=1)
    i.add(**{"store" if store else "load": n, "mem": n})
    if mn.startswith(("ldadd", "ldset", "ldclr", "ldeor", "ldsmax", "ldsmin", "ldumax", "ldumin", "cas", "swp", "ldx", "ldax", "stx", "stlx")):
        i.known = False
        i.add(store=1)
    off = re.search(r"#(-?(?:0x)?[0-9a-f]+)", mem)
    off = int(off.group(1), 0) if off and not idx else 0
    post = after and imm(after[0])
    wb = off if pre else post if after else None
    shift = re.search(r"#(\w+)\]", mem) if idx else None
    i.mems.append((base, idx[0] if idx else None, int(shift.group(1), 0) if shift else 0, "store" if store else "load"))
    i.at = off if not after else 0
    keys = []
    if not idx and not st and not mn.startswith(("cas", "swp")):
        a = off if not after else 0
        keys = ["[%s%s]" % (base, ", #%d" % (a + size * j) if a + size * j else "") for j in range(max(1, len(vals)))]
    if store:
        for kx, v in zip(keys, vals):
            i.put(kx, [v], 0)
        for kx in keys:
            i.dst.setdefault(kx, [])            # a stored xzr breaks the chain
    else:
        lat = L["loadfp"] if vec else L["load"]
        for j, v in enumerate(vals):
            i.put(v, [base], lat, None if vec else "load", "index" if idx else "addr")
            i.put(v, idx, lat)
            if j < len(keys):
                i.put(v, [keys[j]], L["fwdfp"] if vec else L["fwd"])
    if pre or after:
        i.put(base, [base] + [r for o in after for r in regs(o)], 1)
        i.add(int=1)
        if wb is not None:
            i.step[base] = (base, wb)


# --------------------------------------------------------------- analysis
def selects(a, b):
    """fcmp x, y then fcsel d, x, y or d, y, x"""
    return a.mn in ("fcmp", "fcmpe") and b.mn == "fcsel" and a.ops[0] != a.ops[1] and sorted(a.ops[:2]) == sorted(b.ops[1:3])


def fuse(body, L):
    """Adjacent pairs that measure as one operation."""
    for a, b in zip(body, body[1:]):
        if a.mn in ("cmp", "cmn", "tst", "adds", "subs", "ands") and b.mn.startswith("b."):
            b.add(issue=-1, flagset=-a.use.get("flagset", 0))        # E core: 12 adds + subs + b.ne take 6.0, not 6.5
        elif (a.mn, b.mn) in (("aese", "aesmc"), ("aesd", "aesimc")) and set(a.dst) == set(b.dst):
            b.add(issue=-1, neon=-1)
            b.dst = {d: [(s, 0, r) for s, _, r in v] for d, v in b.dst.items()}
        elif a.mn in ("pmull", "pmull2") and b.mn == "eor" and set(a.dst) == set(b.dst):
            b.dst = {d: [(s, 0 if s in a.dst else n, r) for s, n, r in v] for d, v in b.dst.items()}
        elif L["fuse_fcsel"] and selects(a, b):
            b.add(neon=-1, fcmp=-L["fcsel_fcmp"])              # P core: 2 cycles from fcmp's operands, not 4, and one compare slot
            b.dst = {d: [e for e in v if e[0] != "nzcv"] for d, v in b.dst.items()}
        elif L["fuse_fsign"] and b.mn in ("fabs", "fneg") and a.mn in ("fadd", "fsub", "fmul") and a.ops[0] == b.ops[0] == b.ops[1]:
            b.add(neon=-1)                                     # E core: 3 cycles for fadd + fneg, 4 for fmul + fneg
            b.dst = {d: [(s, 0, r) for s, _, r in v] for d, v in b.dst.items()}


def chain(body, L):
    """Maximum cycle mean of the loop-carried dependency graph.
    -> (cycles per iteration, iterations spanned, [(instruction index, register, latency)])"""
    written = []
    for x in body:
        written += [d for d in x.dst if d not in written]
    fixed = [w for w in written if not (w[0] == "[" and re.match(r"\[(\w+)", w).group(1) in written)]
    dom = {}

    def source(x, d, now):                              # a register move hands on what wrote its source
        e = x.dst[d]
        return now.get(e[0][0]) if e and e[0][2] == "copy" else x.dom.get(d)
    for x in body + body:
        for d in x.dst:
            dom[d] = source(x, d, dom)
    head = dict(dom)

    def cost(s, n, role, dm):
        if role == "addr" and dm.get(s) == "load":
            return n - 1                                # load feeding a plain load address: 3, not 4
        if role == "iflag" and dm.get(s) == "fp":
            return n + L["fl_f2i"]
        if role == "fflag" and dm.get(s) == "int":
            return n + L["fl_i2f"]
        if role == "copy":
            return n
        p, r = dm.get(s) or "", role or ""               # float results: A fadd, M fmul, MA fma, XA fma by element
        if r in ("MA", "XA") and p[1:] != "A":
            n += L["acc_in"]                             # E core: an accumulator is 3 only behind another fma
        if p == "A" and not (r == "A" or r in ("M", "MA") and L["fmul_out"]):
            return n + L["fadd_out"]
        if p in ("M", "MA") and r not in ("A", "M", "MA"):
            return n + L["fmul_out"]
        return n

    edges = {}
    for r in fixed:
        dist, dm = {r: (0, None)}, dict(head)
        for k, x in enumerate(body):
            new, kind = {}, {d: source(x, d, dm) for d in x.dst}
            for d, ss in x.dst.items():
                best = None
                for s, n, role in ss:
                    if s in dist:
                        c = cost(s, n, role, dm)
                        if best is None or dist[s][0] + c > best[0]:
                            best = (dist[s][0] + c, (dist[s][1], k, d, c))
                new[d] = best
            for d, b in new.items():
                dist.pop(d, None)
                if b:
                    dist[d] = b
                dm[d] = kind[d]
        edges[r] = [(s, w, link) for s, (w, link) in dist.items() if s in fixed and link]
    best = (0, 1, [])
    for r in fixed:
        cur = {r: (0, ())}
        for n in range(1, min(len(fixed), 12) + 1):
            nxt = {}
            for a, (w, p) in cur.items():
                for s, c, link in edges[a]:
                    if s not in nxt or w + c > nxt[s][0]:
                        nxt[s] = (w + c, p + (link,))
            if r in nxt and nxt[r][0] / n > best[0] + 1e-9:
                steps = []
                for link in nxt[r][1]:
                    one = []
                    while link:
                        one.append(link[1:])
                        link = link[0]
                    steps += one[::-1]
                best = (nxt[r][0] / n, n, steps)
            cur = nxt
    return best


def advance(body):
    """Constant change per iteration of every address the loop touches -> {name: (bytes, kind)}"""
    val, seen = {}, []
    for x in body:
        seen += [(m, val.get(m[0], (m[0], 0)), val.get(m[1], (m[1], 0)) if m[1] else None) for m in x.mems]
        new = {}
        for d in x.dst:
            if d in x.step:
                r, n = x.step[d]
                o = val.get(r, (r, 0))
                new[d] = o and (o[0], o[1] + n)
            elif x.copy and d[0] in "xs":
                new[d] = val.get(x.copy, (x.copy, 0))
            else:
                new[d] = None
        val.update(new)

    def delta(o):
        if o is None:
            return None
        e = val.get(o[0], (o[0], 0))
        return e[1] if e and e[0] == o[0] else None
    out = {}
    for (b, ix, sh, kind), vb, vi in seen:
        a, c = delta(vb), delta(vi) if ix else 0
        if a is None or c is None:
            continue
        n = a + (c << sh)
        if n:
            name = vb[0] if a else "%s+%s" % (vb[0], vi[0])
            k = out.get(name, (0, ""))[1]
            out[name] = (n, kind if kind in k.split("+") or not k else "load+store")
    return out


def path(code, at, h, t):
    """Instruction indices from head to back edge, fall-through first, inside [h, t]."""
    stack, seen = [(at[h], None)], set()
    while stack:
        k, prev = stack.pop()
        if k in seen:
            continue
        seen.add(k)
        node = (k, prev)
        x = code[k]
        if x.addr == t:
            out = []
            while node:
                out.append(node[0])
                node = node[1]
            return out[::-1]
        if x.target is not None and x.target in at and h <= x.target <= t:
            stack.append((at[x.target], node))
        if not x.stop and k + 1 < len(code) and code[k + 1].addr <= t:
            stack.append((k + 1, node))
    return None


NAMES = {"issue": "total issue", "int": "int ALU", "flag": "flag ops", "flagset": "adds/subs/ands", "mul": "int multiply", "bit": "bfi/extr unit", "idiv": "int divide",
         "neon": "NEON/fp", "nmul": "NEON multiply", "fcmp": "fcmp/fcsel and v to x moves", "crc": "crc32", "fdiv": "fp divide/sqrt/estimate unit", "sha": "SHA unit", "twice": "one constant read twice", "struct": "ld2-4/st2-4", "load": "loads and x to v moves",
         "store": "stores", "mem": "loads+stores and x to v moves", "branch": "branches", "taken": "taken branch", "sme": "SME unit", "smeload": "SME loads/stores"}
LEVER = {
    "issue": "fewer instructions: fold shifts into operands, post-index, wider vectors",
    "int": "fewer int ops (a shifted operand takes 2 slots), or move the work to NEON",
    "flag": "set flags less often, replace csel chains with masks",
    "flagset": "use the plain form and one cmp",
    "mul": "replace multiplies by shifts/adds, or use NEON mul",
    "bit": "replace bfi/extr with and+orr or shifts (the unit does 1 per cycle)",
    "idiv": "multiply by the reciprocal (umulh)", "fdiv": "multiply by the reciprocal, or divide whole vectors: .4s costs a P core the same slot as one scalar (frecpe does too)",
    "neon": "fewer ops per element: 3-input ops (eor3, bcax, sli, udot), or SME for matrix work",
    "nmul": "fewer multiplies per element", "fcmp": "use vector compares and bsl/fmax",
    "crc": "fold with pmull, or interleave other work (the unit does 1 per cycle)",
    "load": "fewer or wider loads (ldp q), keep values in registers, no fmov/dup/ins from x; more accumulators do not help",
    "store": "wider stores (stp q), or write less", "mem": "wider loads and stores",
    "branch": "merge exit tests (orr masks, one branch)",
    "sha": "the unit does one round op per 2 cycles: run other work beside it", "twice": "an op that reads one loop constant twice runs 4 per cycle: use lsl #1, or a mask", "struct": "ldp q and zip/uzp by hand, where NEON slots are free",
    "taken": "unroll: one taken back edge per cycle is the limit",
    "sme": "use more lanes or tiles per instruction", "smeload": "use the x4 forms"}
SHOW = ("issue", "int", "neon", "load", "store", "branch")


def small(code, k, r):
    """Set by mov r, #imm before the loop? Such a register has no slow second side."""
    for x in code[:k][::-1]:
        if re.match(r"\S+\s+[xw]%s\b" % r[1:], x.text) and not x.text.startswith(("cmp", "cmn", "tst", "str", "stp", "stur", "cb", "tb", "ccm")):
            return bool(re.match(r"mov[nz]?\s+\w+, #", x.text))
    return False


ONE = words("lsl lsr asr ror ubfx sbfx ubfiz sbfiz uxtb uxth sxtb sxth sxtw mvn neg negs rev rev16 rev32 clz cls rbit")
SWAP = words("add adds and ands orr eor eon mul")


def sides(body, skip):
    """P core: a register the loop only reads, taken as first source here and as second there, slows integer work by up to a third.
    -> {"regs", "swap": [(text, new text)]} for the swaps that help, or None"""
    rd = []
    for x in body:
        if not x.use.get("int") or x.use.get("nmul") or any("[" in o for o in x.ops):
            continue
        ops = x.ops if x.mn in ("cmp", "cmn", "tst", "ccmp", "ccmn") else x.ops[1:]
        two = [o for o in ops[:2] if re.match(r"[xw]\d+$", o)]
        if not two or x.mn in ("mov", "movk"):
            continue
        a, b = ("x" + two[0][1:], "x" + two[1][1:]) if len(two) == 2 else (None, "x" + two[0][1:]) if x.mn in ONE or ops[0] != two[0] else ("x" + two[0][1:], None)
        if len(two) == 2 and x.mn in ("lsl", "lsr", "asr", "ror"):
            a, b = b, a
        rd.append([x, a, b, x.mn in SWAP and len(two) == 2 and len(x.ops) == 3, False])

    def both():
        A, B = {}, {}
        for _, a, b, _, _ in rd:
            for S, r in ((A, a), (B, b)):
                if r and not skip(r):
                    S[r] = S.get(r, 0) + 1
        return {r: min(A[r], B[r]) for r in A if r in B}
    first = both()
    if not first:
        return None
    for r in sorted(first) * 2:
        for side in (2, 1):                             # all readers on one side move together
            move = [e for e in rd if e[3] and e[side] == r and e[1] != e[2]]
            old = sum(both().values())
            for _ in range(2):
                for e in move:
                    e[1], e[2], e[4] = e[2], e[1], not e[4]
                if sum(both().values()) < old:
                    break
    return {"regs": sorted(first), "swap": [(x.text, "%s %s, %s, %s" % (x.mn, x.ops[0], x.ops[2], x.ops[1])) for x, _, _, _, f in rd if f], "left": sorted(both())}


def apart(body, L):
    """Pairs that would run as one op if they stood next to each other -> [(text, text, what it saves)]"""
    out = []
    for j, b in enumerate(body):
        src = "nzcv" if b.mn == "fcsel" else (regs(b.ops[1]) or [None])[0] if b.mn in ("fabs", "fneg", "aesmc", "aesimc") else (regs(b.ops[0]) or [None])[0] if b.mn == "eor" else None
        i = next((i for i in range(j - 1, -1, -1) if src in body[i].dst), None) if src else None
        if i is None or i == j - 1:
            continue
        a, same = body[i], b.ops[0] == b.ops[1]
        if any(set(x.dst) & {r for o in b.ops[1:] for r in regs(o)} - {src} for x in body[i + 1:j]) or any(set(x.dst) & set(b.dst) or set(b.dst) & {s for v in x.dst.values() for s, _, _ in v} for x in body[i + 1:j]):
            continue                                    # b cannot move up
        if b.mn == "fcsel" and L["fuse_fcsel"] and selects(a, b):
            out.append((a.text, b.text, "2 cycles and a compare slot"))
        elif b.mn in ("fabs", "fneg") and L["fuse_fsign"] and same and a.mn in ("fadd", "fsub", "fmul") and a.ops[0] == b.ops[0]:
            out.append((a.text, b.text, "about 2 cycles"))
        elif (a.mn, b.mn) in (("aese", "aesmc"), ("aesd", "aesimc")) and same:
            out.append((a.text, b.text, "2 cycles and a vector slot"))
        elif a.mn in ("pmull", "pmull2") and b.mn == "eor" and set(a.dst) == set(b.dst):
            out.append((a.text, b.text, "2 cycles"))
    return out


def clash(code, idx, body, L):
    """Loads of one pass whose addresses must agree in the low bits. Follows
    `add x, x, #imm` in front of the loop; says nothing when it does not know. -> (loads, spacing) or None"""
    way = 256 if L["same_src"] else 128                 # P core, E core
    at = {}                                             # register -> (what it was, bytes added)
    for x in code[max(0, idx[0] - 200):idx[0]]:
        m = re.match(r"(add|sub|mov)\s+x(\d+), (x\d+|sp)(?:, #(0x[0-9a-f]+|\d+)(?:, lsl #(12))?)?$", x.text)
        if m and (m.group(1) == "mov") == (m.group(4) is None):
            r, d = at.get(m.group(3), (m.group(3), 0)), int(m.group(4) or "0", 0) << int(m.group(5) or 0)
            at["x" + m.group(2)] = (r[0], r[1] + (-d if m.group(1) == "sub" else d))
        elif x.stop:
            at = {}
        else:
            try:
                wrote = decode(x.addr, x.text, L).dst
            except IndexError:                          # smstart and friends: no model outside loops, so forget all
                at, wrote = {}, ()
            for r in wrote:
                at[r] = ("%s@%x" % (r, x.addr), 0)      # written by something else: a name of its own
    moved = {d for x in body for d in x.dst}
    sets = {}
    for x in body:
        for base, i, _s, kind in x.mems:
            if kind == "load" and base not in moved:
                r, d = at.get(base, (base, 0))
                sets.setdefault((r, (d + x.at) % way), set()).add(d + x.at)
    big = max(sets.values(), key=len, default=())
    return (len(big), sorted(b - a for a, b in zip(sorted(big), sorted(big)[1:]))[0]) if len(big) >= 4 else None


def analyse(code, idx, chip):
    L, W = chip["lat"], chip["width"]
    body = [decode(code[k].addr, code[k].text, L) for k in idx]
    fuse(body, L)
    made = {d for x in body for d in x.dst}
    for x in body:
        if x.twice and x.twice not in made and not small(code, idx[0], x.twice):
            x.add(twice=L["same_src"])
    count = {}
    for x in body:
        for r, n in x.use.items():
            count[r] = count.get(r, 0) + n
    taken = 1 + sum(1 for a, b in zip(body, body[1:]) if a.target == b.addr and b.addr != a.addr + 4)
    cyc = {r: n / W[r] for r, n in count.items() if n}
    cyc["taken"] = 1.0 if taken == 1 else max(1.0, taken / 2)
    count["taken"] = taken
    c, span, steps = chain(body, L)
    top = max(cyc, key=lambda r: (cyc[r], r == "load", r in SHOW))
    floor = max(c, cyc[top])
    res = {"instructions": len(body), "resources": {r: {"count": round(count[r], 2), "width": W.get(r, 1 if taken == 1 else 2),
                                                        "cycles": round(cyc.get(r, 0), 3)} for r in list(SHOW) + [r for r in cyc if r not in SHOW]
                                                    if r in count or r in SHOW for _ in [count.setdefault(r, 0)]},
           "chain": {"cycles": round(c, 3), "iterations": span,
                     "steps": [{"addr": body[k].addr, "text": body[k].text, "reg": d, "latency": n} for k, d, n in steps]},
           "floor": round(floor, 3)}
    if c > cyc[top] + 1e-9:
        res["bottleneck"] = "chain"
        work = max((r for r in cyc if r not in ("taken", "branch")), key=cyc.get, default="issue")
        res["verdict"] = chain_verdict(body, steps, c, span, work, cyc[work])
    else:
        res["bottleneck"] = top
        also = [NAMES[r] for r in cyc if r != top and r not in ("mem", "nmul") and abs(cyc[r] - cyc[top]) < 1e-9 and r != "taken"]
        also += ["chain"] if steps and abs(c - cyc[top]) < 1e-9 else []
        res["verdict"] = "%s: %s per iteration at %s per cycle = %.2f cycles%s; %s" % (
            NAMES[top], num(count[top]), num(W.get(top, 1 if taken == 1 else 2)), cyc[top], " (tied: %s)" % ", ".join(also) if also else "", LEVER[top])
    adv = advance(body)
    res["advance"] = {k: v[0] for k, v in adv.items()}
    if adv:
        p = max(adv, key=lambda k: ("load" in adv[k][1], abs(adv[k][0])))
        res["cycles_per_byte"] = round(floor / abs(adv[p][0]), 4)
        res["per_byte_of"] = p
    res["assumed_ops"] = sorted({x.mn for x in body if not x.known})
    res["doubles"] = [x.text for x in body if x.use.get("twice") and x.mn == "add"]
    res["apart"] = apart(body, L)
    res["sides"] = sides(body, lambda r: r in made or small(code, idx[0], r)) if L["same_src"] and cyc.get("int", 0) > .7 * floor else None
    res["clash"] = clash(code, idx, body, L)
    res["calls"] = sum(x.mn in ("bl", "blr") for x in body)
    return res


def num(v):
    return ("%.2f" % v).rstrip("0").rstrip(".")


def chain_verdict(body, steps, c, span, top, rc):
    first, last = steps[0], steps[-1]
    real = [body[k] for k, _, n in steps if n] or [body[last[0]]]
    mns = []
    for x in real:
        if not mns or mns[-1] != x.mn:
            mns.append(x.mn)
    head = "chain: %s %s -> %s, %s cycles%s" % ("+".join(mns[:4]) + ("+..." if len(mns) > 4 else ""), last[1], last[1], num(c),
                                                 " per iteration (spans %d)" % span if span > 1 else "")
    regs_ = {d for _, d, _ in steps}
    k = math.ceil(c / rc - 1e-9)
    if all(d in x.step for x, d in ((body[k_], d_) for k_, d_, _ in steps)):
        return head + "; constant pointer or counter updates: merge them into one add"
    if any(d[0] == "[" for d in regs_):
        lever = "the value goes through memory: keep it in a register"
    elif any(x.mems and n > 1 for x, n in ((body[k_], n_) for k_, _, n_ in steps)):
        lever = "each load address needs the previous load: run independent chains side by side, or change the layout"
    elif {d[0] for d in regs_ if d != "nzcv"} >= {"x", "v"}:
        lever = "it crosses register files (5 or more cycles each way): stay on one side"
    elif any(x.mn in ("fdiv", "fsqrt", "udiv", "sdiv") for x in real):
        lever = "a divide is in the chain: multiply by a reciprocal, or split into independent chains"
    elif all(x.mn in FADD or x.mn in FMA or x.mn in RMW or x.mn in ("add", "sub", "eor", "orr", "and", "mul", "fmul", "smax", "umax", "smin", "umin", "fmax", "fmin",
                                                                  "madd", "addp", "fmaxnm", "fminnm") for x in real):
        lever = "use more accumulators: %d separate chains, then %s is the limit" % (k, NAMES[top])
    else:
        lever = "break the recurrence: independent state or precompute (%s alone needs %.2f)" % (NAMES[top], rc)
    return head + "; " + lever


# ------------------------------------------------------------------ input
def from_asm(path_, text):
    """Assemble, with a table of label offsets appended so that local labels keep their names."""
    if re.search(r"\.intel_syntax|%[re][abcds][xi]\b|\b[re][abcd]x\b", text):
        die("x86-64 is not supported: `mc floor` models AArch64 only. Fix: use uiCA or llvm-mca for x86")
    labels, here_text = [], True
    for line in text.splitlines():
        m = re.match(r"\s*\.(text|data|bss|const|cstring|section\s+(\S+))", line)
        if m:
            here_text = m.group(1) == "text" or "text" in (m.group(2) or "").split(",")[-1] or (m.group(2) or "").startswith("__TEXT,__text")
        m = re.match(r"\s*([A-Za-z_.$][\w.$]*):", line)
        if m and here_text and m.group(1) not in labels:
            labels.append(m.group(1))
    here = os.getcwd()
    os.chdir(os.path.dirname(os.path.abspath(path_)))           # .include is relative to the file
    try:
        if labels:
            clean = re.sub(r"(?m)^\s*\.subsections_via_symbols.*$", "", text)
            names = [l for l in labels if not l.startswith(".") or host()["os"] != "darwin"]
            for keep in (names, []):
                src = ".text\nLmcfloor0:\n" + clean + "\n.text\n.p2align 2\n.long 0x6d63666c\n" + "".join(
                    ".long %s - Lmcfloor0\n" % n for n in keep)
                if not keep:
                    break
                try:
                    with contextlib.redirect_stderr(io.StringIO()):
                        o = read_object(assemble_object(src, "arm64", host()["os"]))
                except SystemExit:
                    continue
                n = 4 * len(keep) + 4
                tab, code = o["text"][-n:], o["text"][:-n]
                if tab[:4] == b"lfcm":
                    off = {k: int.from_bytes(tab[4 + 4 * j:8 + 4 * j], "little", signed=True) for j, k in enumerate(keep)}
                    rel = {}
                    for at_, name in o["relocs"]:               # Mach-O stores addend, minus symbol, plus symbol
                        rel.setdefault(at_, []).append(o["syms"].get(name, 0))
                    for j, k in enumerate(keep):
                        r = rel.get(len(code) + 4 + 4 * j, [])
                        if len(r) == 2:
                            off[k] += r[1] - r[0]
                    return code, {k: v for k, v in off.items() if 0 <= v < len(code)}
        o = read_object(assemble_object(text, "arm64", host()["os"], os.path.basename(path_)))
        return o["text"], o["syms"]
    finally:
        os.chdir(here)


def load(path_, arch, org):
    """-> (instructions [Ins], {symbol: address})"""
    if arch and norm_arch(arch) != "arm64":
        die("x86-64 is not supported: `mc floor` models AArch64 only. Fix: use uiCA or llvm-mca for x86")
    try:
        with open(path_, "rb") as f:
            data = f.read()
    except OSError as e:
        die("cannot read %s: %s" % (path_, e))
    only, base = None, org
    if path_.endswith(".words"):
        from . import cmd_words
        r = cmd_words.load(path_, arch, org or None)
        if r["arch"] != "arm64":
            die("x86-64 is not supported: `mc floor` models AArch64 only. Fix: use uiCA or llvm-mca for x86")
        bad = cmd_words.failures(r, path_)[1]
        if bad:
            die("%s has %d wrong words. Fix: run `mc words` on it first" % (path_, bad), 1)
        text, base = r["code"], r["base"]
        syms = {k: v for k, v in r["syms"].items() if k in cmd_words.LABELS}
        only = {i.addr for i in r["items"] if i.kind == "insn"}
    elif path_.lower().endswith((".s", ".asm")):
        text, syms = from_asm(path_, data.decode("utf-8", "replace"))
    elif data[:4] in (b"\xcf\xfa\xed\xfe", b"\x7fELF") or path_.endswith((".o", ".obj")):
        if data[:4] == b"\xcf\xfa\xed\xfe":
            mach = int.from_bytes(data[4:8], "little") == 0x0100000C
        else:
            mach = int.from_bytes(data[18:20] if data[:4] == b"\x7fELF" else data[:2], "little") in (183, 0xAA64)
        if not mach:
            die("not AArch64: `mc floor` models AArch64 only. Fix: use uiCA or llvm-mca for x86")
        o = read_object(data)
        text, syms = o["text"], o["syms"]
        if base:
            syms = {k: v + base for k, v in syms.items()}
    elif data[:4] in (b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca"):
        die("universal binary. Fix: `lipo %s -thin arm64 -output thin` and pass that" % path_)
    else:
        text, syms = data, {}
    if not text:
        die("%s has no code in its text section" % path_)
    rows = disassemble(text, "arm64", base)
    return [Ins(a, t) for a, _, t in rows if only is None or a in only], syms


def reach(code, at, start):
    todo, seen = [at[start]], set()
    while todo:
        k = todo.pop()
        if k in seen or k >= len(code):
            continue
        seen.add(k)
        x = code[k]
        if x.target in at:
            todo.append(at[x.target])
        if not x.stop:
            todo.append(k + 1)
    return seen


def loops(code, syms, chip, sym=None):
    at = {x.addr: k for k, x in enumerate(code)}
    inside = None
    if sym:
        name = sym if sym in syms else "_" + sym
        if name not in syms or syms[name] not in at:
            die("no symbol %r. Known: %s" % (sym, " ".join(sorted(syms)[:20]) or "none (raw bytes carry no names)"))
        inside = reach(code, at, syms[name])
    edges = [(x.target, x.addr) for k, x in enumerate(code)
             if x.target is not None and x.target in at and x.target <= x.addr and (inside is None or k in inside)]
    out = []
    funcs = sorted((v, k) for k, v in syms.items())
    for h, t in edges:
        idx = path(code, at, h, t)
        if not idx:
            continue
        r = analyse(code, idx, chip)
        exact = [n for v, n in funcs if v == h]
        before = [(v, n) for v, n in funcs if v < h]
        r["label"] = exact[-1] if exact else "%s+0x%x" % (before[-1][1], h - before[-1][0]) if before else ""
        r["start"], r["end"] = h, t
        r["contains_loops"] = sum(1 for a, b in edges if (a, b) != (h, t) and h <= a and b <= t and at[b] in idx)
        r["inner_branches"] = sum(1 for k in idx[:-1] if code[k].target is not None and h <= code[k].target <= t)
        r["skipped"] = at[t] - at[h] + 1 - len(idx)
        out.append(r)
    return out


def show(r):
    print("loop 0x%x..0x%x %s: %d instructions" % (r["start"], r["end"], r["label"], r["instructions"]))
    res = r["resources"]
    row = []
    for k in list(SHOW) + [k for k in res if k not in SHOW and k != "taken" and res[k]["cycles"] >= 0.5 * r["floor"]]:
        row.append("%s %s/%s=%.2f" % (k, num(res[k]["count"]), num(res[k]["width"]), res[k]["cycles"]))
    print("  " + " | ".join(row))
    c = r["chain"]
    if c["steps"]:
        print("  chain %s cycles%s:" % (num(c["cycles"]), " per iteration, spans %d" % c["iterations"] if c["iterations"] > 1 else ""))
        for s in c["steps"][:10]:
            print("    %-5x %-40s -> %s +%s" % (s["addr"], s["text"], s["reg"], num(s["latency"])))
        if len(c["steps"]) > 10:
            print("    ... %d more (--json lists all)" % (len(c["steps"]) - 10))
    else:
        print("  chain none")
    per = ""
    if "cycles_per_byte" in r:
        per = ", %.4f cycles/byte of %s" % (r["cycles_per_byte"], r["per_byte_of"])
    adv = " (%s)" % " ".join("%s%+d" % kv for kv in r["advance"].items()) if r["advance"] else ""
    print("  floor %.2f cycles/iteration%s%s" % (r["floor"], per, adv))
    print("  " + r["verdict"])
    if r["assumed_ops"]:
        print("  note: cost assumed, not in the table: " + " ".join(r["assumed_ops"]))
    if r["doubles"]:
        print("  note: `%s` runs 4 per cycle, `lsl d, n, #1` 8 (%d such)" % (r["doubles"][0], len(r["doubles"])))
    for a, b, gain in r["apart"][:3]:
        print("  note: put `%s` right behind `%s`: the pair runs as one op, saves %s" % (b, a, gain))
    slow = [s for s in c["steps"] if re.match(r"(fneg|fabs) ", s["text"])] if r["bottleneck"] == "chain" else []
    if slow:
        print("  note: `%s` sits in the chain and costs %s cycles or more: fold the sign into fnmul, fmls, or fsub the other way round" % (slow[0]["text"], num(slow[0]["latency"])))
    s = r["sides"]
    if s and s["swap"]:
        print("  note: %s: first source of one op, second of another (shifts, neg and sxtw read second). On a P core that costs up to a third. Swap: %s%s" % (
            " ".join(s["regs"]), "; ".join("%s -> %s" % x for x in s["swap"][:4]), " and %d more" % (len(s["swap"]) - 4) if len(s["swap"]) > 4 else ""))
    if r["clash"]:
        print("  note: %d loads sit %d bytes apart: with the same index their low address bits agree and they run at 1 per cycle. Space them 24 bytes more" % r["clash"])
    if r["calls"]:
        print("  note: %d calls, callee cost not counted" % r["calls"])
    if r["contains_loops"]:
        print("  note: contains %d inner loop(s), one pass of each counted" % r["contains_loops"])
    if r["inner_branches"] - r["contains_loops"] > 0 or r["skipped"]:
        print("  note: inner branches taken as fall-through, %d instructions off the path" % r["skipped"])


def overrides(items, table, flag):
    for it in items or []:
        for kv in it.split(","):
            k, _, v = kv.partition("=")
            try:
                x = float(v)
            except ValueError:
                x = -1
            if k not in table or not math.isfinite(x) or x < 0 or (flag == "--width" and x == 0):
                die("bad %s %r: use name=number, names: %s" % (flag, kv, " ".join(table)))
            table[k] = x
            yield kv


def main(argv):
    p = argparse.ArgumentParser(prog="mc floor", description=HELP, epilog=DOC, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file")
    p.add_argument("--sym", metavar="NAME", help="only loops reachable from this function")
    p.add_argument("--chip", help="m4 m4-e m1 m2 m3 generic, or here, here-e = the numbers `mc insn --table [--ecore]` measured on this machine (default: this machine)")
    p.add_argument("--width", action="append", metavar="K=V", help="override a width (repeatable, or k=v,k=v)")
    p.add_argument("--lat", action="append", metavar="K=V", help="override a latency")
    p.add_argument("--arch", help="arm64 only")
    p.add_argument("--org", type=lambda s: int(s, 0), default=0, help="address of the first byte")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    key = pick_chip(a.chip)
    chip = {k: dict(v) if isinstance(v, dict) else v for k, v in CHIPS[key].items()}
    over = list(overrides(a.width, chip["width"], "--width")) + list(overrides(a.lat, chip["lat"], "--lat"))
    code, syms = load(a.file, a.arch, a.org)
    syms = {k: v for k, v in syms.items() if not re.match(r"ltmp\d+$", k)}
    found = loops(code, syms, chip, a.sym)
    if a.json:
        print(json.dumps({"chip": key, "core": chip["name"], "basis": chip["basis"], "overrides": over, "width": chip["width"],
                          "lat": chip["lat"], "loops": found}))
    else:
        print("%s, table %s%s" % (chip["name"], chip["basis"], "; overrides " + " ".join(over) if over else ""))
        if len(found) > 4:                              # costliest first, so a whole program names its hot loop at the top
            top = sorted((r for r in found if not r["contains_loops"]), key=lambda r: -r["floor"])
            print("%d loops, cycles per pass: %s%s   (one function: --sym NAME)" % (len(found), ", ".join("%s %s" % (r["label"] or hex(r["start"]), num(r["floor"])) for r in top[:6]), " ..." if len(top) > 6 else ""))
        for r in found:
            show(r)
        if not found:
            print("no loop: no backward branch%s" % (" reachable from " + a.sym if a.sym else ""))
    return 0 if found else 1
