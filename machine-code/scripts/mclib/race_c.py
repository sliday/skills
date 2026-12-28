"""C and assembly sources for `mc race`: ABI trampoline, fuzzer, timer. Filled in by cmd_race."""

# offsets into struct T (u64 units): see T_FIELDS in TRAMP_H
ARM_TRAMP = r'''
.text
.p2align 4
.globl %(tramp)s
%(tramp)s:
  %(adr16)s
  stp x19, x20, [x16, #0]
  stp x21, x22, [x16, #16]
  stp x23, x24, [x16, #32]
  stp x25, x26, [x16, #48]
  stp x27, x28, [x16, #64]
  stp x29, x30, [x16, #80]
  mov x17, sp
  stp x17, x0, [x16, #96]
  stp q8, q9, [x16, #128]
  stp q10, q11, [x16, #160]
  stp q12, q13, [x16, #192]
  stp q14, q15, [x16, #224]
  mov x17, x0
  sub sp, sp, #64
  ldp q0, q1, [x17, #(8*100)]
  stp q0, q1, [sp]
  stp q0, q1, [sp, #32]
  ldr x9, [x17, #(8*25)]
  sub sp, sp, x9
  add x10, x17, #(8*26)
  mov x11, sp
  cbz x9, 2f
1: ldr x12, [x10], #8
  str x12, [x11], #8
  subs x9, x9, #8
  b.ne 1b
2: mov x9, sp
  mrs x10, fpcr
  str x9, [x17, #(8*80)]
  str x10, [x17, #(8*82)]
  str x18, [x17, #(8*84)]
  add x9, x17, #(8*58)
  ldp x19, x20, [x9, #0]
  ldp x21, x22, [x9, #16]
  ldp x23, x24, [x9, #32]
  ldp x25, x26, [x9, #48]
  ldp x27, x28, [x9, #64]
  ldr x29, [x9, #80]
  add x9, x17, #(8*104)
  ldp q8, q9, [x9, #0]
  ldp q10, q11, [x9, #32]
  ldp q12, q13, [x9, #64]
  ldp q14, q15, [x9, #96]
  add x9, x17, #(8*9)
  ldp q0, q1, [x9, #0]
  ldp q2, q3, [x9, #32]
  ldp q4, q5, [x9, #64]
  ldp q6, q7, [x9, #96]
  add x9, x17, #(8*104)
  ldp q16, q17, [x9, #0]
  ldp q18, q19, [x9, #32]
  ldp q20, q21, [x9, #64]
  ldp q22, q23, [x9, #96]
  ldp q24, q25, [x9, #0]
  ldp q26, q27, [x9, #32]
  ldp q28, q29, [x9, #64]
  ldp q30, q31, [x9, #96]
  ldr x16, [x17]
  ldp x0, x1, [x17, #8]
  ldp x2, x3, [x17, #24]
  ldp x4, x5, [x17, #40]
  ldp x6, x7, [x17, #56]
  mov x8, x19
  mov x9, x20
  mov x10, x21
  mov x11, x22
  mov x12, x23
  mov x13, x24
  mov x14, x25
  mov x15, x26
  mov x17, x27
  msr nzcv, x20
  blr x16
  %(adr16)s
  ldr x17, [x16, #104]
  stp x0, x1, [x17, #(8*52)]
  str q0, [x17, #(8*54)]
  add x9, x17, #(8*69)
  stp x19, x20, [x9, #0]
  stp x21, x22, [x9, #16]
  stp x23, x24, [x9, #32]
  stp x25, x26, [x9, #48]
  stp x27, x28, [x9, #64]
  str x29, [x9, #80]
  mov x9, sp
  str x9, [x17, #(8*81)]
  mrs x9, fpcr
  str x9, [x17, #(8*83)]
  str x18, [x17, #(8*85)]
  ldr x9, [x17, #(8*86)]
  cbz x9, 3f
  mrs x9, S3_3_C4_C2_2
  str x9, [x17, #(8*87)]
3: add x9, x17, #(8*120)
  stp q8, q9, [x9, #0]
  stp q10, q11, [x9, #32]
  stp q12, q13, [x9, #64]
  stp q14, q15, [x9, #96]
  ldr x9, [x17, #(8*80)]
  ldr x10, [x17, #(8*25)]
  add x9, x9, x10
  ldp q0, q1, [x9]
  ldp q2, q3, [x9, #32]
  add x9, x17, #(8*136)
  stp q0, q1, [x9]
  stp q2, q3, [x9, #32]
  ldr x9, [x17, #(8*87)]
  cbz x9, 4f
  .inst 0xd503467f
4: ldr x9, [x17, #(8*82)]
  msr fpcr, x9
  ldr x18, [x17, #(8*84)]
  ldp q8, q9, [x16, #128]
  ldp q10, q11, [x16, #160]
  ldp q12, q13, [x16, #192]
  ldp q14, q15, [x16, #224]
  ldr x17, [x16, #96]
  mov sp, x17
  ldp x19, x20, [x16, #0]
  ldp x21, x22, [x16, #16]
  ldp x23, x24, [x16, #32]
  ldp x25, x26, [x16, #48]
  ldp x27, x28, [x16, #64]
  ldp x29, x30, [x16, #80]
  ret
'''

