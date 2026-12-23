"""mc step: run hand-written arm64 code one instruction at a time and print what each one changed.

Mechanism: the code runs in place in a child process. A signal handler puts one `brk` after the
current instruction, returns into it, and gets the full register file back in SIGTRAP. Branches are
decoded and followed by the handler, so one trap point is always enough. No debugger rights needed."""
import argparse
import hashlib
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile

from . import common
from .common import cache_dir, die, host, need_tool, norm_arch, sh

HELP = "run code one instruction at a time, show the registers, flags and memory each one changed"

SYNTAX = """examples:
  mc step -e "mov x0, #5; lsl x0, x0, #3"
  mc step core.words --sym core_fits --set x0=@b,x1=0x660,w2=3,w3=0 --buf b=u16:0xe007x32,0xffffx4
  mc step f.s --set v0.4s=1.5,2,3,4,d1=0.5 --until loop

--set  xN wN = number, label, @buf, @buf+8 | sN dN = float | qN = 32 hex digits (memory order)
       vN.<arr> = lane,lane,... | nzcv=0110 | unset registers hold a marker, printed as ?x5
--buf  NAME=hex | u8: i16: u16: i32: u32: u64: f32: f64: v,v,... (0xe007x32 = 32 times) | zero:N | str:text | file:PATH
       each buffer ends flush against a guard page: reading one byte too far faults
output: step, label or offset, instruction, changes. @b+8 = address in buffer b, sp0 = sp at entry.
exit 0 finished or reached --until | 1 fault, --max hit, wrong word, broken ABI | 2 usage"""

