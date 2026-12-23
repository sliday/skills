"""mc insn: measured latency and reciprocal throughput of an instruction on this chip."""
import argparse
import contextlib
import io
import json
import os
import re
import statistics
import tempfile
from . import crt
from .common import assemble_object, cache_dir, die, host, sh, split_asm

HELP = "measure latency and throughput of an instruction (or a block) on this chip"

DOC = """Latency is measured per source operand: each copy's result feeds that operand of the next copy.
Throughput is measured with results rotated over many registers, so nothing waits.
Loads get their latency from a random pointer chase (M3+ and recent x86 cores predict load values
and strides, so a constant or strided chase lies). Registers you type name roles, not numbers: the
harness renames them. --raw (implied for blocks of several instructions) runs the text as typed.

examples:
  mc insn "fmadd d0, d1, d2, d3"
  mc insn "ldr x0, [x1]" --lat --ws 4M          working set outside L1
  mc insn "udiv x0, x1, x2" --setup "mov x1, #-1; mov x2, #7"
  mc insn --pair "fmov d0, x1" "ldr x0, [x1]"   do they share a unit?
  mc insn "ldr q0,[x1],#16; fmla v1.4s,v0.4s,v2.4s"     cycles per block, as typed"""

C_MAIN = r'''
typedef void (*fn_t)(uint64_t iters, uint64_t *slots, char *buf);
typedef struct { fn_t f; int unroll, chase; const char *name; } job_t;
@DECL@
static job_t J[] = { @JOBS@ };
#define NJ ((int)(sizeof J / sizeof *J))
static const uint64_t G0[32] = { @G@ };
static const uint64_t V0[64] = { @V@ };
static uint64_t slots[512] __attribute__((aligned(64)));
static char *buf;
static uint64_t rs = 88172645463325252ull;
static uint64_t rnd(void) { rs ^= rs << 13; rs ^= rs >> 7; rs ^= rs << 17; return rs; }
static mc_t one(job_t *j, uint64_t it) {
  mc_t a, b, d; memcpy(slots, G0, 256); memcpy(slots + 32, V0, 512);
  alarm(20);
  mc_read(&a); j->f(it, slots, buf); mc_read(&b); mc_sub(&d, &a, &b); return d;
}
int main(void) {
  alarm(300); /* a killed mc must not leave this spinning */
  size_t ws = @WS@, pad = 1 << 20, stride = @STRIDE@;
  long off = @OFF@; int mode = @MODE@;
  char *m = mmap(0, ws + 2 * pad, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
  if (m == MAP_FAILED) { perror("mmap"); return 3; }
  memset(m, 0, ws + 2 * pad); buf = m + pad;
  if (mode) { /* one random cycle through every node (Sattolo) */
    size_t n = ws / stride; uint32_t *p = malloc(n * 4);
    for (size_t i = 0; i < n; i++) p[i] = (uint32_t)i;
    for (size_t i = n - 1; i > 0; i--) { size_t k = rnd() % i; uint32_t t = p[i]; p[i] = p[k]; p[k] = t; }
    for (size_t i = 0; i < n; i++) {
      uint64_t v = (uint64_t)p[i] * stride + (mode == 1 ? (uint64_t)(uintptr_t)buf : 0);
      memcpy(buf + i * stride + off, &v, 8);
    }
    free(p);
  }
  slots[100] = (uint64_t)(uintptr_t)buf;
  mc_init();
  uint64_t it[NJ];
  for (int j = 0; j < NJ; j++) { /* size each sample to about @NS@ ns */
    it[j] = 1;
    if (J[j].unroll) for (;;) {
      uint64_t best = ~0ull; for (int k = 0; k < 3; k++) { mc_t d = one(&J[j], it[j]); if (d.ns < best) best = d.ns; }
      if (best >= (J[j].chase ? @CNS@ : @NS@) || it[j] > (1ull << 30)) break;
      it[j] *= 2;
    }
  }
  printf("pmc %d\n", mc_pmc);
  for (int j = 0; j < NJ; j++) printf("job %d %d %llu %s\n", j, J[j].unroll, (unsigned long long)it[j], J[j].name);
  for (int r = 0; r < @ROUNDS@; r++) for (int j = 0; j < NJ; j++) {
    mc_t d = one(&J[j], it[j]);
    for (int k = 0; d.ecyc && k < 4; k++) { mc_settle(); d = one(&J[j], it[j]); }
    printf("s %d %llu %llu %llu %llu\n", j, (unsigned long long)d.ns, (unsigned long long)d.cyc, (unsigned long long)d.ins, (unsigned long long)d.ecyc);
  }
  return 0;
}
'''