X86_TRAMP = r'''
.intel_syntax noprefix
.text
.p2align 4
.globl %(tramp)s
%(tramp)s:
  lea r11, [rip + %(save)s]
  mov [r11], rbx
  mov [r11+8], rbp
  mov [r11+16], r12
  mov [r11+24], r13
  mov [r11+32], r14
  mov [r11+40], r15
  mov [r11+48], rsp
  mov [r11+56], rdi
  mov r10, rdi
  sub rsp, 72
  movups xmm0, [r10+800]
  movups xmm1, [r10+816]
  movups [rsp], xmm0
  movups [rsp+16], xmm1
  movups [rsp+32], xmm0
  movups [rsp+48], xmm1
  mov rcx, [r10+200]
  sub rsp, rcx
  xor eax, eax
1: cmp rax, rcx
  jae 2f
  mov rdx, [r10+208+rax]
  mov [rsp+rax], rdx
  add rax, 8
  jmp 1b
2: mov [r10+640], rsp
  stmxcsr [r10+656]
  mov rbx, [r10+464]
  mov rbp, [r10+472]
  mov r12, [r10+480]
  mov r13, [r10+488]
  mov r14, [r10+496]
  mov r15, [r10+504]
  movups xmm0, [r10+72]
  movups xmm1, [r10+88]
  movups xmm2, [r10+104]
  movups xmm3, [r10+120]
  movups xmm4, [r10+136]
  movups xmm5, [r10+152]
  movups xmm6, [r10+168]
  movups xmm7, [r10+184]
  mov rdi, [r10+8]
  mov rsi, [r10+16]
  mov rdx, [r10+24]
  mov rcx, [r10+32]
  mov r8, [r10+40]
  mov r9, [r10+48]
  mov r11, rbx
  movups xmm8, [r10+832]
  movups xmm9, [r10+848]
  movups xmm10, [r10+864]
  movups xmm11, [r10+880]
  movups xmm12, [r10+896]
  movups xmm13, [r10+912]
  movups xmm14, [r10+928]
  movups xmm15, [r10+944]
  mov rax, r12
  sahf
  mov al, 8
  call [r10]
  lea r11, [rip + %(save)s]
  mov r10, [r11+56]
  mov [r10+416], rax
  mov [r10+424], rdx
  movups [r10+432], xmm0
  mov [r10+552], rbx
  mov [r10+560], rbp
  mov [r10+568], r12
  mov [r10+576], r13
  mov [r10+584], r14
  mov [r10+592], r15
  mov [r10+648], rsp
  stmxcsr [r10+664]
  mov rsp, [r10+640]
  pushfq
  pop rax
  mov [r10+696], rax
  cld
  mov rax, [r10+640]
  add rax, [r10+200]
  movups xmm0, [rax]
  movups xmm1, [rax+16]
  movups [r10+1088], xmm0
  movups [r10+1104], xmm1
  movups xmm0, [rax+32]
  movups xmm1, [rax+48]
  movups [r10+1120], xmm0
  movups [r10+1136], xmm1
  ldmxcsr [r10+656]
  mov rbx, [r11]
  mov rbp, [r11+8]
  mov r12, [r11+16]
  mov r13, [r11+24]
  mov r14, [r11+32]
  mov r15, [r11+40]
  mov rsp, [r11+48]
  ret
'''