TRACER = r'''
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#ifdef __APPLE__
#include <sys/ucontext.h>
#include <libkern/OSCacheControl.h>
#include <pthread.h>
#endif
typedef uint8_t u8; typedef uint32_t u32; typedef uint64_t u64;
enum { END_RET = 1, END_FELL, END_UNTIL, END_MAX, END_FAULT, END_OUTSIDE, END_DATA, END_TIME, END_SME };
#define STACK 65536
#define ABOVE 1024
typedef struct { u64 x[32]; u32 nzcv; u8 v[32][16]; } State;
typedef struct { u8 *p, *old; u32 n; } Region;
static struct { u32 magic, codelen, pad, entry, max, nstop, ndata, nbuf, nfix, timeout; } H;
static u8 *code; static u32 *stops, *data_; static Region *R; static int nR, out;
static State S, N; static u32 cur, steps, ngroup; static int started;
static u32 pat_at[16], pat_old[16]; static int npat;
static u8 obuf[1 << 16]; static u32 on;
static void flush(void) { u32 d = 0; while (d < on) { ssize_t k = write(out, obuf + d, on - d); if (k <= 0) _exit(99); d += k; } on = 0; }
static void put(const void *p, u32 n) {
  while (n) { if (on == sizeof obuf) flush(); u32 k = sizeof obuf - on < n ? sizeof obuf - on : n;
    memcpy(obuf + on, p, k); on += k; p = (const u8 *)p + k; n -= k; } }
static void put4(u32 v) { put(&v, 4); }
static void finish(u32 why, u64 pc, u64 far, u32 sig) { put4(2); put4(why); put4(sig); put(&pc, 8); put(&far, 8); flush(); _exit(0); }

#ifdef __APPLE__
static void rd(ucontext_t *u, State *s) { __typeof__(u->uc_mcontext) m = u->uc_mcontext;
  memcpy(s->x, m->__ss.__x, 29 * 8); s->x[29] = m->__ss.__fp; s->x[30] = m->__ss.__lr; s->x[31] = m->__ss.__sp;
  s->nzcv = m->__ss.__cpsr >> 28; memcpy(s->v, m->__ns.__v, 512); }
static void wr(ucontext_t *u, State *s, u64 pc) { __typeof__(u->uc_mcontext) m = u->uc_mcontext;
  u64 x18 = m->__ss.__x[18]; memcpy(m->__ss.__x, s->x, 29 * 8); if (!started) m->__ss.__x[18] = s->x[18] = x18;
  m->__ss.__fp = s->x[29]; m->__ss.__lr = s->x[30]; m->__ss.__sp = s->x[31]; m->__ss.__pc = pc;
  m->__ss.__cpsr = (m->__ss.__cpsr & 0x0fffffff) | s->nzcv << 28; if (!started) memcpy(m->__ns.__v, s->v, 512); }
static u64 getpc(ucontext_t *u) { return u->uc_mcontext->__ss.__pc; }
static void poke(u32 off, u32 w) { pthread_jit_write_protect_np(0); memcpy(code + off, &w, 4); pthread_jit_write_protect_np(1);
  sys_icache_invalidate(code + off, 4); }
#else
#include <ucontext.h>
#include <asm/sigcontext.h>
static struct fpsimd_context *fp(ucontext_t *u) { u8 *p = (u8 *)u->uc_mcontext.__reserved;
  for (;;) { struct _aarch64_ctx *c = (void *)p; if (c->magic == FPSIMD_MAGIC) return (void *)c; if (!c->magic) _exit(98); p += c->size; } }
static void rd(ucontext_t *u, State *s) { memcpy(s->x, u->uc_mcontext.regs, 31 * 8); s->x[31] = u->uc_mcontext.sp;
  s->nzcv = u->uc_mcontext.pstate >> 28 & 15; memcpy(s->v, fp(u)->vregs, 512); }
static void wr(ucontext_t *u, State *s, u64 pc) { memcpy(u->uc_mcontext.regs, s->x, 31 * 8); u->uc_mcontext.sp = s->x[31];
  u->uc_mcontext.pc = pc; u->uc_mcontext.pstate = (u->uc_mcontext.pstate & ~0xf0000000ull) | (u64)s->nzcv << 28;
  if (!started) memcpy(fp(u)->vregs, s->v, 512); }
static u64 getpc(ucontext_t *u) { return u->uc_mcontext.pc; }
static void poke(u32 off, u32 w) { memcpy(code + off, &w, 4); __builtin___clear_cache((char *)code + off, (char *)code + off + 4); }
#endif

static u32 word(u32 off) { u32 w; memcpy(&w, code + off, 4); return w; }
static void patch(u32 off) { for (int i = 0; i < npat; i++) if (pat_at[i] == off) return;
  pat_at[npat] = off; pat_old[npat++] = word(off); poke(off, 0xd4200000 | 0x5157 << 5); }
static int64_t sx(u64 v, int b) { return (int64_t)(v << (64 - b)) >> (64 - b); }

/* S = state before, N = after the instruction(s) at cur */
static void record(u32 n, u32 next) {
  u32 xm = 0, vm = 0, nm = 0; u32 span[64][3];
  for (int i = 0; i < 32; i++) { if (S.x[i] != N.x[i]) xm |= 1u << i; if (memcmp(S.v[i], N.v[i], 16)) vm |= 1u << i; }
  for (int r = 0; r < nR; r++) { if (!memcmp(R[r].p, R[r].old, R[r].n)) continue;
    for (u32 i = 0; i < R[r].n; ) { if (R[r].p[i] == R[r].old[i]) { i++; continue; }
      u32 e = i + 1, last = i; while (e < R[r].n && (nm == 63 || e - last < 8)) { if (R[r].p[e] != R[r].old[e]) last = e; e++; }
      span[nm][0] = r; span[nm][1] = i; span[nm++][2] = last + 1 - i; i = e; } }
  put4(1); put4(cur); put4(n); put4(next); put4(N.nzcv); put4(xm); put4(vm); put4(nm);
  for (int i = 0; i < 32; i++) if (xm >> i & 1) put(&N.x[i], 8);
  for (int i = 0; i < 32; i++) if (vm >> i & 1) put(N.v[i], 16);
  for (u32 k = 0; k < nm; k++) { Region *q = &R[span[k][0]]; put(span[k], 12); put(q->p + span[k][1], span[k][2]);
    memcpy(q->old + span[k][1], q->p + span[k][1], span[k][2]); }
  S = N; steps++; }

static int cond(u32 c, u32 f) { int n = f >> 3 & 1, z = f >> 2 & 1, cf = f >> 1 & 1, v = f & 1, r;
  switch (c >> 1) { case 0: r = z; break; case 1: r = cf; break; case 2: r = n; break; case 3: r = v; break;
    case 4: r = cf && !z; break; case 5: r = n == v; break; case 6: r = n == v && !z; break; default: return 1; }
  return r ^ (c & 1); }

/* 1 = branch, *t = target if taken, *k = taken */
static int branch(u32 w, u64 pc, u64 *t, int *k) {
  u64 rt = (w & 31) == 31 ? 0 : S.x[w & 31]; *k = 1;
  if ((w & 0x7c000000) == 0x14000000) { *t = pc + sx(w & 0x3ffffff, 26) * 4; if (w >> 31) N.x[30] = pc + 4; return 1; }
  if ((w & 0xff000000) == 0x54000000) { *t = pc + sx(w >> 5 & 0x7ffff, 19) * 4; *k = cond(w & 15, S.nzcv); return 1; }
  if ((w & 0x7e000000) == 0x34000000) { if (!(w >> 31)) rt = (u32)rt; *t = pc + sx(w >> 5 & 0x7ffff, 19) * 4;
    *k = (rt != 0) == (w >> 24 & 1); return 1; }
  if ((w & 0x7e000000) == 0x36000000) { u32 b = (w >> 31) << 5 | (w >> 19 & 31); *t = pc + sx(w >> 5 & 0x3fff, 14) * 4;
    *k = (rt >> b & 1) == (w >> 24 & 1); return 1; }
  if ((w & 0xfe9ff000) == 0xd61f0000 && (w >> 21 & 3) != 3) { u32 n = w >> 5 & 31;
    if (w & 0x800) { if ((w >> 21 & 3) == 2) n = 30; *t = S.x[n] & 0x7fffffffffffull; } else *t = n == 31 ? 0 : S.x[n];
    if ((w >> 21 & 3) == 1) N.x[30] = pc + 4; return 1; }
  return 0; }
static int excl(u32 w, int load) { return (w & 0x3fc00000) == (load ? 0x08400000 : 0x08000000) && !((w >> 21 & 1) && !(w >> 31)); }

static void advance(ucontext_t *u) {
  for (;;) {
    u64 pc = (u64)code + cur;
    if (cur == H.codelen + 4) finish(END_RET, pc, 0, 0);
    if (cur == H.codelen) finish(END_FELL, pc, 0, 0);
    if (steps) for (u32 i = 0; i < H.nstop; i++) if (stops[i] == cur) finish(END_UNTIL, pc, 0, 0);
    for (u32 i = 0; i < H.ndata; i++) if (cur >= data_[2 * i] && cur < data_[2 * i + 1]) finish(END_DATA, pc, 0, 0);
    if (steps >= H.max) finish(END_MAX, pc, 0, 0);
    u32 w = word(cur); u64 t; int k; N = S;
    if (branch(w, pc, &t, &k)) {
      u64 next = k ? t : pc + 4, off = next - (u64)code;
      if (off > H.codelen + 4 || off & 3) { record(1, 0xffffffff); finish(END_OUTSIDE, next, 0, 0); }
      record(1, off); cur = off; continue; }
    if ((w & 0xfffff9ff) == 0xd503417f) finish(END_SME, pc, 0, 0);
    npat = 0; ngroup = 1;
    /* a trap between ldxr and stxr clears the monitor, so that pair must run as one unit */
    if (excl(w, 1)) for (u32 i = 1; i <= 16 && cur + 4 * i < H.codelen; i++) { u32 a = cur + 4 * i, y = word(a);
        if (excl(y, 0)) { ngroup = i + 1; break; }
        if (excl(y, 1) || (y & 0x7c000000) == 0x14000000 || (y & 0xfe000000) == 0xd6000000) break; }
    for (u32 i = 1; i + 1 < ngroup; i++) { State keep = N; u32 a = cur + 4 * i;
      if (branch(word(a), (u64)code + a, &t, &k)) { u64 o = t - (u64)code;
        if (o <= H.codelen && (o <= cur || o >= cur + 4 * ngroup) && npat < 15) patch(o); } N = keep; }
    patch(cur + 4 * ngroup);
    if ((w & 0xffe0001f) == 0xd4000001) { put4(3); put4(cur); flush(); }
    wr(u, &S, pc); started = 1; return;
  } }

static void on_sig(int sig, siginfo_t *si, void *ctx) {
  ucontext_t *u = ctx; int e = errno;
  static u32 seen = ~0u;
  if (sig == SIGALRM && (!started || seen != steps)) { seen = steps; alarm(H.timeout); return; }
  if (!started) { advance(u); return; }
  u64 pc = getpc(u); u32 off = pc - (u64)code; int hit = 0;
  for (int i = npat - 1; i >= 0; i--) { poke(pat_at[i], pat_old[i]); hit |= pat_at[i] == off; }
  rd(u, &N);
  if (sig == SIGTRAP && hit) { record(ngroup, off); cur = off; advance(u); errno = e; return; }
  finish(sig == SIGALRM ? END_TIME : END_FAULT, pc, (u64)si->si_addr, sig); }

static void *need(void *p) { if (p == MAP_FAILED || !p) { perror("tracer"); _exit(97); } return p; }
static u8 *guarded(size_t n, size_t pg) { size_t m = (n + pg - 1) / pg * pg; if (!m) m = pg;
  u8 *p = need(mmap(0, m + 2 * pg, PROT_NONE, MAP_PRIVATE | MAP_ANON, -1, 0));
  if (mprotect(p + pg, m, PROT_READ | PROT_WRITE)) need(0); return p + pg + m - n; }

int main(int c, char **a) {
  int f = open(a[1], O_RDONLY); struct stat st; if (c < 3 || f < 0 || fstat(f, &st)) need(0);
  u8 *in = need(malloc(st.st_size)), *p = in; if (read(f, in, st.st_size) != st.st_size) need(0); close(f);
  out = open(a[2], O_WRONLY | O_CREAT | O_TRUNC, 0600); if (out < 0) need(0);
  size_t pg = sysconf(_SC_PAGESIZE);
  memcpy(&H, p, sizeof H); p += sizeof H; if (H.magic != 0x5354504d) _exit(96);
  memcpy(S.x, p, 256); p += 256; memcpy(&S.nzcv, p, 4); p += 4; memcpy(S.v, p, 512); p += 512;
  stops = need(malloc(4 * H.nstop + 4)); memcpy(stops, p, 4 * H.nstop); p += 4 * H.nstop;
  data_ = need(malloc(8 * H.ndata + 8)); memcpy(data_, p, 8 * H.ndata); p += 8 * H.ndata;
  nR = H.nbuf + 1; R = need(calloc(nR, sizeof *R)); u8 *stk = guarded(STACK + ABOVE, pg); memset(stk, 0xa5, STACK + ABOVE);
  R[0] = (Region){stk, 0, STACK + ABOVE};
  for (u32 i = 0; i < H.nbuf; i++) { u32 n; memcpy(&n, p, 4); p += 4; R[i + 1] = (Region){guarded(n, pg), 0, n}; memcpy(R[i + 1].p, p, n); p += n; }
  for (int i = 0; i < nR; i++) { R[i].old = need(malloc(R[i].n + 1)); memcpy(R[i].old, R[i].p, R[i].n); }
  u8 *fix = p; p += 16 * H.nfix; size_t cm = (H.pad + H.codelen + 8 + pg - 1) / pg * pg;
#ifdef __APPLE__
  code = (u8 *)need(mmap(0, cm, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANON | MAP_JIT, -1, 0)) + H.pad;
  pthread_jit_write_protect_np(0); memcpy(code, p, H.codelen); pthread_jit_write_protect_np(1); sys_icache_invalidate(code, H.codelen);
#else
  code = (u8 *)need(mmap(0, cm, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0)) + H.pad;
  memcpy(code, p, H.codelen); __builtin___clear_cache((char *)code, (char *)code + H.codelen);
#endif
  S.x[31] = (u64)stk + STACK; S.x[30] = (u64)code + H.codelen + 4;
  for (u32 i = 0; i < H.nfix; i++) { u32 r; int k; int64_t add; memcpy(&r, fix + 16 * i, 4); memcpy(&k, fix + 16 * i + 4, 4); memcpy(&add, fix + 16 * i + 8, 8);
    S.x[r] = (k < 0 ? (u64)code : (u64)R[k].p) + add; }
  u64 b = (u64)code; put(&b, 8); for (int i = 0; i < nR; i++) { b = (u64)R[i].p; put(&b, 8); }
  stack_t ss; memset(&ss, 0, sizeof ss); ss.ss_size = 1 << 18; ss.ss_sp = need(malloc(ss.ss_size)); sigaltstack(&ss, 0);
  struct sigaction sa; memset(&sa, 0, sizeof sa); sa.sa_sigaction = on_sig; sa.sa_flags = SA_SIGINFO | SA_ONSTACK; sigfillset(&sa.sa_mask);
  int sg[] = {SIGTRAP, SIGSEGV, SIGBUS, SIGILL, SIGFPE, SIGALRM, SIGSYS}; for (int i = 0; i < 7; i++) sigaction(sg[i], &sa, 0);
  cur = H.entry; alarm(H.timeout); __asm__ volatile("brk #0x5156"); _exit(95); }
'''
END_RET, END_FELL, END_UNTIL, END_MAX, END_FAULT, END_OUTSIDE, END_DATA, END_TIME, END_SME = range(1, 10)
STACK, ABOVE = 65536, 1024
M64, M32 = (1 << 64) - 1, (1 << 32) - 1
ESIZE = {"b": 1, "h": 2, "s": 4, "d": 8, "q": 16}
BTYPE = {"u8": "B", "i8": "b", "u16": "H", "i16": "h", "u32": "I", "i32": "i", "u64": "Q", "i64": "q", "f16": "e", "f32": "f", "f64": "d"}
VPOISON = b"\xbd\xba" * 8