# ------------------------------------------------------------ arch models
class Arm:
    name = "arm64"
    rx = re.compile(r"(?<![\w.#])(?:(x|w)(\d+)|([vqdshbz])(\d+)(?=\b)|(p|pn)(\d+)(?=\b)|za(\d+)(?=[hv]?\.))", re.I)
    dst = {"g": list(range(0, 16)), "v": list(range(8, 32)), "p": list(range(4, 8))}
    src = {"g": list(range(19, 26)), "v": list(range(0, 8)), "p": list(range(0, 4))}
    BASE, BUF, CNT, TMP = 26, 27, 28, 17
    store = re.compile(r"^(st[rpnul1-4]|prf|dc$)", re.I)
    nodst = re.compile(r"^(cmp|cmn|tst|fcmpe?|ccmp|ccmn|b|b\..*|cbn?z|tbn?z|nop|dmb|dsb|isb|yield|hint|ptest)$", re.I)
    load = re.compile(r"^ld", re.I)
    loadpair = re.compile(r"^ld(p|np|psw|xp|axp)$", re.I)
    chain_add = "add x0, x0, x1"
    cnt_pool = [28, 27, 26, 25, 24, 23, 22, 21, 20, 19, 15, 14, 13, 12, 11, 10, 9]
    fwd = [("stur", "ldur"), ("str", "ldr"), ("stp", "ldp"), ("stnp", "ldnp"), ("st1", "ld1")]

    @staticmethod
    def parse(m):
        if m.group(1):
            return "g", int(m.group(2))
        if m.group(3):
            return "v", int(m.group(4))
        if m.group(5):
            return "p", int(m.group(6))
        return "za", int(m.group(7))

    @staticmethod
    def rename(m, n):
        s = m.group(0)
        return re.sub(r"\d+$", str(n), s)

    @staticmethod
    def streaming(text):
        if not re.search(r"(?<![\w.])(z\d+\b|p\d+[/.]|za|zt0)", text, re.I):
            return False
        if host()["os"] == "linux":
            try:
                return " sve " not in open("/proc/cpuinfo").read()
            except OSError:
                pass
        return True

    def xfer(self, dc, d, sc, s):
        """One instruction that carries a result of class dc back to a source of class sc."""
        if (dc, sc) == ("g", "v"):
            return "fmov d%d, x%d" % (s, d), "fmov d,x"
        if (dc, sc) == ("v", "g"):
            return "fmov x%d, d%d" % (s, d), "fmov x,d"
        return None, None

    def flagback(self, mn, sc, s):
        if sc == "g":
            return "cset x%d, ne" % s, "cset"
        return "fcsel d%d, d%d, d7, ne" % (s, s), "fcsel"

    def rebase(self, dc, d, base, sz):
        """Turn a loaded offset into the next address."""
        if dc == "g":
            return ["add x%d, x%d, x%d" % (base, self.BUF, d)], "add"
        return ["fmov x%d, d%d" % (self.TMP, d), "add x%d, x%d, x%d" % (base, self.BUF, self.TMP)], "fmov x,d + add"

    def movbuf(self, r):
        return "mov x%d, x%d" % (r, self.BUF)

    def func(self, name, body, loads, setup, stream, cnt, chase, loophead):
        o = [".globl %s" % crt.sym(name), ".p2align 6", crt.sym(name) + ":",
             "stp x29, x30, [sp, #-192]!"]
        o += ["stp x%d, x%d, [sp, #%d]" % (r, r + 1, 16 + 8 * (r - 19)) for r in range(19, 29, 2)]
        o += ["stp d%d, d%d, [sp, #%d]" % (r, r + 1, 96 + 8 * (r - 8)) for r in range(8, 16, 2)]
        o += ["stp x1, x0, [sp, #160]", "str x2, [sp, #176]"]
        if stream:
            o += ["smstart"]
        o += ["ldp q%d, q%d, [x1, #%d]" % (r, r + 1, 256 + 16 * r) for r in range(0, 32, 2)]
        if stream:
            o += ["mov z%d.q, z%d.q[0]" % (r, r) for r in range(32)] + ["ptrue p%d.b" % r for r in range(16)]
        gr = [r for r in range(29) if r not in (1, 18)] + [1]
        if setup or loads is None:
            o += ["ldr x%d, [x1, #%d]" % (r, 8 * r) for r in gr]
            o += setup
        if loads is not None:
            base = 0
            if setup:
                base = 1024
                o += ["ldr x30, [sp, #160]"]
                o += ["str x%d, [x30, #%d]" % (r, base + 8 * r) for r in gr]
                o += ["add x30, x30, #%d" % (base + 256)]
                o += ["stp q%d, q%d, [x30, #%d]" % (r, r + 1, 16 * r) for r in range(0, 32, 2)]
            o += ["ldr x30, [sp, #160]"]
            for c, phys, typed in loads:
                if c == "g":
                    o += ["ldr x%d, [x30, #%d]" % (phys, base + 8 * typed)]
                elif c == "v":
                    o += ["ldr q%d, [x30, #%d]" % (phys, base + 256 + 16 * typed)]
                    if stream:
                        o += ["mov z%d.q, z%d.q[0]" % (phys, phys)]
            o += ["ldr x%d, [sp, #176]" % self.BUF, "mov x%d, x%d" % (self.BASE, self.BUF)]
        for r in chase:
            o += ["ldr x30, [sp, #160]", "ldr x%d, [x30, #800]" % r]
        o += ["ldr x%d, [sp, #168]" % cnt, "cbz x%d, 99902f" % cnt, ".p2align 6", "99901:"] + loophead + body
        o += ["sub x%d, x%d, #1" % (cnt, cnt), "cbnz x%d, 99901b" % cnt, "99902:"]
        if chase:
            o += ["ldr x30, [sp, #160]", "str x%d, [x30, #800]" % chase[0]]
        if stream:
            o += ["smstop"]
        o += ["ldp d%d, d%d, [sp, #%d]" % (r, r + 1, 96 + 8 * (r - 8)) for r in range(8, 16, 2)]
        o += ["ldp x%d, x%d, [sp, #%d]" % (r, r + 1, 16 + 8 * (r - 19)) for r in range(19, 29, 2)]
        return o + ["ldp x29, x30, [sp], #192", "ret"]


_G64 = "rax rcx rdx rbx rsp rbp rsi rdi r8 r9 r10 r11 r12 r13 r14 r15".split()
_G32 = "eax ecx edx ebx esp ebp esi edi".split() + ["r%dd" % i for i in range(8, 16)]
_G16 = "ax cx dx bx sp bp si di".split() + ["r%dw" % i for i in range(8, 16)]
_G8 = "al cl dl bl spl bpl sil dil".split() + ["r%db" % i for i in range(8, 16)]


class X86:
    name = "x86_64"
    rx = re.compile(r"\b(?:(%s)|([xyz]mm)(\d+)|(k)([1-7]))\b" % "|".join(sorted(_G64 + _G32 + _G16 + _G8, key=len, reverse=True)), re.I)
    dst = {"g": [0, 2, 6, 7, 8, 9, 10, 11], "v": list(range(4, 16)), "p": [4, 5, 6, 7]}
    src = {"g": [3, 12, 5], "v": [0, 1, 2, 3], "p": [1, 2, 3]}
    BASE, BUF, CNT, TMP = 13, 14, 15, 1
    nodst = re.compile(r"^(cmp|test|v?u?comis[sd]|v?ptest|bt|nop|prefetch\w*|[lms]fence|j\w+|push|kortest\w)$", re.I)
    implicit = re.compile(r"^(mul|i?div|cqo|cdq|cpuid|rdtscp?|xgetbv|rep\w*|xchg|xadd|cmpxchg\w*|mulx|adcx|adox|pblendv\w*|blendv\w*|push|pop|call|ret|lock)$", re.I)
    movs = re.compile(r"^v?(mov\w*|lddqu|vbroadcast\w*|p?broadcast\w*)$", re.I)
    chain_add = "add rax, rcx"
    cnt_pool = [15, 14, 13, 12, 11, 10, 9, 8, 3, 5]

    @staticmethod
    def parse(m):
        if m.group(1):
            s = m.group(1).lower()
            for t in (_G64, _G32, _G16, _G8):
                if s in t:
                    return "g", t.index(s)
        if m.group(2):
            return "v", int(m.group(3))
        return "p", int(m.group(5))

    @staticmethod
    def rename(m, n):
        if m.group(1):
            s = m.group(1).lower()
            for t in (_G64, _G32, _G16, _G8):
                if s in t:
                    return t[n]
        return (m.group(2) or m.group(4)) + str(n)

    @staticmethod
    def streaming(text):
        return False

    def xfer(self, dc, d, sc, s):
        if (dc, sc) == ("g", "v"):
            return "movq xmm%d, %s" % (s, _G64[d]), "movq x,r"
        if (dc, sc) == ("v", "g"):
            return "movq %s, xmm%d" % (_G64[s], d), "movq r,x"
        return None, None

    def flagback(self, mn, sc, s):
        if sc == "g":
            return "cmovne %s, %s" % (_G64[s], _G64[3]), "cmov"
        return None, None

    def rebase(self, dc, d, base, sz):
        if dc == "g":
            return ["lea %s, [%s + %s]" % (_G64[base], _G64[self.BUF], _G64[d])], "lea"
        return ["movq %s, xmm%d" % (_G64[self.TMP], d),
                "lea %s, [%s + %s]" % (_G64[base], _G64[self.BUF], _G64[self.TMP])], "movq r,x + lea"

    def movbuf(self, r):
        return "mov %s, %s" % (_G64[r], _G64[self.BUF])

    def func(self, name, body, loads, setup, stream, cnt, chase, loophead):
        sv = [3, 5, 12, 13, 14, 15]
        o = [".globl %s" % crt.sym(name), ".p2align 6", crt.sym(name) + ":"] + ["push %s" % _G64[r] for r in sv]
        o += ["push rdx", "push rdi", "push rsi"]                 # [rsp]=slots [rsp+8]=iters [rsp+16]=buf
        o += ["movups xmm%d, [rsi + %d]" % (r, 256 + 16 * r) for r in range(16)]
        if re.search(r"[yz]mm", " ".join(body[:40] + setup)):
            o += ["vinsertf128 ymm%d, ymm%d, xmm%d, 1" % (r, r, r) for r in range(16)]
        gr = [r for r in range(16) if r not in (4, 6)] + [6]
        if setup or loads is None:
            o += ["mov %s, [rsi + %d]" % (_G64[r], 8 * r) for r in gr] + setup
        if loads is not None:
            base = 0
            if setup:
                base = 1024
                o += ["push rsi", "mov rsi, [rsp + 8]"]
                o += ["mov [rsi + %d], %s" % (base + 8 * r, _G64[r]) for r in gr if r != 6]
                o += ["pop [rsi + %d]" % (base + 48)]
                o += ["movups [rsi + %d], xmm%d" % (base + 256 + 16 * r, r) for r in range(16)]
            o += ["mov rsi, [rsp]"]
            for c, phys, typed in sorted(loads, key=lambda t: t[:2] == ("g", 6)):
                if c == "g":
                    o += ["mov %s, [rsi + %d]" % (_G64[phys], base + 8 * typed)]
                elif c == "v":
                    o += ["movups xmm%d, [rsi + %d]" % (phys, base + 256 + 16 * typed)]
            o += ["mov %s, [rsp + 16]" % _G64[self.BUF], "mov %s, %s" % (_G64[self.BASE], _G64[self.BUF])]
        for r in sorted(chase, key=lambda r: r == 6):
            o += ["mov %s, [rsp]" % _G64[r], "mov %s, [%s + 800]" % (_G64[r], _G64[r])]
        o += ["mov %s, [rsp + 8]" % _G64[cnt], "test %s, %s" % (_G64[cnt], _G64[cnt]), "jz 99902f", ".p2align 6", "99901:"]
        o += loophead + body + ["dec %s" % _G64[cnt], "jnz 99901b", "99902:"]
        if chase:
            t = _G64[cnt]
            o += ["mov %s, [rsp]" % t, "mov [%s + 800], %s" % (t, _G64[chase[0]])]
        o += ["add rsp, 24"] + ["pop %s" % _G64[r] for r in reversed(sv)]
        if re.search(r"[yz]mm", " ".join(body[:40])):
            o += ["vzeroupper"]
        return o + ["ret"]