DRIVER = r'''
#include <dlfcn.h>
#include <math.h>
#include <setjmp.h>
#include <sys/ucontext.h>
typedef uint64_t u64;
/* keep in step with the offsets in the trampolines */
typedef struct __attribute__((aligned(16))) {
  u64 fn, x[8], v[16], nstk, stk[26], ret[2], retv[2], pad0[2];
  u64 cg[11], ag[11], sp0, sp1, fpcr0, fpcr1, x18a, x18b, sme, svcr, pad1[12];
  u64 canary[4], cv[16], av[16], sc[8];
} T;
extern void mc_tramp(T *);
__attribute__((aligned(16))) u64 mc_save[64];
enum { U8, I8, U16, I16, U32, I32, U64, I64, F32, F64 };
enum { IN = 1, OUT = 2, INOUT = 3 };
typedef struct { const char *name; int type, esz, dir, align, hasr; double lo, hi; u64 (*len)(const u64 *); size_t cap; u64 (*valid)(const u64 *, u64); } Buf;
typedef struct { const char *name; int type, esz, issize, hasr, open; int64_t lo, hi, step; double flo, fhi; } Sca;
@GEN@
/* generated above: NB, NS, B[], S[], RET (type or -1 void, 100 pointer), marshal(), typed CALL, NI impls */
typedef struct { char *map, *lo, *hi, *p; size_t bytes; char *in, *want; } Reg;
static Reg R[NB + 1];
static u64 sv[NS + 1];                 /* scalar values, raw bits */
static const char *impl = "?"; static void *implfn[NI]; static int cur;
static int placement, pattern; static u64 caseno;
static long page;
static u64 rs = 0x9E3779B97F4A7C15ull;
static u64 rnd(void) { rs ^= rs << 13; rs ^= rs >> 7; rs ^= rs << 17; return rs * 0x2545F4914F6CDD1Dull; }
static double unit(void) { return (double)(rnd() >> 11) / 9007199254740992.0; }

static void where(void) {
  printf("case %llu placement %s pattern %d\n", (unsigned long long)caseno, placement ? "end" : "start", pattern);
  for (int i = 0; i < NS; i++) {
    if (S[i].type == F32) { float f; memcpy(&f, &sv[i], 4); printf("arg %s %.9g\n", S[i].name, f); }
    else if (S[i].type == F64) { double f; memcpy(&f, &sv[i], 8); printf("arg %s %.17g\n", S[i].name, f); }
    else if (S[i].type & 1) printf("arg %s %lld\n", S[i].name, (long long)sv[i]);
    else printf("arg %s %llu\n", S[i].name, (unsigned long long)sv[i]);
  }
  for (int i = 0; i < NB; i++) printf("buf %s %llx %zu %d\n", B[i].name, (unsigned long long)(uintptr_t)R[i].p, R[i].bytes, B[i].esz);
}
static void onsig(int s, siginfo_t *si, void *uc_) {
#if SME
  __asm__ volatile(".inst 0xd503467f");         /* smstop: a crash in streaming mode, and the NEON in printf would crash again, for ever */
#endif
  ucontext_t *uc = uc_; u64 pc = 0; int wr = -1;
#if defined __APPLE__ && defined __aarch64__
  pc = uc->uc_mcontext->__ss.__pc; wr = (uc->uc_mcontext->__es.__esr >> 6) & 1;
#elif defined __APPLE__
  pc = uc->uc_mcontext->__ss.__rip; wr = (uc->uc_mcontext->__es.__err >> 1) & 1;
#elif defined __aarch64__
  pc = uc->uc_mcontext.pc;
#else
  pc = uc->uc_mcontext.gregs[REG_RIP]; wr = (uc->uc_mcontext.gregs[REG_ERR] >> 1) & 1;
#endif
  printf("CRASH %s %s addr %llx pc %lld wr %d\n", impl, s == SIGALRM ? "HANG" : s == SIGSEGV ? "SIGSEGV" : s == SIGBUS ? "SIGBUS" : s == SIGILL ? "SIGILL" : s == SIGFPE ? "SIGFPE" : "SIGTRAP",
         (unsigned long long)(uintptr_t)si->si_addr, (long long)(pc - (u64)(uintptr_t)implfn[cur]), wr);
  where(); fflush(stdout); _exit(10);
}

static u64 cut(u64 v, int type) {     /* canonical 64-bit form of a narrow integer */
  switch (type) { case U8: return (uint8_t)v; case I8: return (u64)(int64_t)(int8_t)v; case U16: return (uint16_t)v; case I16: return (u64)(int64_t)(int16_t)v;
    case U32: return (uint32_t)v; case I32: return (u64)(int64_t)(int32_t)v; } return v;
}
static u64 fbits(double d, int type) { u64 u = 0; if (type == F32) { float f = (float)d; memcpy(&u, &f, 4); } else memcpy(&u, &d, 8); return u; }
static u64 edge(int type, int hasr, double lo, double hi) {     /* the largest or smallest value the type or the range allows */
  int up = rnd() % 4 != 0;
  if (type >= F32) return fbits(hasr ? up ? hi : lo : up ? 1000 : -1000, type);
  if (hasr) return cut(up ? hi >= 1.8446744073709550e19 ? ~0ull : hi > 0 ? (u64)hi : (u64)(int64_t)hi : (u64)(int64_t)lo, type);
  if (!(type & 1)) return cut(~0ull, type);
  u64 top = 1ull << ((1 << (type / 2)) * 8 - 1);
  return cut(up ? top - 1 : top, type);
}
static u64 elem(int type, int hasr, double lo, double hi, int pat) {
  if (pat == 4 || (hasr && pat == 2 && rnd() % 4 == 0)) return edge(type, hasr, lo, hi);
  static const double sp[] = {0.0, -0.0, INFINITY, -INFINITY, NAN, 1e-310, 1e-42, 3.4e38, -3.4e38, 1.0, -1.0};
  if (type >= F32) {
    if (hasr) return fbits(lo + unit() * (hi - lo), type);
    if (SPECIALS && pat && rnd() % 8 == 0) return fbits(sp[rnd() % 11], type);
    if (pat == 1) return fbits((double)((int)(rnd() % 7) - 3), type);
    if (pat == 2) return fbits(ldexp(unit() * 2 - 1, (int)(rnd() % 41) - 20), type);
    return fbits(unit() * 2000 - 1000, type);
  }
  if (hasr) { u64 span = (u64)(int64_t)hi - (u64)(int64_t)lo + 1; if (hi >= 9.2e18) span = 0;
    u64 b = lo < 0 ? (u64)(int64_t)lo : (u64)lo; return cut(b + (span ? rnd() % span : rnd()), type); }
  if (pat == 2) { static const u64 e[] = {0, 1, ~0ull, 0x7f7f7f7f7f7f7f7full, 0x8080808080808080ull, 0x7fffffffffffffffull, 0x8000000000000000ull, 0x7fffffff, 0x80000000u, 0x7fff, 0x8000, 0x80, 0x7f, 2};
    return cut(e[rnd() % 14], type); }
  return cut(rnd(), type);
}
static void put(char *p, int esz, u64 v) { memcpy(p, &v, esz); }
static u64 get(const char *p, int esz) { u64 v = 0; memcpy(&v, p, esz); return v; }

static int intime;
#if GENB < 0
static void gen(unsigned char *p, size_t n, u64 s) { (void)p; (void)n; (void)s; }
#else
void gen(unsigned char *, size_t, u64);
#endif
static void fill(int b, char *dst, size_t bytes, int pat) {
  if (b == GENB && bytes && (GENX || intime || rnd() % 4)) {          /* --gen: structured input, in fuzz often with one planted fault */
    gen((unsigned char *)dst, bytes, rnd());
    if (!GENX && !intime && rnd() % 2) {
      size_t at = rnd() % bytes; int edge = rnd() % 4;                 /* half of them on the first or last byte of a 64-byte block: a stride one off skips only those */
      if (edge == 0) at &= ~(size_t)63; else if (edge == 1 && (at | 63) < bytes) at |= 63;
      dst[at] ^= 1 << rnd() % 8;
    }
    return;
  }
  size_t n = bytes / B[b].esz; int e = B[b].esz, prev = -1;
  if (pat == 3) {                       /* near copy of the previous input: compares, searches and merges need it */
    for (int k = 0; k < b; k++) if ((B[k].dir & IN) && B[k].type == B[b].type) prev = k;
    if (prev >= 0 && R[prev].bytes >= bytes) memcpy(dst, R[prev].in, bytes);
    else { u64 v = elem(B[b].type, B[b].hasr, B[b].lo, B[b].hi, 0); for (size_t i = 0; i < n; i++) put(dst + i * e, e, v); }
    for (u64 k = rnd() % 3; k && n; k--) put(dst + (rnd() % n) * e, e, elem(B[b].type, B[b].hasr, B[b].lo, B[b].hi, 0));
    return;
  }
  if (pat == 4) {                       /* one extreme value everywhere: narrow accumulators overflow here first */
    u64 v = elem(B[b].type, B[b].hasr, B[b].lo, B[b].hi, 4); for (size_t i = 0; i < n; i++) put(dst + i * e, e, v);
    return;
  }
  for (size_t i = 0; i < n; i++) put(dst + i * e, e, elem(B[b].type, B[b].hasr, B[b].lo, B[b].hi, pat));
}
static int64_t clampsize(int i, int64_t v);
static void scalar(int i, int pat) {
  if (S[i].issize) return;
  if (S[i].type >= F32) { sv[i] = elem(S[i].type, S[i].hasr, S[i].flo, S[i].fhi, pat); return; }
  if (!S[i].hasr && rnd() % 2) for (int b = 0; b < NB; b++)    /* a needle that is in the haystack */
    if ((B[b].dir & IN) && B[b].esz == S[i].esz && R[b].bytes) { sv[i] = cut(get(R[b].in + (rnd() % (R[b].bytes / B[b].esz)) * B[b].esz, B[b].esz), S[i].type); return; }
  if (S[i].hasr && pat == 4) { sv[i] = cut(rnd() % 2 ? (u64)clampsize(i, S[i].hi) : (u64)S[i].lo, S[i].type); return; }
  if (S[i].hasr) { u64 span = (u64)S[i].hi - (u64)S[i].lo; span = span / S[i].step + 1; sv[i] = cut((u64)S[i].lo + (span ? rnd() % span : rnd()) * S[i].step, S[i].type); }
  else sv[i] = rnd() % 3 ? elem(S[i].type, 0, 0, 0, pat == 2 || pat == 4 ? pat : 0) : cut(rnd() % 70, S[i].type);
}
static unsigned char slack(u64 salt, size_t i) { return (unsigned char)(0x5A ^ (salt * 31 + i * 7)); }
#define SL 4096
static void setslack(int b, u64 salt) {
  char *e = R[b].p + R[b].bytes; size_t k = 0;
  for (char *q = R[b].p - 1; q >= R[b].lo && k < SL; q--, k++) *q = (char)slack(salt, k);
  k = 0; for (char *q = e; q < R[b].hi && k < SL; q++, k++) *q = (char)slack(salt, k);
}
static long badslack(int b, u64 salt) {     /* offset of the first byte damaged outside the buffer, 0 if none */
  char *e = R[b].p + R[b].bytes; size_t k = 0;
  for (char *q = R[b].p - 1; q >= R[b].lo && k < SL; q--, k++) if (*q != (char)slack(salt, k)) return -(long)k - 1;
  k = 0; for (char *q = e; q < R[b].hi && k < SL; q++, k++) if (*q != (char)slack(salt, k)) return (long)(R[b].bytes + k) + 1;
  return 0;
}
static double tolx = 1;                /* grows with n past the fuzzed range, as rounding error does */
static int same(u64 a, u64 b, int type) {
  if (type < F32) return a == b;
  double x, y;
  if (type == F32) { float f, g; memcpy(&f, &a, 4); memcpy(&g, &b, 4); if ((uint32_t)a == (uint32_t)b) return 1; x = f; y = g; }
  else { memcpy(&x, &a, 8); memcpy(&y, &b, 8); if (a == b) return 1; }
  if (isnan(x) && isnan(y)) return 1;
  if (TOL <= 0) return 0;
  return fabs(x - y) <= TOL * tolx * (fabs(x) > fabs(y) ? fabs(x) : fabs(y)) || fabs(x - y) <= ATOL;
}
static void pv(const char *k, u64 v, int type) {
  if (type == F32) { float f; memcpy(&f, &v, 4); printf(" %s %.9g", k, f); }
  else if (type == F64) { double f; memcpy(&f, &v, 8); printf(" %s %.17g", k, f); }
  else if (type & 1) printf(" %s %lld", k, (long long)cut(v, type)); else printf(" %s %llu", k, (unsigned long long)v);
}
static const char *GN[] = {
#ifdef __aarch64__
  "x19","x20","x21","x22","x23","x24","x25","x26","x27","x28","x29 (frame pointer)"
#else
  "rbx","rbp","r12","r13","r14","r15"
#endif
};
#define NGN ((int)(sizeof GN / sizeof *GN))
static int abi(T *t) {
  int bad = 0;
#define BADR(...) do { if (!bad++) printf("ABI %s", impl); printf(" | "); printf(__VA_ARGS__); } while (0)
  for (int i = 0; i < NGN; i++) if (t->ag[i] != t->cg[i]) BADR("%s clobbered", GN[i]);
  if (t->sp1 != t->sp0) BADR("sp off by %lld bytes", (long long)(t->sp1 - t->sp0));
#ifdef __aarch64__
  for (int i = 0; i < 8; i++) if (t->av[2 * i] != t->cv[2 * i]) BADR("d%d (low 64 bits of v%d) clobbered", 8 + i, 8 + i);
#ifdef __APPLE__
  if (t->x18b != t->x18a) BADR("x18 written (reserved by the OS)");
#endif
  if (t->svcr) BADR("returned with streaming mode or ZA on: missing smstop");
  if ((t->fpcr0 ^ t->fpcr1) & 0x07c80007) BADR("FPCR changed (rounding or flush mode)");
#else
  if ((t->fpcr0 ^ t->fpcr1) & 0xffc0) BADR("MXCSR control bits changed");
  if (t->svcr & 0x400) BADR("returned with the direction flag set: missing cld");
#endif
  for (int i = 0; i < 8; i++) if (t->sc[i] != t->canary[i & 3]) { BADR("wrote into the caller's frame, %d bytes above the arguments", 8 * i); break; }
  if (bad) printf("\n");
  return bad;
}
static void restore(u64 salt) {
  for (int b = 0; b < NB; b++) { memcpy(R[b].p, R[b].in, R[b].bytes); setslack(b, salt); }
}
static T t;
static u64 run(int i, u64 salt) {     /* one call through the trampoline */
  cur = i; impl = IMPL[i]; restore(salt);
  memset(&t, 0, sizeof t); t.fn = (u64)(uintptr_t)implfn[i]; t.sme = SME;
  for (int k = 0; k < 11; k++) t.cg[k] = rnd() | 1;
  for (int k = 0; k < 16; k++) { t.cv[k] = rnd() | 1; t.v[k] = rnd(); }
  for (int k = 0; k < 4; k++) t.canary[k] = rnd() | 1;
  for (int k = 0; k < 8; k++) t.x[k] = rnd();      /* unused registers and upper halves hold garbage, as the ABI allows */
  marshal(&t);
  mc_tramp(&t);
  impl = "harness";
  return RET >= F32 && RET <= F64 ? t.retv[0] : t.ret[0];
}
static u64 rcut(u64 v) { return RET == F32 ? (uint32_t)v : RET == F64 || RET == 100 ? v : RET < 0 ? 0 : cut(v, RET); }
static size_t live(int b, u64 ret) {  /* bytes of buffer b that must match */
  if (!B[b].valid) return R[b].bytes;
  u64 n = B[b].valid(sv, ret); return n > R[b].bytes / B[b].esz ? R[b].bytes : n * B[b].esz;
}
static void dump(int b) {             /* inputs too long to print, whole, for `mc step` */
  const char *d = getenv("MC_DUMP"); char path[1024];
  if (!d || R[b].bytes <= 64 || R[b].bytes > 65536) return;
  snprintf(path, sizeof path, "%s-%s.bin", d, B[b].name);
  FILE *f = fopen(path, "wb"); if (!f) return;
  int ok = fwrite(R[b].in, 1, R[b].bytes, f) == R[b].bytes; if (!fclose(f) && ok) printf("dump %s %s\n", B[b].name, path);
}
static int limit = 10;                /* seconds for one case; MC_ALARM: `mc race --mutate` makes many loops that never end */
static int onecase(void) {
  derive(0);
  for (int b = 0; b < NB; b++) {
    R[b].bytes = B[b].len(sv) * B[b].esz;
    if (R[b].bytes > B[b].cap) { printf("HARNESS buffer %s needs %zu bytes, cap %zu\n", B[b].name, R[b].bytes, B[b].cap); exit(4); }
    R[b].p = placement ? (char *)((uintptr_t)(R[b].hi - R[b].bytes) & ~(uintptr_t)(B[b].align - 1)) : R[b].lo;
    fill(b, R[b].in, R[b].bytes, B[b].dir & IN ? pattern : 0);
  }
  if (ADST >= 0) {                      /* --alias: in place */
    if (R[ADST].bytes != R[ASRC].bytes) { printf("HARNESS --alias: the two buffers differ in length\n"); where(); return 4; }
    R[ADST].p = R[ASRC].p; memcpy(R[ADST].in, R[ASRC].in, R[ASRC].bytes);
  }
  for (int i = 0; i < NS; i++) scalar(i, pattern);
  alarm(limit);
  u64 want = rcut(run(0, 1));
  if (abi(&t)) { printf("HARNESS the reference breaks the ABI check\n"); where(); return 4; }
  for (int b = 0; b < NB; b++) {
    memcpy(R[b].want, R[b].p, R[b].bytes);
    if (badslack(b, 1)) { printf("REFBAD %s\n", B[b].name); where(); return 4; }
    if (b != ASRC && B[b].dir == IN && memcmp(R[b].p, R[b].in, R[b].bytes)) { printf("REFIN %s\n", B[b].name); where(); return 4; }
  }
  u64 raw = run(HAND, 2), got = rcut(raw);
  int bad = abi(&t);
#if defined __APPLE__ && defined __aarch64__
  if (RET >= 0 && RET <= I16 && (uint32_t)raw != (uint32_t)got) {
    printf("ABI hand | w0 = 0x%x is not extended from %d to 32 bits (Apple callers trust it): end with uxtb, sxtb, uxth or sxth\n", (uint32_t)raw, RET < U16 ? 8 : 16); bad++; }
#endif
  for (int b = 0; b < NB; b++) {
    long o = badslack(b, 2);
    if (o) { printf("OOB %s %ld %zu\n", B[b].name, o > 0 ? o - 1 : o, R[b].bytes); bad++; }
    if (b != ASRC && B[b].dir == IN && memcmp(R[b].p, R[b].in, R[b].bytes)) { printf("INWRITE %s\n", B[b].name); bad++; }
    if (B[b].dir & OUT) for (size_t i = 0; i < live(b, want); i += B[b].esz) {
      u64 g = get(R[b].p + i, B[b].esz), w = get(R[b].want + i, B[b].esz);
      if (!same(g, w, B[b].type)) { printf("DIFF %s[%zu]", B[b].name, i / B[b].esz); pv("got", g, B[b].type); pv("want", w, B[b].type); puts(""); bad++; break; }
    }
  }
  if (RET >= 0 && !(RET == 100 ? got == want : same(got, want, RET))) {
    printf("DIFF return"); pv("got", got, RET == 100 ? U64 : RET); pv("want", want, RET == 100 ? U64 : RET); puts(""); bad++;
    if (RET == 100) for (int b = 0; b < NB; b++) if (want - (u64)(uintptr_t)R[b].p <= R[b].bytes) printf("PTR %s want +%lld got +%lld\n", B[b].name, (long long)(want - (u64)(uintptr_t)R[b].p), (long long)(got - (u64)(uintptr_t)R[b].p));
  }
  if (bad) {
    /* same call, different bytes around the buffers: whose answer depends on them? */
    for (int w = 0; w < 2; w++) {
      int i = w ? HAND : 0, dif = 0; u64 q[2];
      for (int k = 0; k < 2; k++) {
        q[k] = rcut(run(i, 5 + k));
        for (int b = 0; b < NB; b++) { if (k && memcmp(R[b].want, R[b].p, live(b, q[k]))) dif = 1; memcpy(R[b].want, R[b].p, R[b].bytes); }
      }
      if (dif || q[0] != q[1]) { puts(w ? "READSOUT" : "REFREAD"); break; }
    }
    where();
    for (int b = 0; b < NB; b++) if (B[b].dir & IN) { printf("input %s", B[b].name); for (size_t i = 0; i < R[b].bytes && i < 64; i += B[b].esz) pv("", get(R[b].in + i, B[b].esz), B[b].type); puts(R[b].bytes > 64 ? " ..." : ""); dump(b); }
    return 1;
  }
  caseno++;
  return 0;
}
static int64_t clampsize(int i, int64_t v) {
  if (v < S[i].lo) v = S[i].lo;
  if (v > S[i].hi) v = S[i].hi;
  return S[i].lo + (v - S[i].lo) / S[i].step * S[i].step;
}
static int fuzz(u64 cases, char *big) {
  int nsz = 0, r; for (int i = 0; i < NS; i++) nsz += S[i].issize;
  for (int b = 0; b < NB; b++) {
    size_t c = (B[b].cap + page) / page * page;
    R[b].map = mmap(0, c + 2 * page, PROT_NONE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (R[b].map == MAP_FAILED || mprotect(R[b].map + page, c, PROT_READ | PROT_WRITE)) { perror("mmap"); return 3; }
    R[b].lo = R[b].map + page; R[b].hi = R[b].lo + c; R[b].in = malloc(c); R[b].want = malloc(c);
  }
  if (ADST >= 0) { R[ADST].lo = R[ASRC].lo; R[ADST].hi = R[ASRC].hi; }
  /* every small size in order, so the first failure is close to the smallest one */
  for (int64_t n = 0; n <= 260; n++) {
    if (!nsz && n > 60) break;
    for (pattern = 0; pattern < 5; pattern++) for (placement = 0; placement < 2; placement++) {
      int fresh = !nsz;
      for (int i = 0; i < NS; i++) if (S[i].issize) { int64_t v = S[i].lo + n * S[i].step; if (v <= S[i].hi) fresh = 1; else v = clampsize(i, v); sv[i] = (u64)v; }
      if (!fresh) goto random;
      if ((r = onecase())) return r;
    }
  }
random:
  for (u64 c = 0, t0 = mc_ns(); c < cases && mc_ns() - t0 < 120000000000ull; c++) {     /* slow functions get fewer cases, and the count says so */
    for (int i = 0; i < NS; i++) if (S[i].issize) {
      u64 span = (u64)(S[i].hi - S[i].lo); int lg = 64 - (span ? __builtin_clzll(span) : 64);
      u64 v = rnd() % 4 ? (lg ? rnd() >> (64 - (1 + rnd() % lg)) : 0) : (1ull << (rnd() % (lg + 1))) + rnd() % 3 - 1;   /* log-uniform, and 2^k +-1 */
      sv[i] = (u64)clampsize(i, S[i].lo + (int64_t)(v > span ? span : v));
    }
    pattern = rnd() % 5; placement = c & 1;
    if ((r = onecase())) return r;
  }
  /* the sizes to be timed: a lane that overflows only there must not win a race */
  for (int i = 0; i < NS; i++) if (S[i].open) S[i].hi = 1ll << 40;
  for (char *q = strtok(big, ","); nsz && q; q = strtok(0, ",")) {
    int64_t n = atoll(q); static const int P[] = {4, 0, 4, 2, 4, 1, 4, 3}; u64 t0 = mc_ns();
    if (n <= 260) continue;
    for (int k = 0; k < 8 && (k < 2 || mc_ns() - t0 < 1500000000ull); k++) {
      for (int i = 0; i < NS; i++) { if (S[i].issize) sv[i] = (u64)clampsize(i, n); if (S[i].open && n > 1024) tolx = n / 1024.0; }
      pattern = P[k]; placement = k / 2 & 1;
      if ((r = onecase())) return r;
    }
  }
  printf("OKFUZZ %llu\n", (unsigned long long)caseno);
  return 0;
}

/* ---------------------------------------------------------------- timing */
static volatile u64 sink, zero;
static char *tp[NB + 1], *tm_[NB + 1]; static size_t tstride[NB + 1], tbytes[NB + 1]; static u64 *tsv; static int K, KV;   /* K data slots, KV argument sets */
#if USEC
u64 use(const void *, size_t);
#else
static __attribute__((noinline)) u64 use(const void *p, size_t n) {       /* --use: the caller reads the result with the core */
  typedef u64 V __attribute__((vector_size(16)));
  V v[4] = {{0}}; u64 a, w; size_t i = 0;
  for (; i + 64 <= n; i += 64) { V q[4]; memcpy(q, (const char *)p + i, 64); v[0] ^= q[0]; v[1] ^= q[1]; v[2] ^= q[2]; v[3] ^= q[3]; }
  v[0] ^= v[1] ^ v[2] ^ v[3]; a = v[0][0] ^ v[0][1];
  for (; i + 8 <= n; i += 8) { memcpy(&w, (const char *)p + i, 8); a ^= w; }
  for (; i < n; i++) a ^= ((const unsigned char *)p)[i];
  return a;
}
#endif
static __attribute__((noinline)) void loop(void *f, u64 reps) {
  u64 acc = 0, z = SERIAL ? zero : 0;    /* z is 0, but the compiler and the core cannot know: the next call waits */
  for (u64 r = 0; r < reps; r++) {
    u64 v = (SERIAL ? r * (r + 1) / 2 + (acc & z) : r) & (KV - 1);   /* no constant stride: the load address predictor would break the chain */ const u64 *s = tsv + v * (NS + 1); v &= K - 1; (void)s; (void)v;
    @RESTORE@
    @TCALL@
    if (USE) for (int b = 0; b < NB; b++) if (B[b].dir & 2) acc += use(tp[b] + v * tstride[b], B[b].len(s) * B[b].esz);
  }
  sink = acc;
}
#if COLD
/* 4096 tiny functions, one per 64 bytes: calling them all pushes the raced code out of L1I and the branch tables. Then 256 KB of data for L1D. */
#define CREP (COLD <= 1024 ? 64 : COLD >= 16384 ? 4 : 65536 / COLD)      /* a bigger walk, fewer calls: the same time */
#define MC_STR_(x) #x
#define MC_STR(x) MC_STR_(x)
extern char mc_stubs[] __asm__("mc_stub_block");
__asm__(".text\n.p2align 6\nmc_stub_block:\n.rept " MC_STR(COLD) " * 16\n ret\n.p2align 6\n.endr\n");
static u64 tick(void) {
  u64 t;
#if defined(__aarch64__)
  __asm__ volatile("isb\n mrs %0, cntvct_el0\n isb" : "=r"(t));
#else
  __asm__ volatile("lfence\n rdtsc\n shl $32, %%rdx\n or %%rdx, %%rax\n lfence" : "=a"(t)::"rdx");
#endif
  return t;
}
static __attribute__((noinline)) u64 coldloop(void *f, u64 reps) {
  static char big[COLD * 1024]; static int once; u64 acc = 0, sum = 0, z = 0; (void)z;
  if (!once++) memset(big, 1, sizeof big);
  for (u64 r = 0; r < reps; r++) {
    u64 v = r & (KV - 1); const u64 *s = tsv + v * (NS + 1); v &= K - 1; (void)s; (void)v;
    @RESTORE@
    for (int i = 0; i < COLD * 16; i++) ((void (*)(void))(mc_stubs + 64 * i))();
    for (size_t i = 0; i < sizeof big; i += 64) acc += ((volatile char *)big)[i];
    u64 t0 = tick();
    if (f) { @TCALL@
      if (USE) for (int b = 0; b < NB; b++) if (B[b].dir & 2) acc += use(tp[b] + v * tstride[b], B[b].len(s) * B[b].esz); }
    sum += tick() - t0;
  }
  sink = acc;
  return sum;
}
#endif
static __attribute__((noinline)) void loop0(u64 reps) {
  for (u64 r = 0; r < reps; r++) { u64 v = r & (K - 1); (void)v;
    @RESTORE@
    __asm__ volatile("" ::: "memory"); }
}
static mc_t samp(int i, u64 reps) {
  mc_t a, b, d; int tries = 0;
  do { mc_read(&a); if (i < 0) loop0(reps); else loop(implfn[i], reps); mc_read(&b); mc_sub(&d, &a, &b); } while (d.ecyc && ++tries < 5 && (mc_settle(), 1));
  return d;
}
static int64_t draw(void) {           /* one size of the --dist mix */
  double u = unit(); int i = 0;
  while (i < NMIX - 1 && u >= MIX[i].upto) i++;
  return MIX[i].lo + (int64_t)(rnd() % (u64)(MIX[i].hi - MIX[i].lo + 1));
}
static void args(int mix) {
  for (int v = 0; v < KV; v++) {
    if (mix) { int64_t d = draw(); for (int i = 0; i < NS; i++) if (S[i].issize) sv[i] = (u64)clampsize(i, d); derive(1); }
    for (int b = 0; b < NB; b++) { R[b].bytes = B[b].len(sv) * B[b].esz; R[b].in = tm_[b] + (v & (K - 1)) * tstride[b]; }
    for (int i = 0; i < NS; i++) scalar(i, 0);
    memcpy(tsv + v * (NS + 1), sv, NS * 8);
  }
}
static int timing(int64_t n, int rounds, double ns) {
  int mix = n < 0; if (mix) n = MIXHI;
  size_t tot = 0;
  for (int i = 0; i < NS; i++) if (S[i].open) S[i].hi = 1ll << 40;
  for (int i = 0; i < NS; i++) if (S[i].issize) sv[i] = (u64)clampsize(i, n);
  derive(1);
  for (int b = 0; b < NB; b++) tot += tbytes[b] = B[b].len(sv) * B[b].esz;
  for (K = 64; K > 2 && tot * K > 49152; K >>= 1);       /* many inputs, so the branch predictor cannot learn one */
  if (tot > 49152) K = 1;
  KV = mix ? 8192 : K;                                   /* a mix: so many random sizes that no predictor learns the order */
  for (int b = 0; b < NB; b++) {
    tstride[b] = (tbytes[b] + 191) & ~(size_t)127;
    char *m = mmap(0, tstride[b] * K + 2 * page, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    char *c = mmap(0, tstride[b] * K + 2 * page, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (m == MAP_FAILED || c == MAP_FAILED) { perror("mmap"); return 3; }
    tp[b] = m + 128 * (3 * b + 1); tm_[b] = c + 128 * (3 * b + 1);
  }
  tsv = calloc(KV, (NS + 1) * 8);
  intime = 1;
  for (int v = 0; v < K; v++)
    for (int b = 0; b < NB; b++) { R[b].bytes = tbytes[b]; R[b].in = tm_[b] + v * tstride[b]; fill(b, R[b].in, tbytes[b], 0); memcpy(tp[b] + v * tstride[b], R[b].in, tbytes[b]); }
  args(mix);
  alarm(120);
  u64 reps = 1;
  for (;; reps *= 2) { u64 best = ~0ull; for (int k = 0; k < 3; k++) for (int i = 0; i < NI; i++) { cur = i; impl = IMPL[i]; mc_t d = samp(i, reps); if (d.ns < best) best = d.ns; } if (best >= ns || reps >> 30) break; }
  if (reps < (u64)KV) reps = KV;
  printf("TIME n %lld pmc %d reps %llu K %d\n", (long long)(mix ? -1 : n), mc_pmc, (unsigned long long)reps, K);
  for (int r = 0; r < rounds; r++) {
    if (mix) args(1);                  /* new order each round: the predictor must not know it */
    int ord[NI + 1]; for (int i = 0; i <= NI; i++) ord[i] = i - 1;
    for (int i = NI; i > 0; i--) { int k = rnd() % (i + 1), x = ord[i]; ord[i] = ord[k]; ord[k] = x; }
    for (int i = 0; i <= NI; i++) { if (ord[i] >= 0) { cur = ord[i]; impl = IMPL[cur]; } mc_t d = samp(ord[i], reps); if (!d.ecyc) printf("s %d %d %llu %llu %llu\n", r, ord[i], (unsigned long long)d.ns, (unsigned long long)d.cyc, (unsigned long long)d.ins); }
  }
#if COLD
  if (!mix) {
    u64 n0 = mc_ns(), c0 = tick(); while (mc_ns() - n0 < 2000000) ;
    double per = (double)(mc_ns() - n0) / (double)(tick() - c0);
    for (int r = 0; r < 12; r++)
      for (int i = 0; i <= NI; i++) { int k = (i + r) % (NI + 1) - 1; if (k >= 0) { cur = k; impl = IMPL[k]; } printf("c %d %.2f\n", k, (double)coldloop(k < 0 ? 0 : implfn[k], CREP) * per / CREP); }
  }
#endif
  return 0;
}
int main(int argc, char **argv) {     /* mode lib0 .. libN args */
  page = sysconf(_SC_PAGESIZE); rs ^= strtoull(argv[2], 0, 0) * 0x9E3779B97F4A7C15ull; if (!rs) rs = 1;
  for (int i = 0; i < NI; i++) {
    char *at = strrchr(argv[3 + i], '|'); if (at) *at++ = 0;       /* library|symbol; an empty library is this program */
    void *h = dlopen(*argv[3 + i] ? argv[3 + i] : 0, RTLD_NOW | RTLD_LOCAL);
    if (!h || !(implfn[i] = dlsym(h, at))) { printf("LOAD %s %s\n", IMPL[i], dlerror()); return 5; }
  }
  stack_t ss = {.ss_sp = malloc(1 << 18), .ss_size = 1 << 18}; sigaltstack(&ss, 0);
  struct sigaction sa; memset(&sa, 0, sizeof sa); sa.sa_sigaction = onsig; sa.sa_flags = SA_SIGINFO | SA_ONSTACK;
  int sg[] = {SIGSEGV, SIGBUS, SIGILL, SIGFPE, SIGTRAP, SIGALRM}; for (int i = 0; i < 6; i++) sigaction(sg[i], &sa, 0);
  char **a = argv + 3 + NI;
  if (getenv("MC_ALARM")) limit = atoi(getenv("MC_ALARM"));
  if (!strcmp(argv[1], "fuzz")) { int r = fuzz(strtoull(a[0], 0, 0), a[1]); return r; }
  mc_init();
  for (char *q = strtok(a[0], ","); q; q = strtok(0, ",")) { int r = timing(atoll(q), atoi(a[1]), atof(a[2])); if (r) return r; }
  return 0;
}
'''