def poison(i):
    return 0xbad10000bad10000 | i << 40 | i << 8


# ------------------------------------------------------------------ input
def tracer():
    h = host()
    path = os.path.join(cache_dir(), "step-%s-%s-%s" % (h["os"], h["arch"], hashlib.sha256(TRACER.encode()).hexdigest()[:12]))
    if not os.path.exists(path):
        tmp = "%s.%d" % (path, os.getpid())
        r = sh([need_tool("clang", "gcc", "cc"), "-O2", "-x", "c", "-", "-o", tmp], input=TRACER)
        if r.returncode:
            die("cannot build the tracer: %s" % r.stderr.strip())
        os.replace(tmp, path)
    return path


def load_words(path):
    from . import cmd_words
    with open(path, encoding="utf-8", errors="replace") as f:
        m = re.search(r"(?m)^\s*\.arch\s+(\S+)", f.read())
    if m and norm_arch(m.group(1)) != "arm64":
        refuse(norm_arch(m.group(1)))
    r = cmd_words.load(path, None, None)
    if r["arch"] != "arm64":
        refuse(r["arch"])
    warn, bad = cmd_words.failures(r, path)
    if r["errors"]:
        print("\n".join(warn))
        die("fix the listing first, its addresses are not reliable")
    base, text, data = r["base"], {}, []
    for it in r["items"]:
        o = it.addr - base
        if it.kind == "insn":
            text[o] = (it.wtext, re.sub(r"\s+", " ", it.intent) if it.status != "bad" and it.intent else it.wtext)
        elif it.size:
            data.append((o, o + it.size))
    syms = {k: v - base for k, v in r["syms"].items() if k in cmd_words.LABELS}
    return r["code"], base, syms, text, data, (warn if bad else [])


def relocate(o):
    """Resolve references that stay inside the text section."""
    code, add = bytearray(o["text"]), {}
    for off, sym in o["relocs"]:
        m = re.fullmatch(r"section (\d+)", sym)
        w = struct.unpack_from("<I", code, off)[0]
        if m:
            add[off] = int(m.group(1))
            continue
        if sym not in o["syms"]:
            die("offset 0x%x needs %s, which is not in this file. mc step runs code without a linker: step the routine "
                "that does the work, or put the data in the same file" % (off, sym))
        t = o["syms"][sym] + add.get(off, 0)
        if w & 0x7c000000 == 0x14000000:
            w = w & 0xfc000000 | (t - off) // 4 & 0x3ffffff
        elif w & 0x9f000000 == 0x90000000:
            d = (t >> 12) - (off >> 12)
            w = w & 0x9f00001f | (d & 3) << 29 | (d >> 2 & 0x7ffff) << 5
        elif w & 0x7f800000 == 0x11000000:
            w = w & ~(0xfff << 10) | (t & 0xfff) << 10
        elif w & 0x3b000000 == 0x39000000:
            s = 4 if w & 0x04800000 == 0x04800000 and not w >> 30 else w >> 30
            w = w & ~(0xfff << 10) | ((t & 0xfff) >> s) << 10
        else:
            die("offset 0x%x: cannot resolve the reference to %s without a linker" % (off, sym))
        struct.pack_into("<I", code, off, w)
    return bytes(code)


def load_asm(src, what):
    # one flat image: constants from other sections land behind the code, read-only
    src = re.sub(r"(?m)^\s*\.(data|const|cstring|rodata|section\b.*)\s*$", "    .text\n    .p2align 4", src)
    o = common.read_object(common.assemble_object(src, "arm64", what=what))
    return relocate(o), 0, {k: v for k, v in o["syms"].items() if not re.match(r"ltmp\d+$", k)}


def load(a):
    if a.expr is not None:
        code, base, syms = load_asm(a.expr.replace(";", "\n"), "-e text")
    else:
        try:
            raw = sys.stdin.buffer.read() if a.file == "-" else open(a.file, "rb").read()
        except OSError as e:
            die("cannot read %s: %s" % (a.file, e.strerror))
        ext = os.path.splitext(a.file)[1].lower()
        if ext == ".bin" or b"\0" in raw:
            if raw[:4] in (b"\xcf\xfa\xed\xfe", b"\x7fELF", b"\xca\xfe\xba\xbe"):
                die("%s is an executable or object. Give the .words or .s source, or raw code bytes" % a.file)
            code, base, syms = raw, 0, {}
        else:
            src = raw.decode("utf-8", "replace")
            wordy = re.search(r"(?m)^\s*(?:[\w.$]+:\s*)?(?:0x)?[0-9a-fA-F]{8}\s*(;|$)", src)
            if ext not in (".s", ".asm") and (wordy or ext in (".words", ".mcl")):
                if a.file != "-":
                    return load_words(a.file)
                with tempfile.NamedTemporaryFile("w", suffix=".words") as f:
                    f.write(src)
                    f.flush()
                    got = load_words(f.name)
                    return got[:5] + ([w.replace(f.name, "-") for w in got[5]],)
            code, base, syms = load_asm(src, a.file)
    code = code[:len(code) & ~3]
    names = {}
    for k, v in syms.items():
        names.setdefault(v, k)
    text = {}
    for o, _b, t in common.disassemble(code, "arm64"):
        m = re.match(r"(b|bl|b\.\w+|cbn?z|tbn?z|adr|adrp|ldr|ldrsw)\b(.*?)(?:#)?(0x[0-9a-f]+)$", t)
        text[o] = (t, "%s%s%s" % (m.group(1), m.group(2), where(int(m.group(3), 16), names)) if m and "[" not in t else t)
    return code, base, syms, text, [], []