# ------------------------------------------------------------ one instruction
class Insn:
    def __init__(self, text, A):
        self.t, self.A = text, A
        self.mn = text.split()[0].lower()
        self.occ = []                     # (start, end, class, typed number, in_memory)
        ops = len(self.mn)
        br = [(m.start(), m.end()) for m in re.finditer(r"\[[^\]]*\]", text[ops:])]
        mem = [(a + ops, b + ops) for a, b in br if A.rx.search(text[a + ops:b + ops]) and not text[a + ops - 1:a + ops].isalnum()]
        self.mem = mem[0] if mem else None
        self.m = [m for m in A.rx.finditer(text) if m.start() >= ops]
        for m in self.m:
            c, n = A.parse(m)
            self.occ.append((m.start(), m.end(), c, n, bool(self.mem and self.mem[0] <= m.start() < self.mem[1])))
        self.disp = 0
        self.wb = False
        if self.mem:
            inner = text[self.mem[0]:self.mem[1]]
            d = re.search(r"#\s*(-?(?:0x)?[0-9a-f]+)\s*\]", inner, re.I) if A.name == "arm64" else re.search(r"([+-]\s*(?:0x)?[0-9a-f]+)\s*\]", inner, re.I)
            if d and not re.search(r"lsl|uxt|sxt", inner, re.I):
                self.disp = int(d.group(1).replace(" ", ""), 0)
            if A.name == "arm64":
                rest = text[self.mem[1]:]
                self.wb = bool(re.match(r"\s*!", rest) or re.match(r"\s*,\s*(#|x)", rest))
        arm = A.name == "arm64"
        firstmem = bool(self.occ and self.occ[0][4]) or bool(self.mem and self.occ and self.mem[0] < self.occ[0][0])
        self.is_store = bool(self.mem) and (bool(A.store.match(self.mn)) if arm else firstmem and not A.nodst.match(self.mn))
        self.is_load = bool(self.mem) and not self.is_store and bool(A.load.match(self.mn) if arm else A.movs.match(self.mn))
        self.sets_flags_only = bool(re.match(r"^(cmp|cmn|tst|fcmpe?|ccmp|ccmn|test)$", self.mn))
        nd = 0
        regs = [i for i, o in enumerate(self.occ) if not o[4]]
        if not self.is_store and not A.nodst.match(self.mn) and regs:
            nd = 1
            if arm and self.is_load:
                b = re.search(r"\{([^}]*)\}", text)
                nd = len([1 for i in regs if b and b.start() <= self.occ[i][0] < b.end()]) or (2 if A.loadpair.match(self.mn) else 1)
        self.d = regs[:nd]
        self.srcs = []                    # source groups: ((class, typed), [occurrence index])
        for i in regs[nd:]:
            k = self.occ[i][2:4]
            for g in self.srcs:
                if g[0] == k:
                    g[1].append(i)
                    break
            else:
                self.srcs.append((k, [i]))
        self.midx = [i for i, o in enumerate(self.occ) if o[4]]
        self.keep = set()
        if not arm and re.search(r"\bcl\b", text):
            self.srcs = [g for g in self.srcs if g[0] != ("g", 1)]

    def sub(self, mp):
        """Rebuild the text with occurrence index -> physical register."""
        out, p = "", 0
        for i, m in enumerate(self.m):
            out += self.t[p:m.start()] + (self.A.rename(m, mp[i]) if i in mp else m.group(0))
            p = m.end()
        return out + self.t[p:]

    def srcmap(self):
        """Fixed registers for every source; the first memory register is the base, the next the index."""
        mp, loads, cur = {}, [], {"g": 0, "v": 0, "p": 0}
        for (c, n), idx in self.srcs:
            if c == "za":
                continue
            if cur[c] >= len(self.A.src[c]):
                return None, None
            r = self.A.src[c][cur[c]]
            cur[c] += 1
            loads.append((c, r, n))
            for i in idx:
                mp[i] = r
        for k, i in enumerate(self.midx):
            c, n = self.occ[i][2:4]
            if k == 0 and c == "g":
                mp[i] = self.A.BASE
            else:
                if cur[c] >= len(self.A.src[c]):
                    return None, None
                r = self.A.src[c][cur[c]]
                cur[c] += 1
                mp[i] = r
                loads.append((c, r, n))
        return mp, loads

    def dest(self, k, limit=99):
        """Register map and load list for the k-th rotating copy of the destinations."""
        mp, loads = {}, []
        nd = len(self.d)
        for j, i in enumerate(self.d):
            c, n = self.occ[i][2:4]
            if c == "za":
                sz = re.match(r"za\d+[hv]?\.(\w)", self.t[self.occ[i][0]:], re.I)
                mp[i] = k % {"b": 1, "h": 2, "s": 4, "d": 8, "q": 16}.get(sz.group(1).lower() if sz else "s", 4)
                continue
            pool = [r for r in self.A.dst[c] if not (self.A.name != "arm64" and r == 1)]
            slots = min(limit, len(pool) // nd)
            mp[i] = pool[(k % slots) * nd + j]
            loads.append((c, mp[i], n))
        return mp, loads


def jobs_for(ins, A, want_lat, want_tput, ws):
    """-> list of (name, kind, label, unroll, body, loads, chase regs, loop head)"""
    J, smap = [], ins.srcmap()
    if smap[0] is None or (A.name != "arm64" and A.implicit.match(ins.mn)):
        return None, {}
    sm, sl = smap
    info = {"off": ins.disp, "mode": 0}
    arm = A.name == "arm64"
    head = [A.movbuf(A.BASE)] if ins.wb else []
    if want_tput:
        # several loop sizes and rotation depths; the fastest is the machine's limit, the others hit front-end
        # or scheduler effects (M4: fmla over 24 rotating accumulators is slower than over 16)
        for U, lim in ((240, 99), (240, 16), (240, 20), (960, 99)):
            if ins.wb:
                U = min(U, 480)
            if lim < 99 and not (ins.d and ins.occ[ins.d[0]][2] == "v"):
                continue
            body, loads = [], list(sl)
            for k in range(U):
                dm, dl = ins.dest(k, lim)
                body.append(ins.sub({**sm, **dm}))
                loads += [x for x in dl if x not in loads]
            J.append(("tput%d_%d" % (U, lim), "tput", "", U, body, loads, [], head))
    if not want_lat:
        return J, info
    U = 120
    if ins.d and not ins.is_load:
        dc, dn = ins.occ[ins.d[0]][2:4]
        # through the destination itself: shows whether the instruction also reads it
        dm, dl = ins.dest(0)
        J.append(("latdst", "latdst", ins.t[ins.occ[ins.d[0]][0]:ins.occ[ins.d[0]][1]], U, [ins.sub({**sm, **dm})] * U, sl + dl, [], head))
        for gi, ((c, n), idx) in enumerate(ins.srcs):
            lab = ins.t[ins.occ[idx[0]][0]:ins.occ[idx[0]][1]]
            loads = list(sl)
            if c == dc and c != "za":
                # two registers, so a same-register shortcut in rename cannot hide the latency
                a, la = ins.dest(0)
                b, lb = ins.dest(1)
                ra, rb = a[ins.d[0]], b[ins.d[0]]
                one = ins.sub({**sm, **a, **{i: rb for i in idx}})
                two = ins.sub({**sm, **b, **{i: ra for i in idx}})
                J.append(("lat%d" % gi, "lat", lab, U, [one, two] * (U // 2), loads + la + lb, [], head))
            elif "za" not in (c, dc):
                dm, dl = ins.dest(0)
                back, via = A.xfer(dc, dm[ins.d[0]], c, sm[idx[0]])
                if back:
                    J.append(("lat%d" % gi, "round", lab + " -> result -> " + via, U, [ins.sub({**sm, **dm}), back] * U, loads + dl, [], head))
    elif ins.sets_flags_only:
        for gi, ((c, n), idx) in enumerate(ins.srcs):
            back, via = A.flagback(ins.mn, c, sm[idx[0]])
            if back:
                J.append(("lat%d" % gi, "round", ins.t[ins.occ[idx[0]][0]:ins.occ[idx[0]][1]] + " -> flags -> " + via, U, [ins.sub(sm), back] * U, list(sl), [], head))
    elif ins.is_load and ins.d and ins.occ[ins.midx[0]][2] == "g":
        dc, _ = ins.occ[ins.d[0]][2:4]
        a, la = ins.dest(0)
        b, lb = ins.dest(1)
        tok = ins.t[ins.occ[ins.d[0]][0]:ins.occ[ins.d[0]][1]].lower()
        if arm:
            small = {"b": 1, "h": 2}.get(re.sub(r"^ld(apr|ar|xr|axr|ur|tr|r)(s?)", "", ins.mn)[:1], 8)
            full = dc == "g" and tok[0] == "x" and small == 8 and not re.search(r"sw$|r[a-z]*s[bhw]$", ins.mn)
            signed = bool(re.search(r"s[bhw]$", ins.mn))
        else:
            small = 1 if "byte" in ins.t.lower() and "xmmword" not in ins.t.lower() or re.match(r"^\w*l$|r\d+b$", tok) and dc == "g" and tok in _G8 else 2 if re.search(r"\bword", ins.t.lower()) or tok in _G16 else 8
            full = dc == "g" and tok in _G64 and ins.mn == "mov"
            signed = ins.mn.startswith("movsx")
        info["mode"] = 1 if full else 2
        if small == 1 and signed:
            info["limit"] = 128
        elif small == 1:
            info["limit"] = 256
        elif small == 2:
            info["limit"] = 32768
        base = ins.midx[0]
        loads = [x for x in sl] + la + lb
        if full:
            ra, rb = a[ins.d[0]], b[ins.d[0]]
            J.append(("lat0", "lat", "address", U, [ins.sub({**sm, **a, base: rb}), ins.sub({**sm, **b, base: ra})] * (U // 2), loads, [rb, ra], []))
        else:
            step, via = A.rebase(dc, a[ins.d[0]], A.BASE, small)
            if arm and dc == "v" and re.match(r"ld\dr$|.*\}\[", ins.mn + " " + ins.t, re.I) or arm and re.match(r"ld\dr$", ins.mn, re.I):
                step, via = step[:1] + ["and x%d, x%d, #1" % (A.TMP, A.TMP)] + step[1:], "fmov x,d + and + add"      # a lane keeps old bits, a copy fills the top half: no address
            # BASE persists across calls, so a big working set is not re-walked from its warm start
            J.append(("lat0", "round", "address -> value -> " + via, U, ([ins.sub({**sm, **a})] + step) * U, loads, [A.BASE], []))
    elif ins.is_store and ins.srcs:
        ld = None
        if arm:
            for s, l in A.fwd:
                if ins.mn.startswith(s):
                    ld = l + ins.mn[len(s):] + ins.t[len(ins.mn):]
                    break
        else:
            ld = ins.mn + " " + ins.t[ins.mem[1]:].lstrip(" ,") + ", " + ins.t[len(ins.mn):ins.mem[1]].strip()
        if ld and not ins.wb:
            L = Insn(ld, A)
            mp = {}
            for i, o in enumerate(L.occ):
                for j, q in enumerate(ins.occ):
                    if o[2:5] == q[2:5]:
                        mp[i] = sm[j]
            J.append(("lat0", "round", "data -> memory -> " + ld.split()[0], U, [ins.sub(sm), L.sub(mp)] * U, list(sl), [], []))
    return J, info


def defaults(text, A):
    """Starting register values: integers small and odd, floats near 1 in the element type in use,
    so nothing turns denormal, infinite or NaN within a sample."""
    import struct
    t = text.lower()
    g = [0x0123456789ABCDEF if r == 0 else 2 * r + 1 for r in range(32)]
    if re.search(r"\d\.(8|16)?h|\bh\d+\b|ph\b|sh\b", t):
        p = lambda x: struct.pack("<e", x) * 8
    elif re.search(r"\d\.(2|4)?s\b|\bs\d+\b|[ps]s\b", t):
        p = lambda x: struct.pack("<f", x) * 4
    else:
        p = lambda x: struct.pack("<d", x) * 2
    v = []
    for r in range(32):
        v += struct.unpack("<QQ", p(1.2345678 if r == 0 else 1.0 + r * 1.2e-7))
    return g, v


def size(s):
    m = re.fullmatch(r"(\d+)([kmg]?)b?", s.strip().lower())
    if not m:
        die("bad size %r: write 32K, 4M, 64M" % s)
    return int(m.group(1)) << {"": 0, "k": 10, "m": 20, "g": 30}[m.group(2)]


def build_run(A, jobs, info, setup, text, ws, rounds, keep=None):
    """jobs: (name, kind, label, unroll, body, loads, chase, head, cnt). Returns parsed samples."""
    stream = A.streaming(text + "\n" + "\n".join(setup))
    out = []
    if A.name == "x86_64":
        out.append(".intel_syntax noprefix")
    out.append(".text")
    for j in jobs:
        s = stream and j[0] not in ("calib", "empty")
        out += A.func("mc_" + j[0], j[4], j[5], setup if j[0] not in ("calib", "empty") else [], s, j[8], j[6], j[7])
    if host()["os"] == "linux":
        out.append('.section .note.GNU-stack,"",%progbits')
    with tempfile.TemporaryDirectory(prefix="mc-insn-") as d:
        obj = assemble_object("\n".join(out), A.name, host()["os"], what="measurement loop for %r" % text)
        with open(d + "/k.o", "wb") as f:
            f.write(obj)
        g, v = defaults(text, A)
        if info.get("zero"):
            for r in info["zero"]:
                g[r] = 0
        for r in info.get("bufregs", []):
            g[r] = None
        c = C_MAIN
        big = ws > 65536
        rep = {"DECL": "\n".join("extern void mc_%s(uint64_t, uint64_t *, char *);" % j[0] for j in jobs),
               "JOBS": ", ".join('{mc_%s, %d, %d, "%s"}' % (j[0], j[3], 1 if j[0] == "lat0" and info["mode"] else 0, j[0]) for j in jobs),
               "G": ", ".join("0x%xull" % (x or 0) for x in g), "V": ", ".join("0x%xull" % x for x in v),
               "WS": str(min(ws, info.get("limit", ws))), "STRIDE": "8" if info.get("limit", 999) <= 256 else "128" if big else "64",
               "OFF": str(info["off"]), "MODE": str(info["mode"]), "NS": "12000", "CNS": "1500000" if big else "12000",
               "ROUNDS": str(min(rounds, 40) if big else rounds)}
        for k, x in rep.items():
            c = c.replace("@%s@" % k, x)
        if info.get("bufregs"):
            c = c.replace("mc_read(&a); j->f", " ".join("slots[%d] = (uint64_t)(uintptr_t)buf;" % r for r in info["bufregs"]) + " mc_read(&a); j->f")
        with open(d + "/m.c", "w") as f:
            f.write(crt.RT + c)
        r = sh([crt.cc()] + crt.cc_flags() + ["-O2", "-w", d + "/m.c", d + "/k.o", "-o", d + "/m"])
        if r.returncode:
            die("harness does not link:\n" + r.stderr)
        if keep:
            with open(keep, "w") as f:
                f.write("\n".join(out))
        r = sh([d + "/m"], timeout=300)
    if r.returncode:
        sig = {-14: "one loop ran 20 s: the block never ends", -12: "SIGSYS: that system call is refused", -5: "SIGTRAP",
               -4: "SIGILL: this CPU (or this mode) lacks the instruction. Check `mc probe`",
               -10: "SIGBUS: bad address. Point base registers with --setup, or leave them at the default buffer",
               -11: "SIGSEGV: bad address. Point base registers with --setup, or leave them at the default buffer"}
        die("%r crashed the harness: %s" % (text, sig.get(r.returncode, "exit %d %s" % (r.returncode, r.stderr))), 1)
    return r.stdout


def analyse(raw):
    """-> {job: dict(cyc=per copy, med=, ins=, ghz)}, pmc flag, unit (cycles per chained add)"""
    jobs, S, pmc = {}, {}, 0
    for line in raw.splitlines():
        f = line.split()
        if f[0] == "pmc":
            pmc = int(f[1])
        elif f[0] == "job":
            jobs[int(f[1])] = (f[4], int(f[2]), int(f[3]))
        elif f[0] == "s":
            S.setdefault(int(f[1]), []).append(tuple(map(int, f[2:])))
    idx = {v[0]: k for k, v in jobs.items()}
    cal, emp = idx["calib"], idx["empty"]
    n_cal = jobs[cal][1] * jobs[cal][2]
    res = {}
    if pmc:
        # cycles another core type ran are another chip's numbers: drop those samples
        ok = {j: [s for s in v if s[3] == 0] for j, v in S.items()}
        if min(len(v) for v in ok.values()) < 5:
            die("the scheduler kept this thread on efficiency cores. Fix: retry when the machine is less busy", 1)
        e_c, e_i = min(s[1] for s in ok[emp]), min(s[2] for s in ok[emp])
        unit = (min(s[1] for s in ok[cal]) - e_c) / n_cal
        for j, (name, U, it) in jobs.items():
            if U:
                c = sorted((s[1] - e_c) / (U * it) for s in ok[j])
                res[name] = {"min": c[0], "med": c[len(c) // 2], "ins": (min(s[2] for s in ok[j]) - e_i) / (U * it)}
        ghz = statistics.median((s[1] - e_c) / max(1, s[0]) for s in ok[cal])
    else:
        e = min(s[0] for s in S[emp])
        unit = 1.0
        base = [(s[0] - e) / n_cal for s in S[cal]]
        for j, (name, U, it) in jobs.items():
            if U:
                c = []
                for r, s in enumerate(S[j]):
                    b0, b1 = base[r], base[min(r + 1, len(base) - 1)]   # chain before and after
                    if j == cal:
                        b0 = b1 = base[r]
                    if b0 > 0 and abs(b0 - b1) < 0.05 * b0:            # frequency held still
                        c.append((s[0] - e) / (U * it) / ((b0 + b1) / 2))
                c.sort()
                if len(c) < 5:
                    die("clock too unstable for a measurement: fewer than 5 rounds had a steady frequency. Retry", 1)
                res[name] = {"min": c[len(c) // 4], "med": c[len(c) // 2], "ins": None}
        ghz = 1 / min(base)
    return res, pmc, unit, ghz


def assembles(J, A):
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            assemble_object("\n".join(x for j in J for x in j[4][:64]), A.name, host()["os"])
        return True
    except SystemExit:
        return False


def calib_jobs(A):
    two = [("calib", "calib", "", 200, [A.chain_add] * 200, None, [], [], A.CNT),
           ("empty", "empty", "", 0, [], None, [], [], A.CNT)]
    return two


def measure(text, setup="", lat=True, tput=True, raw=False, ws=32768, rounds=120, keep=None):
    crt.posix_only("insn")
    A = Arm() if host()["arch"] == "arm64" else X86()
    lines = [l.strip() for l in re.split(r"[;\n]", text.replace("\\n", "\n")) if l.strip()]
    sl = [l.strip() for l in re.split(r"[;\n]", setup.replace("\\n", "\n")) if l.strip()]
    if not lines:
        die("no instruction given")
    assemble_object("\n".join(lines), A.name, host()["os"])       # a syntax error must point at the user's text
    raw = raw or len(lines) > 1
    res = {"insn": "; ".join(lines), "notes": []}
    J = None
    if not raw:
        ins = Insn(lines[0], A)
        J, info = jobs_for(ins, A, lat, tput or lat, ws)     # the throughput tells if the destination is read too
        if J:
            info["zero"] = [ins.occ[i][3] for i in ins.midx[1:]] if not sl else []
            jobs = calib_jobs(A) + [(n, k, l, u, b, ld, ch, h, A.CNT) for n, k, l, u, b, ld, ch, h in J]
            if not assembles(J, A):           # an operand rule (register lists, w8-w11 ...) forbids some renaming
                good = [j for j in J if assembles([j], A)]
                if any(j[1] == "tput" for j in good) or not tput:
                    if len(good) < len(J):
                        res["notes"].append("not measured, operand rules forbid the chain: " + ", ".join(j[2] for j in J if j not in good))
                    J = good
                else:
                    J = None
                jobs = calib_jobs(A) + [(*j, A.CNT) for j in J or []]
        if not J:
            res["notes"].append("registers are constrained or implicit: measured as typed, so the number is a latency only if "
                                "the text feeds itself")
        elif info["mode"] and ws > 32768:
            res["notes"].append("working set %d KB, 128-byte nodes; TLB misses included" % (ws >> 10))
    if not J and A.name == "arm64":
        b = {k: {m[1] for l in lines for m in [re.match(k + r"\w*\s.*\[\s*([xs]\w+)", l)] if m} for k in ("ld", "st")}
        if any(x != y for x in b["ld"] for y in b["st"]) and not any(re.search(r"\b%s\b" % x, setup) for x in b["ld"] | b["st"]):
            res["notes"].append("%s hold one address here, so loads read what the stores wrote. Apart: --setup \"add %s, %s, #512\"" % (
                " and ".join(sorted(b["ld"] | b["st"])), max(b["st"]), min(b["ld"])))
    if not J:
        used = set(A.parse(m)[1] for l in lines for m in A.rx.finditer(l) if A.parse(m)[0] == "g")
        used |= set(A.parse(m)[1] for l in sl for m in A.rx.finditer(l) if A.parse(m)[0] == "g")
        free = [r for r in A.cnt_pool if r not in used]
        if not free:
            die("the block uses every general register: leave one free for the loop counter")
        info = {"off": 0, "mode": 0, "zero": [], "bufregs": []}
        heads = []
        for l in lines:
            i = Insn(l, A)
            for k, q in enumerate(i.midx):
                n = i.occ[q][3]
                if i.occ[q][2] == "g":          # --setup runs later and may overwrite these
                    info["zero" if k else "bufregs"].append(n)
                    if i.wb and not k and n not in [h for h, _ in heads]:
                        heads.append((n, l))
        U = max(1, 240 // len(lines))
        hd = []
        if heads and len(free) > 1:
            r = free[1]
            info["bufregs"].append(r)
            hd = [("mov x%d, x%d" if A.name == "arm64" else "mov %s, %s") % ((h, r) if A.name == "arm64" else (_G64[h], _G64[r])) for h, _ in heads]
        jobs = calib_jobs(A) + [("raw%d" % u, "raw", "", u, lines * u, None, [], hd, free[0]) for u in (U, U * 4)]
    out = build_run(A, jobs, info, sl, "; ".join(lines), ws, rounds, keep)
    R, pmc, unit, ghz = analyse(out)
    res.update(unit=round(unit, 3), source="cycle counter" if pmc else "clock / add chain", ghz=round(ghz, 2))
    by = {}
    for j in jobs:
        by.setdefault(j[1], []).append((j, R.get(j[0])))
    best = lambda k: min((r["min"] for _, r in by.get(k, [])), default=None)
    noisy = max([r["med"] / r["min"] for k, v in by.items() if k != "empty" for _, r in v if r and r["min"] > 0] or [1])
    res["noise"] = round(noisy, 2)
    big = ws > 65536
    if tput and "tput" in by:
        res["rtput"] = round(best("tput"), 3)
        res["tput_text"] = by["tput"][0][0][4][0]
    if "raw" in by:
        res["cycles_per_block"] = round(best("raw"), 3)
    if lat and J:
        L = []
        for k in ("latdst", "lat", "round"):
            for j, r in by.get(k, []):
                v = r["med"] if big and info["mode"] else r["min"]
                if k == "latdst":
                    if v < 1.3 * (best("tput") or 0.5) or v < 0.9:
                        continue        # it does not read its destination
                L.append({"through": j[2] + (" (destination, read and written)" if k == "latdst" else ""),
                          "cycles": round(v, 2), "round_trip": k == "round", "text": "; ".join(j[4][:3 if k == "round" else 2])})
        res["latency"] = L
        if not L:
            res["notes"].append("no register path from an input to an output: no latency to measure this way. "
                                "Write a self-feeding block and use --raw")
    if pmc:
        for j, r in [x for k in ("tput", "lat", "round", "raw", "latdst") for x in by.get(k, [])]:
            n = (len([l for l in j[4] if not l.endswith(":")]) + len(j[7]) + 2) / j[3]
            if r["ins"] and abs(r["ins"] / n - 1) > 0.03 and not re.search(r"\bsm(start|stop)|^b|cb", text):
                res["notes"].append("retired %.2f instructions per copy, expected %.2f: the loop is not what it seems" % (r["ins"], n))
                break
    if re.match(r"(?i)^v?(f?div|sdiv|udiv|idiv|f?sqrt|frint|divs|sqrts)", lines[0]):
        res["notes"].append("divide and square root can depend on operand values: pin yours with --setup")
    if re.match(r"(?i)^st", lines[0]) and lat and J:
        res["notes"].append("store to load at one fixed address; a core may forward this faster than at a new address")
    if re.match(r"(?i)^st[1r]\S*\s+\{?\s*(z\d|za)", lines[0]):
        res["notes"].append("SME/SVE stores to one fixed address merge, so this number is too good. To new addresses an M4 stores 64 bytes per cycle: 4 cycles for 4 vectors")
    res["ok"] = abs(unit - 1) <= 0.02
    if not res["ok"]:
        res["notes"].append("UNIT CHECK FAILED: the add chain must cost 1.00 cycle. Do not use these numbers")
    return res


def show(r, chip):
    print("%s    [%s]" % (r["insn"], chip))
    for l in r.get("latency", []):
        print("  %-9s %6.2f cycles  through %s" % ("roundtrip" if l["round_trip"] else "latency", l["cycles"], l["through"]))
    if "rtput" in r:
        print("  rtput     %6.3f cycles  (%.2f per cycle)" % (r["rtput"], 1 / r["rtput"] if r["rtput"] else 0))
    if "cycles_per_block" in r:
        print("  block     %6.3f cycles per copy, as typed" % r["cycles_per_block"])
    print("  check     add chain %.2f cycle, %s, %.2f GHz, median/min %.2f" % (r["unit"], r["source"], r["ghz"], r["noise"]))
    for n in r["notes"]:
        print("  note: " + n)


def pair(a, b, setup="", rounds=120, keep=None):
    """Do two instructions wait for the same unit? Each alone, then turn by turn, results in registers nobody reads."""
    crt.posix_only("insn")
    A = Arm() if host()["arch"] == "arm64" else X86()
    assemble_object(a + "\n" + b, A.name, host()["os"])
    B = type(A)()
    B.src = {c: r[::-1] for c, r in A.src.items()}        # other registers: fcmp + fcsel reading the same two fuse
    ins, J, info = [Insn(t.strip(), x) for t, x in ((a, A), (b, B))], [], None
    maps = []
    for k, i in enumerate(ins):
        js, inf = jobs_for(i, A, False, True, 32768)
        if not js:
            die("%r has fixed or too many registers: --pair cannot keep it independent. Use --raw on a block of your own" % i.t)
        J += [("%s_%s" % ("ab"[k], j[0]), "ab"[k]) + j[2:] for j in js]
        maps.append(i.srcmap())
        info = info or inf
    head = J[0][7] or J[-1][7]
    if ins[0].mem and ins[1].mem and ins[0].is_store != ins[1].is_store:        # else the load reads what the store wrote
        for i, (mp, _) in zip(ins, maps):
            if i.is_load and not i.wb:
                mp[i.midx[0]] = A.BUF
        head = ["add x%d, x%d, #512" % (A.BASE, A.BUF) if A.name == "arm64" else "lea %s, [%s + 512]" % (_G64[A.BASE], _G64[A.BUF])]
    for U, lim in ((120, 99), (120, 16), (480, 99)):
        body, loads = [], maps[0][1] + maps[1][1]
        for k in range(U):
            for q, i in enumerate(ins):
                dm, dl = i.dest(2 * k + q, lim)
                body.append(i.sub({**maps[q][0], **dm}))
                loads += [x for x in dl if x not in loads]
        J.append(("ab%d_%d" % (U, lim), "ab", "", U, body, loads, [], head))
    J.append(("nop", "nop", "", 240, ["nop"] * 240, [], [], []))
    info["zero"] = [i.occ[q][3] for i in ins for q in i.midx[1:]]
    sl = [l.strip() for l in re.split(r"[;\n]", setup.replace("\\n", "\n")) if l.strip()]
    jobs = calib_jobs(A) + [(*j, A.CNT) for j in J if assembles([j], A)]
    R, pmc, unit, ghz = analyse(build_run(A, jobs, info, sl, a + " | " + b, 32768, rounds, keep))
    c = {}
    for j in jobs:
        if j[1] in ("a", "b", "ab", "nop"):
            c[j[1]] = min(c.get(j[1], 1e9), R[j[0]]["min"])
    if len(c) < 4:
        die("operand rules forbid the renaming of %r and %r. Use --raw on a block of your own" % (a, b))
    share = (c["ab"] - max(c["a"], c["b"])) / min(c["a"], c["b"])
    if share >= 1.3:
        say = "they share a unit and get in each other's way: more than the sum. Keep them in separate loops if you can"
    elif share >= .8:
        say = "they share a unit: each one delays the other"
    elif share <= .15:
        say = "no shared limit: the cheaper one fits beside the other"
    else:
        say = "partly shared: some of the units, or the scheduler"
    if share > .15 and c["ab"] < 2.15 * c["nop"]:
        say = "only the decode width (%.0f per cycle) limits them" % (1 / c["nop"])
    return {"a": a, "b": b, "cycles": {"a": round(c["a"], 3), "b": round(c["b"], 3), "together": round(c["ab"], 3)}, "share": round(share, 2), "verdict": say,
            "unit": round(unit, 3), "source": "cycle counter" if pmc else "clock / add chain", "ok": abs(unit - 1) <= .02}


# (kind, `mc floor` key, instruction, what to read): "tput" = 1 / reciprocal throughput, a number = that row of the latency list.
# "pair" = 1 if the two share a unit, "wide" = cost against the scalar form, "twin" = extra slots of reading one register twice,
# "fadd", "fmul" = cycles on top when a bitwise op reads the result, "fuse" = 1 if the pair runs as one op.
# No row for `load`: a pointer chase (load to load) has its own short path (M4: 3 cycles, 4 for other uses).
TABLE = [("width", "int", "add x0, x1, x2", "tput"), ("width", "flag", "csel x0, x1, x2, lo", "tput"), ("width", "flagset", "adds x0, x1, x2", "tput"), ("width", "mul", "mul x0, x1, x2", "tput"),
         ("width", "bit", "bfi x0, x1, #3, #7", "tput"), ("width", "idiv", "udiv x0, x1, x2", "tput"), ("width", "neon", "add v0.4s, v1.4s, v2.4s", "tput"),
         ("width", "nmul", "mul v0.4s, v1.4s, v2.4s", "tput"), ("width", "fcmp", "fcmp d0, d1", "tput"), ("width", "crc", "crc32cx w0, w1, x2", "tput"),
         ("width", "fdiv", "fdiv s0, s1, s2", "tput"), ("width", "load", "ldr x0, [x1]", "tput"), ("width", "store", "str x0, [x1]", "tput"),
         ("lat", "alu", "add x0, x1, x2", 0), ("lat", "shifted", "add x0, x1, x2, lsl #7", 1), ("lat", "mul", "mul x0, x1, x2", 0),
         ("lat", "madd", "madd x0, x1, x2, x3", 0), ("lat", "div", "udiv x0, x1, x2", 0), ("lat", "crc", "crc32cx w0, w1, x2", 0),
         ("lat", "neon", "add v0.4s, v1.4s, v2.4s", 0), ("lat", "fadd", "fadd v0.4s, v1.4s, v2.4s", 0),
         ("lat", "fmul", "fmul v0.4s, v1.4s, v2.4s", 0), ("lat", "fma", "fmla v0.4s, v1.4s, v2.4s", 0), ("lat", "fmaelem", "fmla v0.4s, v1.4s, v2.s[0]", 1),
         ("lat", "fdivs", "fdiv s0, s1, s2", 0), ("lat", "fdivd", "fdiv d0, d1, d2", 0), ("lat", "fsqrts", "fsqrt s0, s1", 0), ("lat", "fsqrtd", "fsqrt d0, d1", 0),
         # blocks that feed themselves: (cycles - one known part) / copies of the wanted part
         ("width", "issue", "nop", "raw"), ("lat", "tbl3", "tbl v0.16b, {v1.16b-v3.16b}, v0.16b", "raw"),
         ("lat", "tbl4", "tbl v0.16b, {v1.16b-v4.16b}, v0.16b", "raw"), ("lat", "neon3", "uqsub v0.16b, v0.16b, v1.16b", "raw"),
         ("lat", "fmov_xd", "fmov x0, d0; fmov d0, x0", "half"), ("lat", "fmov_dx", "fmov x0, d0; fmov d0, x0", "half"),
         ("lat", "ins_x", "ins v0.d[0], x0; fmov x0, d0", "less"), ("lat", "cvt_x", "scvtf d0, x0; fmov x0, d0", "less"),
         # operand paths, and what shares a unit with what
         ("lat", "shift_rn", "add x0, x1, x2, lsl #7", 0), ("lat", "elem_acc", "fmla v0.4s, v1.4s, v2.s[0]", 0),
         ("lat", "x2v_load", "fmov d0, x1 | ldr x0, [x1]", "pair"), ("lat", "bit_mul", "bfi x0, x1, #3, #7 | mul x0, x1, x2", "pair"),
         ("lat", "in3_nmul", "bsl v0.16b, v1.16b, v2.16b | mul v0.4s, v1.4s, v2.4s", "pair"), ("lat", "fcmp_nmul", "fcmp d0, d1 | mul v0.4s, v1.4s, v2.4s", "pair"),
         ("lat", "v2x_nmul", "fmov x0, d1 | mul v0.4s, v1.4s, v2.4s", "pair"), ("lat", "fcsel_fcmp", "fcsel d0, d1, d2, lo | fcmp d0, d1", "pair"),
         ("lat", "div_q", "fdiv v0.4s, v1.4s, v2.4s", "wide"), ("lat", "same_src", "add x0, x1, x1", "twin"), ("lat", "struct3", "ld3 {v0.16b, v1.16b, v2.16b}, [x1]", "cost"),
         ("lat", "fadd_out", "fadd v0.4s, v0.4s, v1.4s; eor v0.16b, v0.16b, v2.16b", "fadd"), ("lat", "fmul_out", "fmul v0.4s, v0.4s, v1.4s; eor v0.16b, v0.16b, v2.16b", "fmul"),
         ("lat", "fuse_fcsel", "fcmp d0, d1; fcsel d0, d0, d1, lo", "fuse"), ("lat", "fuse_fsign", "fadd d0, d0, d1; fneg d0, d0", "fuse")]


def table():
    """Measure TABLE on this machine -> {"chip", "width", "lat", "missing"}."""
    out = {"chip": chip(), "width": {}, "lat": {}, "missing": []}
    for kind, key, text, what in TABLE:
        try:
            if what == "pair":
                r = pair(*text.split(" | "), rounds=60)
                if r["source"] != "cycle counter":
                    raise ValueError
                out[kind][key] = int(r["share"] >= .8)
                print("  %-5s %-8s %-30s %s" % (kind, key, text, out[kind][key]), flush=True)
                continue
            slots = what in ("wide", "twin", "cost")
            r = measure(text, lat=what not in ("tput", "raw") and not slots, tput=what == "tput" or slots, raw=isinstance(what, str) and what != "tput" and not slots)
            c = r.get("cycles_per_block")
            v = 1 / r["rtput"] if what == "tput" else c if what == "raw" else c / 2 if what == "half" else c - out["lat"]["fmov_xd"] if what == "less" else 0 if slots \
                else max(0, c - out["lat"][what] - out["lat"]["neon"]) if what in ("fadd", "fmul") else c < 3.6 if what == "fuse" \
                else r["latency"][what]["cycles"]
            if key == "issue":
                v = 1 / v
            if what == "wide":
                v = max(1, round(r["rtput"] * out["width"]["fdiv"]))
            elif what == "twin":
                v = int(r["rtput"] * out["width"]["int"] > 1.6)
            elif what == "cost":
                v = max(1, round(r["rtput"]))
            if r["source"] != "cycle counter" or r["noise"] > 1.25:
                raise ValueError
            out[kind][key] = round(v) if abs(v - round(v)) < 0.08 * v else round(v, 2)
        except (SystemExit, KeyError, IndexError, ValueError, ZeroDivisionError):
            out["missing"].append(key)
        print("  %-5s %-8s %-30s %s" % (kind, key, text, out[kind].get(key, "not measured")), flush=True)
    return out


def chip():
    from .cmd_probe import cpu_name, os_name
    return "%s, %s" % (cpu_name(), os_name())


def main(argv):
    p = argparse.ArgumentParser(prog="mc insn", description=HELP, epilog=DOC, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--table", action="store_true", help="arm64: measure the widths and latencies `mc floor` needs and keep them for this machine (20 s)")
    p.add_argument("asm", nargs="*", help="one instruction, or several separated by ';'")
    p.add_argument("--lat", action="store_true", help="latency only")
    p.add_argument("--tput", action="store_true", help="throughput only")
    p.add_argument("--ecore", action="store_true", help="macOS: measure on the efficiency cores")
    p.add_argument("--each", action="store_true", help="each argument is an instruction of its own: one line per choice, to compare them")
    p.add_argument("--pair", action="store_true", help="two instructions: do they wait for the same unit? Each alone, then turn by turn")
    p.add_argument("--raw", action="store_true", help="run the text as typed, report cycles per copy")
    p.add_argument("--setup", default="", help="asm run once before the loop; it sets the registers you named")
    p.add_argument("--ws", default="32K", help="working set of the pointer chase (32K, 4M, 64M)")
    p.add_argument("--rounds", type=int, default=120)
    p.add_argument("--keep", metavar="FILE", help="write the generated loops here")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    if a.table:
        if host()["arch"] != "arm64":
            die("--table is for arm64")
        if a.ecore:
            os.environ["MC_ECORE"] = "1"
        t = table()
        if len(t["missing"]) > 6:
            die("%d numbers missing: the machine is too busy, or has no cycle counter. Nothing kept" % len(t["missing"]), 1)
        with open(os.path.join(cache_dir(), "chip-e.json" if a.ecore else "chip.json"), "w") as f:
            json.dump(t, f)
        print("kept for this machine: `mc floor --chip %s" % ("here-e`, used by `mc race --ecore`" if a.ecore else
                                                              "here`, the default where mc has no measured table"))
        return 0
    if a.pair:
        if len(a.asm) != 2:
            die("--pair takes two instructions, each in quotes: mc insn --pair \"fmov d0, x1\" \"ldr x0, [x1]\"")
        if a.ecore:
            os.environ["MC_ECORE"] = "1"
        r = pair(a.asm[0], a.asm[1], a.setup, a.rounds, a.keep)
        r["chip"] = chip()
        if a.json:
            print(json.dumps(r))
        else:
            c = r["cycles"]
            print("%s  alone %.2f, %s  alone %.2f, one of each %.2f cycles\n  %s" % (r["a"], c["a"], r["b"], c["b"], c["together"], r["verdict"] if r["ok"] else "UNIT CHECK FAILED"))
        return 0 if r["ok"] else 1
    if a.each:
        if a.ecore:
            os.environ["MC_ECORE"] = "1"
        bad, w = 0, max([len(x) for x in a.asm] or [1])
        for x in a.asm:
            try:
                r = measure(x, a.setup, True, True, a.raw, size(a.ws), a.rounds)
            except SystemExit:                          # it said why; the others still count
                bad = True
                continue
            bad |= not r["ok"]
            lat = sorted({l["cycles"] for l in r.get("latency") or []})
            print("%-*s  %s%s" % (w, x, "%.2f cycles per block" % r["cycles_per_block"] if "cycles_per_block" in r else "latency %s%s   1 per %.2f cycles" % (
                " to ".join("%g" % v for v in (lat[:1] + lat[-1:] if len(lat) > 1 else lat)) or "none", " there and back" if any(l["round_trip"] for l in r.get("latency") or []) else "", r["rtput"]), "" if r["ok"] else "   UNIT CHECK FAILED"), flush=True)
        return int(bad or not a.asm)
    if not a.asm:
        die("give an instruction, e.g. mc insn \"fmadd d0, d1, d2, d3\", or --table")
    both = a.lat == a.tput
    if a.ecore:
        os.environ["MC_ECORE"] = "1"
    r = measure(split_asm(a.asm), a.setup, a.lat or both, a.tput or both, a.raw, size(a.ws), a.rounds, a.keep)
    r["chip"] = chip()
    print(json.dumps(r)) if a.json else show(r, r["chip"])
    return 0 if r["ok"] else 1