def where(o, names):
    """Code offset -> label, label+0x8 or +0x8."""
    below = [k for k in names if k <= o]
    if not below:
        return "+0x%x" % o
    k = max(below)
    return names[k] + ("+0x%x" % (o - k) if o > k else "")


def refuse(arch):
    die("mc step runs arm64 code only, this is %s. Use `mc race` for x86-64 correctness, or gdb/lldb to step it" % arch)


def number(s, what):
    try:
        return int(s, 0)
    except ValueError:
        die("%s: %r is not a number" % (what, s))


def lanes(vals, t, what):
    out = b""
    for v in vals:
        m = re.match(r"(.*[^0-]|.*\d0)[x*](\d+)$", v.strip())       # 0xe007x32 = 32 times 0xe007
        v, rep = m.groups() if m else (v.strip(), "")
        try:
            x = float(v) if t in "efd" else int(v, 0)
            out += struct.pack("<" + (t.lower() if x < 0 else t), x) * (number(rep, what) if rep else 1)
        except (ValueError, struct.error, OverflowError):
            die("%s: %r does not fit the element type" % (what, v))
    return out


def parse_buf(spec):
    m = re.match(r"([A-Za-z_]\w*)=(.*)$", spec, re.S)
    if not m:
        die("--buf wants NAME=hex, NAME=u16:1,2,3 or NAME=zero:64, got %r" % spec)
    name, v = m.groups()
    kind, sep, rest = v.partition(":")
    what = "--buf " + name
    if not sep:
        h = re.sub(r"0x|[\s,_]", "", v)
        if len(h) % 2 or not re.fullmatch(r"[0-9a-fA-F]+", h):
            die("%s: %r is not hex. For typed data write %s=u16:1,2,3" % (what, v, name))
        b = bytes.fromhex(h)
    elif kind == "zero":
        b = bytes(max(0, number(rest, what)))
    elif kind == "str":
        b = rest.encode()
    elif kind == "file":
        try:
            b = open(rest, "rb").read()
        except OSError as e:
            die("%s: cannot read %s: %s" % (what, rest, e.strerror))
    elif kind in BTYPE:
        b = lanes(rest.split(","), BTYPE[kind], what)
    else:
        die("%s: unknown type %r. Use %s, zero, str, file" % (what, kind, " ".join(BTYPE)))
    if len(b) > 1 << 24:
        die("%s is over 16 MiB, use a smaller buffer" % what)
    return name, b


def parse_set(specs, bufs, syms):
    x, v, fix, nz, given = [poison(i) for i in range(31)] + [0], [VPOISON] * 32, [], 0, set()
    for spec in specs:
        for part in re.split(r",(?=\s*(?:[xwvqdsh]\d+|lr|fp|sp|nzcv)(?:\.\w+)?\s*=)", spec):
            m = re.match(r"\s*([a-z]+)(\d*)(?:\.(\d*)([bhsd]))?\s*=\s*(.+?)\s*$", part)
            k, n = (m.group(1), m.group(2)) if m else ("", "")
            k, n = {"lr": ("x", "30"), "fp": ("x", "29")}.get(k, (k, n))
            if k == "nzcv" and re.fullmatch("[01]{4}", m.group(5)):
                nz = int(m.group(5), 2)
                continue
            if not m or k not in tuple("xwvqdsh") or not n or int(n) > (30 if k in "xw" else 31):
                die("--set cannot read %r. Use x0=5, x1=@buf, w2=-3, d0=1.5, v0.4s=1,2,3,4, nzcv=0110 (sp is the tool's own stack)" % part)
            n, val = int(n), m.group(5)
            given.add(("x" if k in "xw" else "v") + str(n))
            if k in "xw":
                fix = [f for f in fix if f[0] != n]
                p = re.fullmatch(r"(@?)([A-Za-z_.$][\w.$]*)\s*([+-]\s*\w+)?", val)
                if p:
                    add = number(re.sub(r"\s", "", p.group(3)), "--set") if p.group(3) else 0
                    nm = p.group(2)
                    if p.group(1) and nm in bufs:
                        fix.append((n, bufs.index(nm) + 1, add))
                    elif not p.group(1) and (nm in syms or "_" + nm in syms):
                        fix.append((n, -1, syms.get(nm, syms.get("_" + nm)) + add))
                    else:
                        die("--set %s: no %s %r. Known: %s" % (part, "buffer" if p.group(1) else "label", nm,
                                                                " ".join("@" + b for b in bufs) + " " + " ".join(syms) or "none"))
                else:
                    i = number(val, "--set " + part)
                    if not -(1 << (63 if k == "x" else 31)) <= i < 1 << (64 if k == "x" else 32):
                        die("--set %s: does not fit %s%d" % (part, k, n))
                    x[n] = i & (M64 if k == "x" else M32)
            elif m.group(4):
                vals = val.split(",")
                fl = m.group(4) in "hsd" and any(re.search(r"\.|nan|inf|\de", q.lower()) and "0x" not in q for q in vals)
                v[n] = lanes(vals, {"b": "B", "h": "e" if fl else "H", "s": "f" if fl else "I",
                                    "d": "d" if fl else "Q"}[m.group(4)], "--set " + part).ljust(16, b"\0")[:16]
            elif k in "dsh":
                v[n] = lanes([val], {"d": "d", "s": "f", "h": "e"}[k], "--set " + part).ljust(16, b"\0")
            else:
                h = re.sub(r"0x|_", "", val)
                if not re.fullmatch(r"[0-9a-fA-F]{32}", h):
                    die("--set %s: give 32 hex digits in memory order, or v%d.4s=1,2,3,4" % (part, n))
                v[n] = bytes.fromhex(h)
    return x, v, fix, nz, given


# ---------------------------------------------------------- static decode
class Insn:
    """What one instruction reads, writes and addresses, taken from its disassembly."""
    def __init__(self, text, shown):
        self.shown = shown
        t = self.text = text.lower()
        self.mn, _, ops = t.partition(" ")
        mn = self.mn
        self.atomic = bool(re.match(r"(swp|cas|ld(add|clr|set|eor|[su]m(ax|in)))", mn))
        self.store = mn.startswith("st") or self.atomic
        self.load = mn.startswith("ld") or self.atomic
        self.regs = re.findall(r"\b([xwvqdshb])(\d+)\b(?:\.(\d*)([bhsd]))?", ops)
        sinks = re.match(r"(cmp|cmn|tst|ccmp|ccmn|fcmpe?|fccmpe?|cbn?z|tbn?z|br|blr|ret|b|bl|prfm|msr|svc|brk|dc|ic)\b", mn)
        head = re.match(r"\{[^}]*\}", ops)
        nd = len(re.findall(r"v\d+", head.group(0))) if head else 2 if re.match(r"ld(n|x|ax)?p", mn) else 1
        if head and "-" in head.group(0):
            a, b = (int(q) for q in re.findall(r"v(\d+)", head.group(0))[:2])
            nd = (b - a) % 32 + 1
            self.regs = [("v", str((a + i) % 32)) + self.regs[0][2:] for i in range(nd)] + self.regs[2:]
        self.head = nd
        if sinks or (self.store and not self.atomic):
            nd = 1 if re.match(r"stl?xp?", mn) else 0
        if self.atomic:
            nd = 0
        if re.match(r"(xzr|wzr|sp)\b", ops):
            nd = 0
        key = lambda r: ("x" if r[0] in "xw" else "v") + r[1]
        self.dst = [key(r) for r in self.regs[:nd]]
        self.src = [key(r) for r in self.regs[nd:]]
        m = self.mem = re.search(r"\[(x\d+|sp)(?:, (?:#?(-?(?:0x)?[0-9a-f]+)\b|([xw]\d+)(?:, (lsl|sxtw|uxtw|sxtx)(?: #(?:0x)?(\d+))?)?))?\]", ops)
        self.size = 0
        if m and (self.load or self.store):
            first = self.regs[1 if re.match(r"stl?x", mn) else 0] if self.regs else ("x", "0", "", "")
            if head:
                e = ESIZE[first[3] or "d"]
                lane = re.match(r"\{[^}]*\}\[", ops) or re.match(r"ld\dr$", mn)
                self.size = self.head * e * (1 if lane else int(first[2] or 1))
            else:
                if re.match(r"(x|w)zr", ops):
                    first = (ops[0], "", "", "")
                e = 1 if mn.endswith("b") and mn != "b" else 2 if mn.endswith("h") else 4 if mn.endswith("sw") else \
                    {"x": 8, "w": 4}.get(first[0]) or ESIZE.get(first[0], 8)
                self.size = e * (2 if re.match(r"(ld|st)(n|x|ax|lx)?p", mn) else 1)

    def ea(self, x):
        m = self.mem
        if not m or not (self.load or self.store):
            return None
        a = x[31 if m.group(1) == "sp" else int(m.group(1)[1:])]
        if m.group(2):
            a += int(m.group(2), 0)
        elif m.group(3):
            i = x[int(m.group(3)[1:])]
            if m.group(3)[0] == "w":
                i &= M32
                if m.group(4) == "sxtw" and i >> 31:
                    i -= 1 << 32
            a += i << int(m.group(5) or 0)
        return a & M64

    def addr_regs(self):
        return [r for r in (self.mem.group(1), self.mem.group(3)) if r] if self.mem else []


INTY = re.compile(r"fcm(eq|g[et]|l[et])|fac|fcvt[a-z]*[su]$|fcvt[zamnp]")


def floaty(mn):
    return bool(re.match(r"f|[su]cvtf|bf(ml|dot|cvt)", mn)) and not INTY.match(mn)


# ------------------------------------------------------------------ trace
class Step:
    __slots__ = ("i", "pc", "n", "next", "x", "v", "nz", "mem", "ea", "notes", "vset")


class Trace:
    def __init__(self, a, code, base, syms, text, data):
        self.a, self.code, self.text, self.syms = a, code, text, syms
        self.names = {}
        for k, v in sorted(syms.items(), key=lambda s: s[0].startswith(("L", ".", "ltmp"))):
            self.names.setdefault(v, k)
        self.insn, self.arrs = {}, {}
        bufs = [parse_buf(b) for b in a.buf]
        self.bnames = [n for n, _ in bufs]
        if len(set(self.bnames)) < len(bufs):
            die("two --buf share one name")
        x, v, fix, nz, self.given = parse_set(a.set, self.bnames, syms)
        stops, mx = [], a.max
        self.until_n = False
        if a.until is not None:
            if re.fullmatch(r"\d+", a.until):
                self.until_n = int(a.until) <= a.max or a.max == 200
                mx = int(a.until) if self.until_n else a.max
            else:
                stops = [self.sym(a.until)]
        entry = self.sym(a.sym) if a.sym else min(text or [0])
        self.entry = entry
        blob = struct.pack("<10I", 0x5354504d, len(code), base & 0xfff, entry, mx, len(stops), len(data), len(bufs), len(fix), 5)
        blob += struct.pack("<32QI", *(x + [nz])) + b"".join(v) + struct.pack("<%dI" % len(stops), *stops)
        blob += b"".join(struct.pack("<II", *d) for d in data)
        blob += b"".join(struct.pack("<I", len(b)) + b for _, b in bufs)
        blob += b"".join(struct.pack("<Iiq", *f) for f in fix) + code
        exe = tracer()
        with tempfile.TemporaryDirectory(prefix="mc-step-") as d:
            with open(d + "/in", "wb") as f:
                f.write(blob)
            try:
                r = subprocess.run([exe, d + "/in", d + "/out"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, timeout=60)
            except subprocess.TimeoutExpired:
                die("the tracer did not finish in 60 s. Lower --max")
            out = open(d + "/out", "rb").read() if os.path.exists(d + "/out") else b""
        self.rc, self.stdout, self.stderr = r.returncode, r.stdout, r.stderr
        if len(out) < 8 * (2 + len(bufs)):
            die("the tracer failed (exit %d): %s" % (r.returncode, r.stderr.decode("utf-8", "replace").strip()))
        ad = struct.unpack_from("<%dQ" % (2 + len(bufs)), out)
        self.cbase = ad[0]
        self.regions = [("sp0", ad[1], bytearray(b"\xa5" * (STACK + ABOVE)), STACK)] + \
                       [(n, p, bytearray(b), 0) for (n, b), p in zip(bufs, ad[2:])]
        for r_, k, add in fix:
            x[r_] = ((self.cbase if k < 0 else ad[1 + k]) + add) & M64
        x[30], x[31] = (x[30] if "x30" in self.given else self.cbase + len(code) + 4), ad[1] + STACK
        self.x0, self.v0 = list(x), list(v)
        self.parse(out, 8 * (2 + len(bufs)), x, v, nz)

    def sym(self, s):
        for k in (s, "_" + s):
            if k in self.syms:
                return self.syms[k]
        if re.fullmatch(r"\+?0x[0-9a-fA-F]+", s) and int(s, 16) in self.text:
            return int(s, 16)
        die("no label %r. Labels: %s" % (s, " ".join(self.syms) or "none, give an offset such as 0x10"))

    def ins(self, pc):
        if pc not in self.insn:
            t = self.text.get(pc) or (".inst 0x%08x" % struct.unpack_from("<I", self.code, pc)[0],) * 2
            self.insn[pc] = Insn(*t)
        return self.insn[pc]

    def region(self, a, near=0):
        for i, (_n, p, m, _z) in enumerate(self.regions):
            if p - near <= a < p + len(m) + (near and max(near, 1)):
                return i, a - p
        return None

    def parse(self, d, o, x, v, nz):
        self.steps, self.end, pending = [], None, None
        self.written, self.setby = set(self.given) | {"x30"}, {}
        while o + 4 <= len(d):
            tag = struct.unpack_from("<I", d, o)[0]
            if tag == 3:
                pending = struct.unpack_from("<I", d, o + 4)[0]
                o += 8
                continue
            if tag == 2:
                why, sig, pc, far = struct.unpack_from("<IIQQ", d, o + 4)
                self.end = {"why": why, "sig": sig, "pc": pc - self.cbase, "abs": pc, "far": far}
                break
            s = Step()
            s.pc, s.n, s.next, f, xm, vm, nm = struct.unpack_from("<7I", d, o + 4)
            o += 32
            s.i, s.x, s.v, s.mem, s.notes = len(self.steps) + 1, {}, {}, [], []
            ins = self.ins(s.pc)
            s.ea = ins.ea(x)
            s.vset = self.setby.get("v" + next((q[1] for q in ins.regs if q[0] not in "xw"), "")) if ins.store else None
            for q in dict.fromkeys(ins.src):
                if q not in self.written and not (ins.store and re.match(r"x(19|2\d)$|v([89]|1[0-5])$", q)
                                                  and q not in ins.addr_regs()):
                    if not (q == "x18" or len(set(ins.src + ins.dst)) == 1 and ins.mn in ("eor", "sub", "bic")):
                        s.notes.append("%s was never set" % q)
                        self.written.add(q)
            for i in range(32):
                if xm >> i & 1:
                    new = struct.unpack_from("<Q", d, o)[0]
                    o += 8
                    if i != 18 or "x18" in ins.dst:
                        s.x[i] = (x[i], new)
                        self.setby["x%d" % i] = s
                    x[i] = new
            for i in range(32):
                if vm >> i & 1:
                    s.v[i] = (v[i], d[o:o + 16])
                    v[i] = d[o:o + 16]
                    self.setby["v%d" % i] = s
                    o += 16
            for q in ins.dst:
                self.written.add(q)
                self.setby[q] = s
            self.written.update("x%d" % i for i in s.x)
            spans = []
            for _ in range(nm):
                r, off, n = struct.unpack_from("<3I", d, o)
                spans.append((r, off, d[o + 12:o + 12 + n]))
                o += 12 + n
            hit = self.region(s.ea, 64) if s.ea is not None else None
            if hit and ins.store and s.n == 1:
                r, off = hit
                m = self.regions[r][2]
                lo, hi = max(off, 0), min(off + ins.size, len(m))
                old = bytes(m[lo:hi])
                rest = []
                for q in spans:
                    if q[0] == r and lo <= q[1] and q[1] + len(q[2]) <= hi:
                        m[q[1]:q[1] + len(q[2])] = q[2]
                    else:
                        rest.append(q)
                if hi > lo:
                    s.mem.append((r, lo, old, bytes(m[lo:hi])))
                spans = rest
            for r, off, new in spans:       # no single address: exclusive pairs, dc zva
                m = self.regions[r][2]
                s.mem.append((r, off, bytes(m[off:off + len(new)]), new))
                m[off:off + len(new)] = new
            if hit and hit[0] and hit[1] < 0:
                s.notes.append("OUT OF BOUNDS: %s" % self.ptr(s.ea))
            s.nz = (nz, f)
            nz = f
            self.steps.append(s)
            pending = None
        self.x, self.v, self.nz, self.pending = x, v, nz, pending

    # ---- values
    def ptr(self, a):
        o = a - self.cbase
        if 0 <= o <= len(self.code) + 4:
            return "caller" if o == len(self.code) + 4 else where(o, self.names)
        h = self.region(a, 4096)
        if not h:
            return None
        n, _p, _m, z = self.regions[h[0]]
        o = h[1] - z
        return ("@" if h[0] else "") + n + ("%+d" % o if o else "")

    def xval(self, i, v, w=False):
        if v == poison(i if i < 31 else 99):
            return "?x%d" % i
        if w:
            v &= M32
            if v == poison(i if i < 31 else 99) & M32:
                return "?w%d" % i
        elif self.ptr(v):
            return self.ptr(v)
        for j in range(31):
            if v == poison(j):
                return "?x%d" % j
        s = v - (1 << (32 if w else 64)) if v >> (31 if w else 63) else v
        return str(s) if -9999 <= s <= 9999 else "0x%x" % v

    def shape(self, n, s):
        """(lane count, lane letter, is float, width) to print v<n> after step s."""
        ins = self.ins(s.pc)
        for r in self.a.regs_v:
            if r[0] == n and r[2]:
                return r[1] or 16 // ESIZE[r[2]], r[2], r[3] or floaty(ins.mn), 16
        key = (n, s.pc)
        if key not in self.arrs:
            self.arrs[key] = self._shape(n, s.pc, ins)
        return self.arrs[key]

    def _shape(self, n, pc, ins):
        cnt = let = None
        width = 16
        for k, i, c, e in ins.regs:
            if int(i) == n and k in "vqdshb":
                if k != "v":
                    width = ESIZE[k]
                    if k in "sdh" and floaty(ins.mn) and not re.search(r"\b[xw]\d+", ins.text):
                        return 1, k, True, width
                elif e:
                    cnt, let = int(c or 16 // ESIZE[e]), e
                break
        neutral = re.match(r"(ld|st|dup|mov|ins|ext|zip|uzp|trn|rev|fmov|orr|and|bsl|bit|bif|tbl|[fs]?mov)", ins.mn)
        if let and (floaty(ins.mn) and ins.mn != "fmov"):
            return cnt, let, True, 16
        if let and not neutral:
            return cnt, let, False, 16
        order = sorted(self.text)
        k = order.index(pc) if pc in self.text else 0
        for o in order[k + 1:] + order[:k]:         # the next user tells what the lanes are
            q = self.ins(o)
            use = [r for r in q.regs if int(r[1]) == n and r[0] in "vsdh"]
            if not use:
                continue
            _k, _n, c, e = use[-1]
            f = bool(floaty(q.mn) or re.match(r"fcm|fac|fcvt", q.mn)) and q.mn != "fmov"
            if _k != "v":
                if f or q.mn.startswith("st") and width == ESIZE[_k] and not let:
                    return (cnt or width // ESIZE[_k]), (let or _k), f, width
                continue
            e2 = let or e
            return (cnt or max(1, width // ESIZE[e2])), e2, f, width
        if let:
            return cnt, let, False, 16
        return (2, "d", False, 16) if width == 16 else (1, {8: "d", 4: "s", 2: "h", 1: "b"}[width], None, width)

    def lanes(self, b, cnt, let, fl):
        e = ESIZE[let]
        raw = [b[i:i + e] for i in range(0, min(len(b), cnt * e), e)]
        ints = [int.from_bytes(r, "little") for r in raw]
        if e == 1:
            fl = False
        if fl is None:              # a lone scalar nobody interprets: float if it looks like one
            f = struct.unpack({2: "<e", 4: "<f", 8: "<d"}[e], raw[0])[0] if e > 1 else 0
            fl = f == f and 1e-6 < abs(f) < 1e9
        if fl:
            vals = [fnum(struct.unpack({2: "<e", 4: "<f", 8: "<d"}[e], r)[0], e) for r in raw]
            hexa = False
        else:
            sg = [v - (1 << 8 * e) if v >> 8 * e - 1 else v for v in ints]
            hexa = not (all(v <= (99 if e == 1 else 999) for v in ints) if e < 4 else all(-9999 <= v <= 9999 for v in sg))
            vals = ["%0*x" % (2 * e, v) for v in ints] if hexa else [str(v) for v in (ints if e < 4 else sg)]
        if len(vals) == 1:
            return ("0x" + vals[0].lstrip("0") if hexa else vals[0])
        if len(set(vals)) == 1 and len(vals) > 2:
            return "all " + ("0x" if hexa else "") + vals[0]
        return ("x" if hexa else "") + "{" + " ".join(vals) + "}"

    def vtext(self, n, b, sh):
        cnt, let, fl, width = sh
        if b == VPOISON:
            return "?"
        s = self.lanes(b, cnt, let, fl)
        if cnt * ESIZE[let] < 16 and any(b[cnt * ESIZE[let]:]):
            s += " high " + b[cnt * ESIZE[let]:].hex()
        return s

    def changes(self, s):
        """Readable list of what step s changed."""
        ins, out, want = self.ins(s.pc), [], self.a.regs
        group = [self.ins(s.pc + 4 * k) for k in range(s.n)]
        wregs = {int(r[1]) for g in group for r in g.regs if r[0] == "w"} - {int(g.regs[0][1]) for g in group if g.regs and g.regs[0][0] == "x"}
        for i, (old, new) in s.x.items():
            if want and not any(r == i for r, _w in self.a.regs_x):
                continue
            w = i in wregs and not new >> 32 or any(r == i and ww for r, ww in self.a.regs_x)
            out.append(arrow("sp" if i == 31 else ("w%d" if w else "x%d") % i, "?" if w and old >> 32 else self.xval(i, old, w), self.xval(i, new, w)))
        for i, (old, new) in s.v.items():
            if want and not any(r[0] == i for r in self.a.regs_v):
                continue
            sh_ = self.shape(i, s)
            nm = "%s%d" % (sh_[1], i) if sh_[0] == 1 else "v%d.%d%s" % (i, sh_[0], sh_[1])
            out.append(arrow(nm, self.vtext(i, old, sh_), self.vtext(i, new, sh_)))
        if s.nz[0] != s.nz[1] and (not want or "flags" in want or "nzcv" in want):
            out.append("flags %s -> %s" % (flags(s.nz[0]), flags(s.nz[1])))
        if not want or "mem" in want:
            for r, off, old, new in s.mem:
                at = "[%s]" % (self.ptr(self.regions[r][1] + off) or "?")
                if old == new:
                    out.append(at + " same value")
                    continue
                f = self.memfmt(ins, new, s.vset or s)
                o_ = f(old) if r else "?"
                out.append(arrow(at, o_, f(new)))
        k = re.match(r"(b\.|bc\.|cb|tb)", ins.mn)
        if k:
            out.append("taken to " + where(s.next, self.names) if s.next != s.pc + 4 else "not taken")
        elif re.match(r"(blr?|br|ret)[a-z]*$", ins.mn):
            out.append("to " + (where(s.next, self.names) if s.next < len(self.code) else "caller" if s.next == len(self.code) + 4 else "outside"))
        if not out and not want and ins.mn not in ("b", "nop"):
            out.append("(no change)")
        return out + ["!! " + n for n in s.notes]

    def memfmt(self, ins, new, setter):
        n, r = len(new), (ins.regs[1:] if re.match(r"stl?x", ins.mn) else ins.regs)
        if r and r[0][0] in "vqdsh" and n == ins.size:
            q = int(r[0][1])
            cnt, let, fl, _w = self.shape(q, setter)
            e = r[0][3] or (let if ESIZE[let] <= n else "b")
            return lambda b: self.lanes(b, n // ESIZE[e], e, fl)
        if n in (1, 2, 4, 8):
            return lambda b: self.xval(99, int.from_bytes(b, "little"), n == 4)
        if n == 16 and ins.mn.startswith("st"):
            return lambda b: "{" + " ".join(self.xval(99, int.from_bytes(b[k:k + 8], "little")) for k in (0, 8)) + "}"
        return lambda b: b.hex() if len(b) <= 32 else b[:32].hex() + ".. (%d bytes)" % len(b)

    def net(self, steps):
        """Net effect of a run of steps, one short list."""
        first, last, mem, out = {}, {}, {}, []
        for s in steps:
            for i, (o, n) in s.x.items():
                first.setdefault(("x", i), (o, s))
                last["x", i] = n
            for i, (o, n) in s.v.items():
                first.setdefault(("v", i), (o, s))
                last["v", i] = n
            for r, off, o, n in s.mem:
                a, b = mem.get(r, (off, off))
                mem[r] = (min(a, off), max(b, off + len(n)))
        vs = []
        for (k, i), n in last.items():
            o = first[k, i][0]
            if o == n:
                continue
            if k == "x":
                out.append(arrow("sp" if i == 31 else "x%d" % i, self.xval(i, o), self.xval(i, n)))
            else:
                vs.append("v%d" % i)
        out += [" ".join(vs) + " changed"] if vs else []
        for r, (a, b) in mem.items():
            p = self.regions[r][1]
            out.append("wrote in [%s .. %s)" % (self.ptr(p + a), self.ptr(p + b)))
        return ", ".join(out) or "no net change"

    # ---- printing
    def line(self, s):
        ins = self.ins(s.pc)
        t = ins.shown if s.n == 1 else "%s .. %s (ran as one unit)" % (ins.shown, self.ins(s.pc + 4 * s.n - 4).shown)
        return ("%4d %-14s %-32s %s" % (s.i, where(s.pc, self.names), t, ", ".join(self.changes(s)))).rstrip()

    def render(self, st, emit, head=None):
        """Print steps; a loop shows its first two passes, each new path once, and the last pass."""
        i = 0
        while i < len(st):
            h = st[i].pc
            arr = [] if self.a.all or (head == h and i == 0) else self.passes(st, i)
            if len(arr) <= 5:
                emit(self.line(st[i]))
                i += 1
                continue
            seen, hide, n = set(), [], len(arr) - 1
            for k in range(n):
                body = st[arr[k]:arr[k + 1]]
                path = tuple(s.pc for s in body)
                if 2 <= k < n - 1 and (path in seen or len(seen) >= 6):
                    hide.append(k)
                    continue
                self.hidden(st, arr, hide, emit)
                hide = []
                seen.add(path)
                self.render(body, emit, h)
            i = arr[-1]

    def hidden(self, st, arr, hide, emit):
        if hide:
            body = st[arr[hide[0]]:arr[hide[-1] + 1]]
            emit("     ... %d more passes of %s (steps %d-%d): %s" % (
                len(hide), where(body[0].pc, self.names), body[0].i, body[-1].i, self.net(body)))

    def passes(self, st, i):
        """Loop starting at st[i] -> start index of each pass, plus the end index."""
        h, lo, latch, depth = st[i].pc, [i], -1, 0
        back = [j for j in self.heads.get(h, ()) if i < j - st[0].i + 1 <= len(st)]
        if not back:
            return []
        latch = max(st[j - st[0].i].pc for j in back if j - st[0].i < len(st))
        j = i
        while j < len(st):
            s = st[j]
            if depth == 0 and not h <= s.pc <= latch:
                break
            mn = self.ins(s.pc).mn
            if mn.startswith("bl") and s.next != s.pc + 4:
                depth += 1
            elif mn.startswith("ret"):
                depth = max(0, depth - 1)
            elif s.next == h and s.pc >= h and depth == 0 and j + 1 < len(st):
                lo.append(j + 1)
            j += 1
        return lo + [j]

    def report(self, emit):
        a, st = self.a, self.steps
        self.heads = {}
        for s in st:
            if s.next <= s.pc and not self.ins(s.pc).mn.startswith(("bl", "ret")):
                self.heads.setdefault(s.next, []).append(s.i)
        shown = st
        if a.last is not None and a.last < len(st):
            cut = len(st) - a.last
            emit("     ... %d earlier steps: %s" % (cut, self.net(st[:cut])))
            shown = st[cut:]
        self.render(shown, emit)
        if self.stdout:
            emit("stdout: %r" % self.stdout[:400].decode("utf-8", "replace"))
        text, ok = self.verdict()
        emit(text)
        return ok

    def origin(self, r):
        k = "x" + r[1:] if r != "sp" else "x31"
        i = 31 if r == "sp" else int(r[1:])
        v = "%s = %s" % (r, self.xval(i, self.x[i], r[0] == "w"))
        if k in self.setby:
            s = self.setby[k]
            return "%s (step %d: %s)" % (v, s.i, self.ins(s.pc).shown)
        return v + (" (from --set)" if k in self.given else "" if r == "sp" else " (never set, use --set %s=...)" % r)

    def verdict(self):
        n, e = len(self.steps), self.end
        if e is None:
            at = self.pending if self.pending is not None else 0
            return "EXIT: the process ended with code %d inside step %d, %s: %s" % (
                self.rc, n + 1, where(at, self.names), self.ins(at).shown), self.rc == 0
        why, pc = e["why"], e["pc"]
        tail = "x0 = %s" % self.xval(0, self.x[0])
        if why == END_RET:
            bad = [("x%d" % i if i < 31 else "sp") for i in list(range(19, 30)) + [31] if self.x[i] != self.x0[i]]
            bad += ["d%d" % i for i in range(8, 16) if self.v[i][:8] != self.v0[i][:8]]
            return "returned after %d steps, %s%s" % (n, tail, "\nABI BROKEN: %s must hold the caller's value at ret" %
                                                      " ".join(bad) if bad else ""), not bad
        if why == END_FELL:
            return "end of code after %d steps, %s%s" % (n, tail, "" if self.a.expr is not None else " (ran off the end: no ret)"), True
        if why == END_UNTIL:
            return "stopped before %s after %d steps" % (where(pc, self.names), n), True
        if why == END_MAX:
            if self.until_n:
                return "stopped after %d steps, next is %s: %s" % (n, where(pc, self.names), self.ins(pc).shown), True
            return "STOPPED at --max %d, next is %s: %s. Raise --max, or the loop never ends" % (
                self.a.max, where(pc, self.names), self.ins(pc).shown), False
        if why == END_DATA:
            return "FAULT after step %d: execution ran into data at %s. A ret or branch is missing before it" % (n, where(pc, self.names)), False
        if why == END_OUTSIDE:
            s = self.steps[-1]
            ins = self.ins(s.pc)
            r = ["x" + q[1] for q in ins.regs] or (["x30"] if ins.mn.startswith("ret") else [])
            return "FAULT in step %d at %s: %s jumps to %s, outside the code%s" % (
                s.i, where(s.pc, self.names), ins.shown, self.ptr(e["abs"]) or "0x%x" % e["abs"],
                "\n  " + self.origin(r[0]) if r else ""), False
        ins = self.ins(pc) if pc in self.text else None
        head = "step %d at %s: %s" % (n + 1, where(pc, self.names), ins.shown if ins else "?")
        if why == END_TIME:
            return "TIMEOUT: blocked for 5 s in " + head, False
        if why == END_SME:
            return "STOPPED before %s\n  streaming mode does not survive a trap. Step the code around it, check SME kernels with `mc race`" % head, False
        sig = e["sig"]
        if sig == 4:
            return "FAULT in %s\n  illegal instruction: the CPU does not have it, or the word 0x%08x is no instruction" % (
                head, struct.unpack_from("<I", self.code, pc)[0]), False
        if sig == 5:
            return "FAULT in %s\n  the code's own trap instruction" % head, False
        ea = ins.ea(self.x) if ins else None
        a = ea if ea is not None else e["far"]
        out = "FAULT in %s\n  cannot %s %s at %s" % (head, "write" if ins and ins.store else "read",
                                                      "%d bytes" % ins.size if ins and ins.size else "memory", self.place(a, ins))
        for r in ins.addr_regs() if ins else []:
            out += "\n  " + self.origin(r)
        return out, False

    def place(self, a, ins):
        p, size = self.ptr(a), ins.size if ins else 0
        s = p or "0x%x" % a
        if ins and ins.mem and ins.mem.group(1) == "sp" and self.x[31] % 16:
            return s + ": sp is not 16-byte aligned"
        h = self.region(a, 4096)
        if h:
            n, _p, m, z = self.regions[h[0]]
            if h[0] and h[1] < 0:
                return s + ": before the start of @%s" % n
            if h[0] and h[1] + size > len(m):
                return s + ": past the end of @%s (%d bytes)" % (n, len(m))
            return s + (": outside the stack" if not h[0] else ": misaligned for this instruction")
        if 0 <= a - self.cbase <= len(self.code) + 4:
            return s + ": code is read-only, put writable data in a --buf"
        if a < 65536:
            return s + ": a null or small-integer pointer"
        return s + (": the mark of a register that was never set" if a >> 48 == 0xbad1 else ": not mapped")


def fnum(f, e):
    if f != f or math.isinf(f):
        return str(f)
    return repr(f) if e == 8 else "%.*g" % (7 if e == 4 else 4, f)


def flags(f):
    return "".join(c if f >> 3 - i & 1 else "-" for i, c in enumerate("NZCV"))


def arrow(name, old, new):
    if old.startswith("?") or len(old) + len(new) > 28:
        return "%s = %s" % (name, new)
    return "%s %s -> %s" % (name, old, new)


def parse_regs(a):
    a.regs = [r.strip().lower() for r in (a.regs or "").split(",") if r.strip()]
    a.regs_x, a.regs_v = [], []
    for r in a.regs:
        m = re.fullmatch(r"([xwvqdsh])(\d+)(?:\.(\d*)([bhsd]))?", r)
        if m and int(m.group(2)) < 32:
            k, n = m.group(1), int(m.group(2))
            if k in "xw":
                a.regs_x.append((n, k == "w"))
            elif k in "dsh":
                a.regs_v.append((n, 1, k, True))
            else:
                a.regs_v.append((n, int(m.group(3) or 0), m.group(4), False))
        elif r == "sp":
            a.regs_x.append((31, False))
        elif r not in ("flags", "nzcv", "mem"):
            die("--regs cannot read %r. Use x0, w1, v1.8h, d0, sp, flags, mem" % r)


def main(argv):
    p = argparse.ArgumentParser(prog="mc step", description=HELP, epilog=SYNTAX, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", nargs="?", help=".words listing, .s, .bin, or - for stdin")
    p.add_argument("-e", dest="expr", metavar="ASM", help="one-off assembly text, ';' separates instructions")
    p.add_argument("--sym", help="label to start at (default: the first instruction)")
    p.add_argument("--set", action="append", default=[], metavar="REG=V,...")
    p.add_argument("--buf", action="append", default=[], metavar="NAME=DATA", help="repeatable")
    p.add_argument("--until", metavar="LABEL|N", help="stop before this label, or after N steps")
    p.add_argument("--regs", metavar="LIST", help="show changes of these only: x0,v1.8h,flags,mem")
    p.add_argument("--last", type=int, metavar="N", help="print the last N steps only")
    p.add_argument("--max", type=int, default=200, metavar="N", help="stop after N executed instructions (default 200)")
    p.add_argument("--all", action="store_true", help="do not collapse loop passes")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    if (a.file is None) == (a.expr is None):
        die('give one input: a file, - or -e "mov x0, #5"')
    h = host()
    if norm_arch(h["arch"]) != "arm64":
        refuse("an %s host" % h["arch"])
    if h["os"] not in ("darwin", "linux"):
        die("mc step runs on macOS and Linux arm64, not on %s" % h["os"])
    if not 1 <= a.max <= 1000000 or (a.last is not None and a.last < 0):
        die("--max wants 1..1000000, --last wants 0 or more")
    parse_regs(a)
    code, base, syms, text, data, warn = load(a)
    if not text:
        die("no instructions in the input")
    t = Trace(a, code, base, syms, text, data)
    if a.json:
        lines = []
        t.report(lines.append)
        verdict, ok = t.verdict()
        sel = t.steps if a.last is None else t.steps[max(0, len(t.steps) - a.last):]
        print(json.dumps({"ok": ok and not warn, "verdict": verdict, "steps": len(t.steps), "wrong_words": warn,
                          "stdout": t.stdout.decode("utf-8", "replace"),
                          "x": ["0x%x" % q for q in t.x], "v": [q.hex() for q in t.v], "nzcv": flags(t.nz),
                          "buffers": {n: bytes(m).hex() for n, _p, m, _z in t.regions[1:]},
                          "trace": [{"step": s.i, "at": where(s.pc, t.names), "offset": s.pc, "insn": t.ins(s.pc).shown,
                                     "changes": t.changes(s)} for s in sel]}))
        return 0 if ok and not warn else 1
    for w in warn:
        print(w)
    if warn:
        print("WRONG WORDS above. This is what the words you wrote do:")
    ok = t.report(print)
    return 0 if ok and not warn else 1
