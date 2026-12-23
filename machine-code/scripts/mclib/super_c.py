"""The C text of `mc super`: a search over short A64 integer sequences, and a checker that runs the real words."""

COMMON = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
#include <stdatomic.h>
#include <time.h>
#include <unistd.h>
typedef uint64_t u64; typedef int64_t i64;
@GEN@
#define M (W == 64 ? ~0ull : 0xffffffffull)
static inline u64 ext(int i, u64 x) {          /* a raw number -> what the register holds for this argument type */
  int w = AW[i];
  if (w == 64) return x;
  x &= (1ull << w) - 1;
  return (AS[i] && x >> (w - 1) ? x | ~0ull << w : x) & M;
}
static inline u64 rnd(u64 *s) { *s ^= *s << 13; *s ^= *s >> 7; *s ^= *s << 17; return *s * 0x2545F4914F6CDD1Dull; }
static int draw(u64 *s, u64 *v) {              /* edges, small numbers, few bits set, any bits; inside the ranges and --pre */
  for (int t = 0; t < 4000000; t++) {
    for (int i = 0; i < NA; i++) {
      u64 r = rnd(s), x = rnd(s);
      switch (r & 7) {
        case 0: x = (r >> 8 & 7) - 3; break;
        case 1: x = (1ull << (r >> 8 & 63)) + (r >> 16 & 3) - 1; break;
        case 2: x &= rnd(s) & rnd(s); break;
        case 3: x |= rnd(s) | rnd(s); break;
        case 4: if (i) { x = v[0] + (r >> 8 & 7) - 3; break; }       /* near the first argument: compares */
        default: x >>= r >> 8 & 63;
      }
      if (AR[i]) x = ALO[i] + (x % (AHI[i] - ALO[i] + 1 ? AHI[i] - ALO[i] + 1 : 1));
      v[i] = ext(i, x);
    }
    if (pre(v)) return 1;
  }
  return 0;
}
"""

SEARCH = COMMON + r"""
enum { ADD, SUB, AND, ORR, EOR, BIC, ORN, EON, MUL, UMULH, SMULH, LSLV, LSRV, ASRV, RORV, UDIV, MADD, MSUB, EXTR,
       LSLI, LSRI, ASRI, RORI, ADDI, SUBI, ANDI, ORRI, EORI, CLZ, RBIT, REV, REV16, CLS, UBFX, SBFX, MOVI, CSEL };
enum { ZR = 15, DF = 14 };
enum { EQ, NE, LO, HS, LT, GE };
typedef struct { uint8_t code, a, b, c, d, k, t, kind, cost, lat; uint16_t uses; u64 imm; } Op;
#define T 20
static u64 X[T][16], Y[T];
static inline u64 sx(u64 x) { return W == 64 ? x : (u64)(i64)(int32_t)x; }
static inline u64 ror(u64 x, int k) { return k ? (x >> k | x << (W - k)) & M : x; }
static inline u64 shf(u64 x, int t, int k) { return !k ? x : t == 0 ? x << k & M : t == 1 ? x >> k : t == 2 ? (u64)((i64)sx(x) >> k) & M : ror(x, k); }
static inline u64 ev(const Op *o, const u64 *v) {
  u64 a = v[o->a], b = v[o->b], r;
  switch (o->code) {
    case ADD: r = a + shf(b, o->t, o->k); break;
    case SUB: r = a - shf(b, o->t, o->k); break;
    case AND: r = a & shf(b, o->t, o->k); break;
    case ORR: r = a | shf(b, o->t, o->k); break;
    case EOR: r = a ^ shf(b, o->t, o->k); break;
    case BIC: r = a & ~shf(b, o->t, o->k); break;
    case ORN: r = a | ~shf(b, o->t, o->k); break;
    case EON: r = a ^ ~shf(b, o->t, o->k); break;
    case MUL: r = a * b; break;
    case UMULH: r = (u64)((unsigned __int128)a * b >> 64); break;
    case SMULH: r = (u64)((__int128)(i64)a * (i64)b >> 64); break;
    case LSLV: r = a << (b & (W - 1)); break;
    case LSRV: r = a >> (b & (W - 1)); break;
    case ASRV: r = (u64)((i64)sx(a) >> (b & (W - 1))); break;
    case RORV: r = ror(a, b & (W - 1)); break;
    case UDIV: r = b ? a / b : 0; break;
    case MADD: r = v[o->c] + a * b; break;
    case MSUB: r = v[o->c] - a * b; break;
    case EXTR: r = b >> o->k | a << (W - o->k); break;
    case LSLI: r = a << o->k; break;
    case LSRI: r = a >> o->k; break;
    case ASRI: r = (u64)((i64)sx(a) >> o->k); break;
    case RORI: r = ror(a, o->k); break;
    case ADDI: r = a + o->imm; break;
    case SUBI: r = a - o->imm; break;
    case ANDI: r = a & o->imm; break;
    case ORRI: r = a | o->imm; break;
    case EORI: r = a ^ o->imm; break;
    case CLZ: r = a ? __builtin_clzll(a) - (64 - W) : W; break;
    case RBIT: r = __builtin_bitreverse64(a) >> (64 - W); break;
    case REV: r = __builtin_bswap64(a) >> (64 - W); break;
    case REV16: r = (a & 0x00ff00ff00ff00ffull) << 8 | (a >> 8 & 0x00ff00ff00ff00ffull); break;
    case CLS: { u64 s = sx(a); s ^= (u64)((i64)s >> 63); r = (s ? __builtin_clzll(s) : 64) - 1 - (64 - W); break; }
    case UBFX: r = a >> o->k & ((1ull << o->t) - 1); break;
    case SBFX: r = (u64)((i64)(a << (64 - o->k - o->t)) >> (64 - o->t)); break;
    case MOVI: r = o->imm; break;
    default: {
      u64 y = o->kind & 1 ? o->imm : b, p, q; int c;
      if (o->kind & 2) c = (a & y) == 0, c ^= o->t;
      else switch (o->t) { case EQ: c = a == y; break; case NE: c = a != y; break; case LO: c = a < y; break; case HS: c = a >= y; break;
                           case LT: c = (i64)sx(a) < (i64)sx(y); break; default: c = (i64)sx(a) >= (i64)sx(y); }
      p = o->c == DF ? a - y : v[o->c]; q = o->d == DF ? a - y : v[o->d];
      q = o->k == 0 ? q : o->k == 1 ? q + 1 : o->k == 2 ? ~q : -q;
      r = c ? p : q;
    }
  }
  return r & M;
}

/* every instruction over the values 0 .. n-1 */
static Op *G; static int ng, capg;
static void put(Op o) {
  o.uses = o.code == MOVI ? 0 : 1 << o.a | (o.code < LSLI || (o.code == CSEL && !(o.kind & 1)) ? 1 << o.b : 0) |
           (o.code == MADD || o.code == MSUB || o.code == CSEL ? 1 << o.c : 0) | (o.code == CSEL ? 1 << o.d : 0);
  o.uses &= 0x3fff; if (!o.cost) o.cost = 1; if (!o.lat) o.lat = 1;
  if (ng == capg) G = realloc(G, (capg = capg ? 2 * capg : 4096) * sizeof *G);
  G[ng++] = o;
}
static void sel(int n, int kind, int a, int b, u64 imm, int extra) {
  int P[18], np = 0, conds = kind & 2 ? 2 : 6;
  for (int i = 0; i < n; i++) P[np++] = i;
  P[np++] = ZR; if (!(kind & 2) && !extra) P[np++] = DF;
  for (int t = 0; t < conds; t++)
    for (int i = 0; i < np; i++)
      for (int j = 0; j < np; j++)
        for (int k = 0; k < 4; k++) {
          if (!k && (P[i] == P[j] || t & 1)) continue;
          if (P[i] == DF && P[j] == DF && !k) continue;
          if (kind == 1 && !imm && (P[i] == DF || P[j] == DF)) continue;
          put((Op){.code = CSEL, .a = a, .b = b, .c = P[i], .d = P[j], .k = k, .t = t, .kind = kind, .imm = imm, .cost = 2, .lat = 2});
        }
}
static int byc(const void *a, const void *b) { const Op *x = a, *y = b; return x->cost != y->cost ? x->cost - y->cost : x->lat != y->lat ? x->lat - y->lat : x->code - y->code; }
static Op *gen(int n, int *cnt) {
  G = 0; ng = capg = 0;
  for (int i = 0; i < NMOV; i++) put((Op){.code = MOVI, .imm = CMOV[i]});
  for (int a = 0; a < n; a++) {
    for (int k = 1; k < W; k++) for (int c = LSLI; c <= RORI; c++) put((Op){.code = c, .a = a, .k = k});
    for (int i = 0; i < NADD; i++) { put((Op){.code = ADDI, .a = a, .imm = CADD[i]}); put((Op){.code = SUBI, .a = a, .imm = CADD[i]}); }
    for (int i = 0; i < NLOG; i++) for (int c = ANDI; c <= EORI; c++) put((Op){.code = c, .a = a, .imm = CLOG[i]});
    for (int c = CLZ; c <= CLS; c++) put((Op){.code = c, .a = a});
    static const int uw[] = {1, 4, 5, 6, 8, 16, 32}, sw[] = {1, 8, 16, 32};
    for (int i = -1; i < NSH; i++) {
      int l = i < 0 ? 0 : SH[i];
      for (int j = 0; j < 7; j++) if (l + uw[j] < W) put((Op){.code = UBFX, .a = a, .k = l, .t = uw[j]});
      for (int j = 0; j < 4; j++) if (l + sw[j] < W) put((Op){.code = SBFX, .a = a, .k = l, .t = sw[j]});
    }
    for (int i = 0; i < NSH; i++) {              /* neg and mvn of a shifted value */
      put((Op){.code = SUB, .a = ZR, .b = a, .k = SH[i], .lat = 2}); put((Op){.code = ORN, .a = ZR, .b = a, .k = SH[i], .lat = 2});
      put((Op){.code = SUB, .a = ZR, .b = a, .k = SH[i], .t = 1, .lat = 2});
    }
    put((Op){.code = SUB, .a = ZR, .b = a}); put((Op){.code = ORN, .a = ZR, .b = a});
    for (int b = 0; b < n; b++) {
      for (int c = ADD; c <= EON; c++) {
        if (a == b && (c == SUB || c == AND || c == ORR || c == EOR || c == BIC || c == ORN || c == EON || c == ADD)) goto shifted;
        if (!(a > b && (c == ADD || c == AND || c == ORR || c == EOR || c == EON))) put((Op){.code = c, .a = a, .b = b});
      shifted:
        for (int i = 0; i < NSH; i++)
          for (int t = 0; t < (c <= SUB ? 3 : 4); t++)
            if (t < 2 || SH[i] == W - 1 || (t == 3 && SH[i] % 8 == 0)) put((Op){.code = c, .a = a, .b = b, .k = SH[i], .t = t, .lat = 2});
      }
      if (a <= b) { put((Op){.code = MUL, .a = a, .b = b, .lat = 3}); if (W == 64) { put((Op){.code = UMULH, .a = a, .b = b, .lat = 3}); put((Op){.code = SMULH, .a = a, .b = b, .lat = 3}); } }
      if (a != b) {
        for (int c = LSLV; c <= RORV; c++) put((Op){.code = c, .a = a, .b = b});
        put((Op){.code = UDIV, .a = a, .b = b, .lat = 7});
        for (int i = 0; i < NSH; i++) put((Op){.code = EXTR, .a = a, .b = b, .k = SH[i]});
      }
      for (int c = 0; a <= b && c < n; c++) { put((Op){.code = MADD, .a = a, .b = b, .c = c, .lat = 3}); put((Op){.code = MSUB, .a = a, .b = b, .c = c, .lat = 3}); }
      if (a != b) { sel(n, 0, a, b, 0, 0); if (a < b) sel(n, 2, a, b, 0, 0); }
    }
    for (int i = 0; i < NCMP; i++) sel(n, 1, a, 0, CCMP[i], 0);
    for (int i = 0; i < NTST; i++) sel(n, 3, a, 0, CTST[i], 0);
  }
  qsort(G, ng, sizeof *G, byc);
  *cnt = ng; return G;
}
#define NMAX 9
static Op *L[NMAX]; static int nL[NMAX];
static Op *F[NMAX][3][64]; static int nF[NMAX][3][64];       /* last instruction: uses every result in the mask; by values, cost, mask */

/* one more instruction for free: the values from which one invertible instruction makes the target */
typedef struct { u64 v[T]; Op o; int next; } Goal;
static Goal *Q; static int nq, *qh; static uint8_t bloom[1 << 16];
static int inverse(const Op *o, const u64 *v, u64 y, int h, u64 *x) {
  u64 b;
  switch (o->code) {
    case ADD: case SUB: case EOR: case EON:
      if (o->a == h && o->b != h) { b = shf(v[o->b], o->t, o->k); *x = o->code == ADD ? y - b : o->code == SUB ? y + b : o->code == EOR ? y ^ b : ~(y ^ b); break; }
      if (o->b == h && o->a != h && !o->k) { b = v[o->a]; *x = o->code == ADD ? y - b : o->code == SUB ? b - y : o->code == EOR ? y ^ b : ~(y ^ b); break; }
      return 0;
    case ORN: if (o->a != ZR || o->k) return 0; *x = ~y; break;
    case RORI: *x = ror(y, (W - o->k) & (W - 1)); break;
    case ADDI: *x = y - o->imm; break;
    case SUBI: *x = y + o->imm; break;
    case EORI: *x = y ^ o->imm; break;
    case RBIT: case REV: *x = ev(&(Op){.code = o->code, .a = 0}, &y); break;
    default: return 0;
  }
  *x &= M; return 1;
}
static void goals(void) {
  int n; Op *g = gen(NA + 1, &n);
  Q = malloc(sizeof *Q * (n + 1)); qh = malloc(65536 * sizeof *qh); memset(qh, -1, 65536 * sizeof *qh);
  for (int i = 0; i < n; i++) {
    if (!(g[i].uses >> NA & 1) || g[i].cost != 1) continue;
    Goal q = {.o = g[i]}; int ok = 1;
    for (int t = 0; t < T && ok; t++) ok = inverse(&g[i], X[t], Y[t], NA, &q.v[t]);
    if (!ok) continue;
    unsigned h = q.v[0] * 0x9E3779B97F4A7C15ull >> 48;
    q.next = qh[h]; bloom[h] = 1; Q[nq] = q; qh[h] = nq++;
  }
}

typedef struct { Op o[6]; int n, lat, cost; } Sol;
static Sol best[512]; static int nsol; static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static atomic_int stop, nextop; static atomic_ullong tried; static int budget, withgoals, CW = 100, LW = 1;      /* rank: instructions first, or latency first (--fast) */
static int lat(const Sol *s) {
  int r[16] = {0}, m = 0;
  for (int i = 0; i < s->n; i++) { int t = 0; for (int k = 0; k < 14; k++) if (s->o[i].uses >> k & 1 && r[k] > t) t = r[k]; r[NA + i] = m = t + s->o[i].lat; }
  return m;
}
static void found(const Op *ops, int n, const Op *last) {
  Sol s = {.n = n}; memcpy(s.o, ops, n * sizeof *ops);
  if (last) { Op o = *last; if (o.a == NA) o.a = NA + n - 1; if (o.b == NA) o.b = NA + n - 1; o.uses = (o.uses & ((1 << NA) - 1)) | 1 << (NA + n - 1); s.o[s.n++] = o; }
  u64 sd = 0x1234567, v[16] = {0};
  for (int t = 0; t < 5000; t++) {
    if (!draw(&sd, v)) break;
    for (int i = 0; i < s.n; i++) v[NA + i] = ev(&s.o[i], v);
    if ((v[NA + s.n - 1] ^ spec(v)) & CARE) return;
  }
  for (int i = 0; i < s.n; i++) s.cost += s.o[i].cost;
  s.lat = lat(&s);
  pthread_mutex_lock(&mu);
  if (nsol < 512) best[nsol++] = s;
  else { int w = 0; for (int i = 1; i < 512; i++) if (best[i].cost * CW + best[i].lat * LW > best[w].cost * CW + best[w].lat * LW) w = i; if (s.cost * CW + s.lat * LW < best[w].cost * CW + best[w].lat * LW) best[w] = s; }
  pthread_mutex_unlock(&mu);
}
typedef struct { u64 h[1 << 15]; unsigned g[1 << 15], gen; } Set;
static void dfs(u64 v[T][16], Op *ops, int depth, int left, unsigned unused, Set *sets, int from, int to) {
  int n = NA + depth;
  if (left <= 2)                                  /* finish here */
    for (int c = left; c <= left; c++) {
      unsigned m = unused >> NA; if (m > 63) return;
      const Op *f = F[n][c][m]; int k = nF[n][c][m]; const int one = depth == 0;
      const u64 *v0 = v[0]; const u64 y0 = Y[0] & CARE;
      for (int i = one ? from : 0; i < (one && to < k ? to : k); i++) {
        u64 x = ev(&f[i], v0);
        if ((x & CARE) == y0) {
          int t = 1; while (t < T && !((ev(&f[i], v[t]) ^ Y[t]) & CARE)) t++;
          if (t == T) { ops[depth] = f[i]; found(ops, depth + 1, 0); }
        }
        if (withgoals) {
          unsigned h = x * 0x9E3779B97F4A7C15ull >> 48;
          if (bloom[h]) for (int q = qh[h]; q >= 0; q = Q[q].next) {
            int t = 0; while (t < T && ev(&f[i], v[t]) == Q[q].v[t]) t++;
            if (t == T) { ops[depth] = f[i]; found(ops, depth + 1, &Q[q].o); }
          }
        }
      }
      atomic_fetch_add_explicit(&tried, k, memory_order_relaxed);
    }
  if (left < 2) return;
  Set *S = &sets[depth]; S->gen++;
  for (int i = depth ? 0 : from; i < (depth ? nL[n] : to < nL[n] ? to : nL[n]); i++) {
    const Op *o = &L[n][i];
    if (o->cost >= left) break;
    if (atomic_load_explicit(&stop, memory_order_relaxed)) return;
    unsigned un = (unused & ~o->uses) | 1u << n;
    if (__builtin_popcount(un) > 1 + left - o->cost) continue;
    if (depth && !(o->uses >> (n - 1) & 1) && memcmp(o, &ops[depth - 1], sizeof *o) < 0) continue;     /* two independent ones: one order */
    u64 h = 0; int same[16], ns = 0;
    for (int t = 0; t < T; t++) { u64 x = v[t][n] = ev(o, v[t]); h = (h ^ x) * 0x9E3779B97F4A7C15ull; h ^= h >> 29; }
    for (int k = 0; k < n; k++) { int t = 0; while (t < T && v[t][k] == v[t][n]) t++; if (t == T) ns++; }
    (void)same; if (ns) continue;
    unsigned p = h & 32767; int dup = 0, full = 0;
    while (S->g[p] == S->gen) { if (S->h[p] == h) { dup = 1; break; } p = (p + 1) & 32767; if (++full > 64) break; }
    if (dup) continue;
    if (full <= 64) { S->g[p] = S->gen; S->h[p] = h; }
    ops[depth] = *o;
    dfs(v, ops, depth + 1, left - o->cost, un, sets, 0, 0);
  }
}
static void *worker(void *a) {
  (void)a; Set *sets = calloc(5, sizeof *sets); u64 v[T][16]; Op ops[6]; memcpy(v, X, sizeof v);
  int top = nL[NA] > nF[NA][1][0] + nF[NA][2][0] ? nL[NA] : nF[NA][1][0] + nF[NA][2][0];
  for (int k; (k = atomic_fetch_add(&nextop, 1)) * 4 < top && !stop; ) { memset(ops, 0, sizeof ops); dfs(v, ops, 0, budget, 0, sets, k * 4, k * 4 + 4); }
  free(sets); return 0;
}
static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec * 1e-9; }
static double deadline;
static void *clockw(void *a) { (void)a; for (;;) { usleep(20000); if (now() > deadline) { stop = 1; return 0; } } }

static const char *reg(int i, int dst) {
  static char b[8][8]; static int k; char *s = b[k++ & 7]; const char *w = W == 64 ? "x" : "w";
  if (i == ZR) sprintf(s, "%szr", w); else if (dst) sprintf(s, "%s0", w); else sprintf(s, "%s%d", w, i < NA ? i : 8 + i - NA);
  return s;
}
static void show(const Op *o, int me, int last) {
  static const char *nm[] = {"add", "sub", "and", "orr", "eor", "bic", "orn", "eon", "mul", "umulh", "smulh", "lsl", "lsr", "asr", "ror", "udiv", "madd", "msub", "extr",
                             "lsl", "lsr", "asr", "ror", "add", "sub", "and", "orr", "eor", "clz", "rbit", "rev", "rev16", "cls", "ubfx", "sbfx", "mov"};
  static const char *st[] = {"lsl", "lsr", "asr", "ror"}, *cn[] = {"eq", "ne", "lo", "hs", "lt", "ge"}, *cs[] = {"csel", "csinc", "csinv", "csneg"};
  const char *d = reg(me, last), *a = reg(o->a, 0);
  if (o->code == CSEL) {
    int df = o->c == DF || o->d == DF; const char *t = reg(me, 0), *c = o->kind & 2 ? (o->t ? "ne" : "eq") : cn[o->t];
    const char *p = o->c == DF ? t : reg(o->c, 0), *q = o->d == DF ? t : reg(o->d, 0);
    if (o->kind & 2) printf("tst %s, ", a); else if (df) printf("subs %s, %s, ", t, a); else printf("cmp %s, ", a);
    if (o->kind & 1) printf(o->kind & 2 ? "#0x%llx;" : "#%llu;", (unsigned long long)o->imm); else printf("%s;", reg(o->b, 0));
    printf("%s %s, %s, %s, %s;", cs[o->k], d, p, q, c); return;
  }
  if (o->code == MOVI) printf("mov %s, #0x%llx;", d, (unsigned long long)o->imm);
  else if (o->code <= EON) {
    if (o->a == ZR) printf("%s %s, %s", o->code == SUB ? "neg" : "mvn", d, reg(o->b, 0)); else printf("%s %s, %s, %s", nm[o->code], d, a, reg(o->b, 0));
    if (o->k) printf(", %s #%d", st[o->t], o->k);
    printf(";");
  } else if (o->code <= UDIV) printf("%s %s, %s, %s;", nm[o->code], d, a, reg(o->b, 0));
  else if (o->code <= MSUB) printf("%s %s, %s, %s, %s;", nm[o->code], d, a, reg(o->b, 0), reg(o->c, 0));
  else if (o->code == EXTR) printf("extr %s, %s, %s, #%d;", d, a, reg(o->b, 0), o->k);
  else if (o->code <= RORI) printf("%s %s, %s, #%d;", nm[o->code], d, a, o->k);
  else if (o->code <= EORI) printf(o->code <= SUBI ? "%s %s, %s, #%llu;" : "%s %s, %s, #0x%llx;", nm[o->code], d, a, (unsigned long long)o->imm);
  else if (o->code <= CLS) printf("%s %s, %s;", nm[o->code], d, a);
  else printf("%s %s, %s, #%d, #%d;", nm[o->code], d, a, o->k, o->t);
}
static int bysol(const void *a, const void *b) { const Sol *x = a, *y = b; int d = (x->cost - y->cost) * CW + (x->lat - y->lat) * LW; return d ? d : memcmp(x->o, y->o, sizeof x->o); }
int main(int argc, char **argv) {               /* max seconds threads fast */
  int fast = atoi(argv[4]); if (fast) CW = 1, LW = 100;
  int max = atoi(argv[1]), nt = atoi(argv[3]); double t0 = now(); deadline = t0 + atof(argv[2]);
  u64 s = 88172645463325252ull, pool[512][4]; int np = 0;
  while (np < 512 && draw(&s, pool[np])) np++;
  if (!np) { printf("NOINPUT\n"); return 0; }
  /* test inputs: outputs that are all different first, and a first one whose output is rare */
  int used[512] = {0}, k = 0;
  for (int pass = 0; pass < 2 && k < T; pass++)
    for (int i = np - 1; i >= 0 && k < T; i--) {
      if (used[i]) continue;
      u64 y = spec(pool[i]) & M; int dup = 0;
      for (int j = 0; j < k; j++) dup |= Y[j] == y;
      if (pass == 0 && (dup || y <= 1 || y == M)) continue;
      used[i] = 1; memcpy(X[k], pool[i], NA * 8); Y[k++] = y;
      if (pass == 0 && k >= T - 6) break;
    }
  for (int i = 0; k < T; i = (i + 1) % np) { memcpy(X[k], pool[i], NA * 8); Y[k++] = spec(pool[i]) & M; }
  for (int n = NA; n < NA + max && n < NMAX; n++) {
    L[n] = gen(n, &nL[n]);
    for (int c = 1; c <= 2; c++) for (unsigned m = 0; m < 1u << (n - NA) && m < 64; m++) {
      Op *f = malloc(nL[n] * sizeof *f + 1); int q = 0;
      for (int i = 0; i < nL[n]; i++) if (L[n][i].cost == c && !((m << NA) & ~L[n][i].uses)) f[q++] = L[n][i];
      F[n][c][m] = f; nF[n][c][m] = q;
    }
  }
  if (CARE == M) goals();
  pthread_t w; pthread_create(&w, 0, clockw, 0);
  int full = 0;
  for (budget = 1; budget <= max && (fast || !nsol) && !stop; budget++) {
    withgoals = budget == max && CARE == M; nextop = 0;
    pthread_t th[64]; for (int i = 0; i < nt; i++) pthread_create(&th[i], 0, worker, 0);
    for (int i = 0; i < nt; i++) pthread_join(th[i], 0);
    if (!stop) full = budget;
  }
  qsort(best, nsol, sizeof *best, bysol);
  printf("DONE %d %d %.2f %llu\n", full, (int)stop, now() - t0, (unsigned long long)tried);
  for (int i = 0, out = 0; i < nsol && out < 24; i++) {
    if (i && !memcmp(best[i].o, best[i - 1].o, sizeof best[i].o)) continue;
    printf("SOL %d %d ", best[i].cost, best[i].lat);
    for (int k = 0; k < best[i].n; k++) show(&best[i].o[k], NA + k, k == best[i].n - 1);
    printf("\n"); out++;
  }
  return 0;
}
"""

CHECK = COMMON + r"""
typedef u64 (*Fn)(u64, u64, u64, u64);
@PROTO@
static Fn FN[] = { @FNS@ };
static atomic_int bad[NF]; static atomic_ullong at; static u64 total, wrong[NF][4]; static int all;
static int one(u64 *v) {
  u64 y = spec(v) & CARE;
  for (int f = 0; f < NF; f++) if (!bad[f] && ((FN[f](v[0], v[1], v[2], v[3]) ^ y) & CARE & M)) { if (!atomic_exchange(&bad[f], 1)) memcpy(wrong[f], v, 32); }
  return 0;
}
static void *run(void *a) {
  u64 s = ((u64)(uintptr_t)a + 1) * 0x9E3779B97F4A7C15ull, v[4] = {0};
  for (;;) {
    u64 i = atomic_fetch_add(&at, 1 << 16), e = i + (1 << 16); if (i >= total) return 0; if (e > total) e = total;
    for (; i < e; i++) {
      if (all) { u64 r = i; for (int k = 0; k < NA; k++) { u64 c = AHI[k] - ALO[k] + 1; v[k] = ext(k, ALO[k] + r % c); r /= c; } if (!pre(v)) continue; }
      else if (!draw(&s, v)) return 0;
      one(v);
    }
  }
}
int main(int argc, char **argv) {
  total = strtoull(argv[1], 0, 0); all = atoi(argv[2]); int nt = atoi(argv[3]); pthread_t t[64];
  for (int i = 0; i < nt; i++) pthread_create(&t[i], 0, run, (void *)(uintptr_t)i);
  for (int i = 0; i < nt; i++) pthread_join(t[i], 0);
  for (int f = 0; f < NF; f++) { printf("F %d", (int)bad[f]); for (int k = 0; k < NA; k++) printf(" 0x%llx", (unsigned long long)wrong[f][k]); printf("\n"); }
  return 0;
}
"""

NEON = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#include <pthread.h>
#include <stdatomic.h>
#include <time.h>
#include <arm_neon.h>
typedef uint64_t u64; typedef uint8x16_t V;
@GEN@
enum { ADD, AND, ORR, EOR, CMEQ, CMTST, UMAX, UMIN, SMAX, SMIN, UQADD, SQADD, UABD, UHADD, URHADD, MUL, LASTCOMM = MUL,
       SUB, BIC, ORN, CMHI, CMHS, CMGT, CMGE, UQSUB, SQSUB, UHSUB, USHL, SSHL,
       BCAX1, BCAX2, BCAX3, EOR3, SHL, USHR, SSHR, NEG, ABS, MVN, CNT, RBIT, CLZ, CLS, TBL };
static const char *nm[] = {"add", "and", "orr", "eor", "cmeq", "cmtst", "umax", "umin", "smax", "smin", "uqadd", "sqadd", "uabd", "uhadd", "urhadd", "mul",
  "sub", "bic", "orn", "cmhi", "cmhs", "cmgt", "cmge", "uqsub", "sqsub", "uhsub", "ushl", "sshl", "bcax", "bcax", "bcax", "eor3", "shl", "ushr", "sshr", "neg", "abs", "mvn", "cnt", "rbit", "clz", "cls", "tbl"};
static const uint8_t latof[] = {2,2,2,2,2,2,2,2,2,2,3,3,3,2,2,3, 2,2,2,2,2,2,2,3,3,2,2,2, 2,2,2,2, 2,2,2,2,3,2,2,2,2,2, 2};
#define K 64                     /* constants are operands K + value */
typedef struct { uint8_t code, k; uint16_t a, b; } Op;      /* k: the constant of the 3-input forms */
static V C[256];
static uint8_t IN[NA][65536], YB[65536]; static int NT, NV;        /* all inputs */
static int order[16];                                             /* vectors with the rarest results first */
static inline V ev(int c, V a, V b, V k) {
  switch (c) {
    case ADD: return vaddq_u8(a, b); case AND: return vandq_u8(a, b); case ORR: return vorrq_u8(a, b); case EOR: return veorq_u8(a, b);
    case CMEQ: return vceqq_u8(a, b); case CMTST: return vtstq_u8(a, b); case UMAX: return vmaxq_u8(a, b); case UMIN: return vminq_u8(a, b);
    case SMAX: return (V)vmaxq_s8((int8x16_t)a, (int8x16_t)b); case SMIN: return (V)vminq_s8((int8x16_t)a, (int8x16_t)b);
    case UQADD: return vqaddq_u8(a, b); case SQADD: return (V)vqaddq_s8((int8x16_t)a, (int8x16_t)b); case UABD: return vabdq_u8(a, b);
    case UHADD: return vhaddq_u8(a, b); case URHADD: return vrhaddq_u8(a, b); case MUL: return vmulq_u8(a, b);
    case SUB: return vsubq_u8(a, b); case BIC: return vbicq_u8(a, b); case ORN: return vornq_u8(a, b); case CMHI: return vcgtq_u8(a, b); case CMHS: return vcgeq_u8(a, b);
    case CMGT: return vcgtq_s8((int8x16_t)a, (int8x16_t)b); case CMGE: return vcgeq_s8((int8x16_t)a, (int8x16_t)b);
    case UQSUB: return vqsubq_u8(a, b); case SQSUB: return (V)vqsubq_s8((int8x16_t)a, (int8x16_t)b); case UHSUB: return vhsubq_u8(a, b);
    case USHL: case SHL: case USHR: return vshlq_u8(a, (int8x16_t)b); case SSHL: case SSHR: return (V)vshlq_s8((int8x16_t)a, (int8x16_t)b);
    case BCAX1: return vbcaxq_u8(k, a, b); case BCAX2: return vbcaxq_u8(a, b, k); case BCAX3: return vbcaxq_u8(a, k, b); case EOR3: return veor3q_u8(a, b, k);
    case NEG: return (V)vnegq_s8((int8x16_t)a); case ABS: return (V)vabsq_s8((int8x16_t)a); case MVN: return vmvnq_u8(a); case CNT: return vcntq_u8(a);
    case RBIT: return vrbitq_u8(a); case CLZ: return vclzq_u8(a); default: return (V)vclsq_s8((int8x16_t)a);
  }
}
static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec * 1e-9; }
static double deadline; static atomic_int stop, nextop; static atomic_ullong tried; static int budget, fast, CW = 100, LW = 1;
typedef struct { Op o[6]; uint8_t tab[64]; int n, lat, regs, ops; } Sol;       /* ops: vector slots. A table of 3 or 4 registers takes 2 or 3 */
static Sol best[512]; static int nsol; static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static int rank(const Sol *s) { return (s->ops * CW + s->lat * LW) * 16 + s->regs; }        /* then: fewer constant registers */
static int is3(int c) { return c >= BCAX1 && c <= EOR3; }
static int shim(int c) { return c == SHL || c == USHR || c == SSHR; }
static int zeroform(const Op *o) { return o->b == K && (o->code == CMEQ || o->code == CMGT || o->code == CMGE); }
static void keep(Sol s) {
  int r[16] = {0}; uint8_t cs[256] = {0}; s.lat = s.regs = s.ops = 0;
  for (int i = 0; i < s.n; i++) {
    Op *o = &s.o[i]; int t = 0;
    if (o->a < K && r[o->a] > t) t = r[o->a]; if (o->code < NEG && o->b < K && r[o->b] > t) t = r[o->b];
    s.ops += o->code == TBL && o->b > 2 ? o->b - 1 : 1;
    r[NA + i] = t + (o->code == TBL && o->b > 2 ? 4 : latof[o->code]); if (r[NA + i] > s.lat) s.lat = r[NA + i];
    if (o->code == TBL) s.regs += o->b;
    else { if (o->a >= K && !cs[o->a - K]++) s.regs++; if (o->code < SHL && o->b >= K && !zeroform(o) && !cs[o->b - K]++) s.regs++; if (is3(o->code) && !cs[o->k]++) s.regs++; }
  }
  pthread_mutex_lock(&mu);
  if (nsol < 512) best[nsol++] = s; else { int w = 0; for (int i = 1; i < 512; i++) if (rank(&best[i]) > rank(&best[w])) w = i; if (rank(&s) < rank(&best[w])) best[w] = s; }
  pthread_mutex_unlock(&mu);
}
static uint8_t val(const Op *o, int n, int t, const uint8_t *tab) {      /* scalar replay: any input */
  uint8_t v[16]; for (int i = 0; i < NA; i++) v[i] = IN[i][t];
  for (int i = 0; i < n; i++) if (o[i].code == TBL) v[NA + i] = v[o[i].a] < 16 * o[i].b ? tab[v[o[i].a]] : 0; else v[NA + i] = vgetq_lane_u8(ev(o[i].code, o[i].a >= K ? C[o[i].a - K] : vdupq_n_u8(v[o[i].a]), o[i].code >= NEG ? C[0] : o[i].b >= K ? C[o[i].b - K] : vdupq_n_u8(v[o[i].b]), C[o[i].k]), 0);
  return v[NA + n - 1];
}
static int last; static void *YT; static V *TV[NA], *TY, *TG[8]; static Op GO[8]; static int ng;   /* TG: values from which one more instruction, GO, makes the result */

static Op *L[8], *F[8][32]; static int nL[8], nF[8][32];
static Op *gen(int n, int *cnt, const int *cs, int nc) {
  int cap = 1 << 16, m = 0; Op *g = malloc(cap * sizeof *g);
#define PUT(...) do { if (m == cap) g = realloc(g, (cap *= 2) * sizeof *g); g[m++] = (Op){__VA_ARGS__}; } while (0)
  for (int a = 0; a < n; a++) {
    for (int c = NEG; c <= CLS; c++) PUT(c, 0, a, 0);
    for (int k = 1; k < 8; k++) { PUT(SHL, 0, a, K + k); PUT(USHR, 0, a, K + (uint8_t)-k); PUT(SSHR, 0, a, K + (uint8_t)-k); }
    for (int b = 0; b < n; b++) if (a != b) for (int c = 0; c <= SSHL; c++) if (c > LASTCOMM || a < b) PUT(c, 0, a, b);
    for (int b = 0; b < n; b++) if (a != b) for (int i = 0; i < nc; i++) for (int c = BCAX1; c <= EOR3; c++) if (c != EOR3 || a < b) PUT(c, cs[i], a, b);
    for (int i = 0; i < nc; i++)
      for (int c = 0; c <= SSHL; c++) {
        int k = cs[i]; if ((c == SUB || c == USHL || c == SSHL) && k && c != SUB) { PUT(c, 0, K + k, a); continue; }
        if (c == SUB) { PUT(c, 0, K + k, a); continue; }                          /* v - k is add */
        if (c == BIC) { PUT(c, 0, K + k, a); continue; } if (c == ORN) { PUT(c, 0, K + k, a); continue; }
        if (c == CMHS || c == CMGE) { if (c == CMGE && !k) { PUT(c, 0, a, K); } continue; }   /* v >= k is v > k-1 */
        PUT(c, 0, a, K + k); if (c > LASTCOMM) PUT(c, 0, K + k, a);
      }
  }
  *cnt = m; return g;
}
static inline V opnd(int x, V (*v)[16], int t) { return x >= K ? C[x - K] : v[x][t]; }
/* subsets and supersets of the wanted mask, for a last orr / and of two masks */
typedef struct { uint8_t y[256]; Op o[3]; int n; } Part;
#define PMAX 6000
static Part *Pa[2]; static int np_[2]; static atomic_int full_[2];
static void part(int w, const Op *ops, int n, V (*v)[16], const Op *f) {
  Part q = {.n = n + 1}; memcpy(q.o, ops, n * sizeof *ops); q.o[n] = *f;
  for (int t = 0; t < 16; t++) vst1q_u8(q.y + 16 * t, ev(f->code, opnd(f->a, v, t), opnd(f->code >= NEG ? K : f->b, v, t), C[f->k]));
  int some = 0; for (int i = 0; i < 256; i++) some |= w ? q.y[i] != 255 : q.y[i] != 0;
  if (!some) return;
  u64 h = w + 1 + 16 * q.n; for (int i = 0; i < 256; i += 8) { u64 x; memcpy(&x, q.y + i, 8); h = (h ^ x) * 0x9E3779B97F4A7C15ull; h ^= h >> 29; }
  static _Atomic u64 seen[1 << 18]; if (atomic_exchange_explicit(&seen[h >> 46], h, memory_order_relaxed) == h) return;
  pthread_mutex_lock(&mu);
  int drop = 0;                                    /* keep the largest halves only: a smaller one of the same length never helps */
  for (int i = 0; i < np_[w] && !drop; ) {
    int in = 1, out = 1; Part *p = &Pa[w][i];
    for (int t = 0; t < 16 && (in || out); t++) { V a = vld1q_u8(q.y + 16 * t), b = vld1q_u8(p->y + 16 * t); if (w) { V x = a; a = b; b = x; } if (vmaxvq_u8(vbicq_u8(a, b))) in = 0; if (vmaxvq_u8(vbicq_u8(b, a))) out = 0; }
    if (in && p->n <= q.n) drop = 1; else if (out && q.n <= p->n) *p = Pa[w][--np_[w]]; else i++;
  }
  if (!drop && np_[w] < PMAX) Pa[w][np_[w]++] = q;
  pthread_mutex_unlock(&mu);
}
typedef struct { u64 h[1 << 16]; unsigned g[1 << 16], gen; } Set;
static void goal(Sol s, int g) {
  Op o = GO[g]; if (o.a == 99) o.a = NA + s.n - 1; if (o.b == 99) o.b = NA + s.n - 1; s.o[s.n++] = o;
  for (int j = 0; j < NT; j++) if (val(s.o, s.n, j, s.tab) != YB[j]) return;
  keep(s);
}
static void finish(V (*v)[16], Op *ops, int depth, unsigned unused) {
  int n = NA + depth; unsigned m = unused >> NA; const Op *f = F[n][m]; int k = nF[n][m];
  V y0 = TY[order[0]], y1 = TY[order[1]]; int o0 = order[0], o1 = order[1], parts = MASKS && budget <= 2, free1 = budget == last;
  for (int i = 0; i < k; i++) {
    const Op *o = &f[i]; V r = ev(o->code, opnd(o->a, v, o0), o->code >= NEG ? C[0] : opnd(o->b, v, o0), C[o->k]);
    if (vminvq_u8(vceqq_u8(r, y0)) == 255) {
      int t = 1; for (; t < 16; t++) { int q = order[t]; if (vminvq_u8(vceqq_u8(ev(o->code, opnd(o->a, v, q), o->code >= NEG ? C[0] : opnd(o->b, v, q), C[o->k]), TY[q])) != 255) break; }
      if (t == 16) { Sol s = {.n = depth + 1}; memcpy(s.o, ops, depth * sizeof *ops); s.o[depth] = *o; int bad = 0; for (int j = 0; j < NT && !bad; j++) bad = val(s.o, s.n, j, s.tab) != YB[j]; if (!bad) keep(s); }
    }
    if (free1) for (int g = 0; g < ng; g++) if (vminvq_u8(vceqq_u8(r, TG[g][o0])) == 255) {
      int t = 1; for (; t < 16; t++) { int q = order[t]; if (vminvq_u8(vceqq_u8(ev(o->code, opnd(o->a, v, q), o->code >= NEG ? C[0] : opnd(o->b, v, q), C[o->k]), TG[g][q])) != 255) break; }
      if (t == 16) { ops[depth] = *o; Sol s = {.n = depth + 1}; memcpy(s.o, ops, s.n * sizeof *ops); goal(s, g); }
    }
    if (parts) {
      if (vmaxvq_u8(vbicq_u8(r, y0)) == 0) { int t = 1; for (; t < 16; t++) { int q = order[t]; if (vmaxvq_u8(vbicq_u8(ev(o->code, opnd(o->a, v, q), o->code >= NEG ? C[0] : opnd(o->b, v, q), C[o->k]), TY[q]))) break; } if (t == 16) part(0, ops, depth, v, o); }
      if (vmaxvq_u8(vbicq_u8(y0, r)) == 0) { int t = 1; for (; t < 16; t++) { int q = order[t]; if (vmaxvq_u8(vbicq_u8(TY[q], ev(o->code, opnd(o->a, v, q), o->code >= NEG ? C[0] : opnd(o->b, v, q), C[o->k])))) break; } if (t == 16) part(1, ops, depth, v, o); }
    }
  }
  (void)y1; (void)o1;
  atomic_fetch_add_explicit(&tried, k, memory_order_relaxed);
}
static void table(V (*v)[16], Op *ops, int depth, int g) {     /* is the wanted byte a table of this value? */
  V *TY = g < 0 ? TV[0] : TG[g]; if (g < 0) TY = (V *)YT; int n = NA + depth - 1; int16_t map[64]; memset(map, -1, sizeof map); int hi = 0;
  for (int t = 0; t < 16; t++) {
    uint8_t x[16], y[16]; vst1q_u8(x, v[n][order[t]]); vst1q_u8(y, TY[order[t]]);
    for (int i = 0; i < 16; i++) { if (x[i] > 63) { if (y[i]) return; } else if (map[x[i]] < 0) { map[x[i]] = y[i]; if (y[i] && x[i] > hi) hi = x[i]; } else if (map[x[i]] != y[i]) return; }
  }
  Sol s = {.n = depth + 1}; memcpy(s.o, ops, depth * sizeof *ops); s.o[depth] = (Op){TBL, 0, n, hi / 16 + 1};
  for (int i = 0; i < 64; i++) s.tab[i] = map[i] < 0 ? 0 : map[i];
  if (g >= 0) { goal(s, g); return; }
  for (int j = 0; j < NT; j++) if (val(s.o, s.n, j, s.tab) != YB[j]) return;
  keep(s);
}
static void dfs(V (*v)[16], Op *ops, int depth, int left, unsigned unused, Set *sets, int from, int to) {
  int n = NA + depth;
  if (left == 1) { if (depth || !from) { finish(v, ops, depth, unused); if (unused >> NA == (depth ? 1u << (depth - 1) : 0)) for (int g = -1; g < (budget == last ? ng : 0); g++) table(v, ops, depth, g); } return; }
  Set *S = &sets[depth]; S->gen++;
  for (int i = depth ? 0 : from; i < (depth ? nL[n] : to < nL[n] ? to : nL[n]); i++) {
    const Op *o = &L[n][i];
    if (atomic_load_explicit(&stop, memory_order_relaxed)) return;
    unsigned us = (o->a < K ? 1u << o->a : 0) | (o->code < NEG && o->b < K ? 1u << o->b : 0), un = (unused & ~us) | 1u << n;
    if (__builtin_popcount(un) > left) continue;
    if (depth && !(us >> (n - 1) & 1) && memcmp(o, &ops[depth - 1], sizeof *o) < 0) continue;
    u64 h = 0; V first = vdupq_n_u8(0), diff = first;
    for (int t = 0; t < 16; t++) {
      V r = v[n][t] = ev(o->code, opnd(o->a, v, t), o->code >= NEG ? C[0] : opnd(o->b, v, t), C[o->k]); if (!t) first = vdupq_laneq_u8(r, 0);
      diff = vorrq_u8(diff, veorq_u8(r, first));
      h = (h ^ vgetq_lane_u64((uint64x2_t)r, 0)) * 0x9E3779B97F4A7C15ull; h ^= h >> 29; h = (h ^ vgetq_lane_u64((uint64x2_t)r, 1)) * 0x9E3779B97F4A7C15ull; h ^= h >> 31;
    }
    if (!vmaxvq_u8(diff)) continue;                          /* a constant */
    int same = 0; for (int q = 0; q < n && !same; q++) same = !memcmp(v[q], v[n], 256);
    if (same) continue;
    unsigned p = h & 65535; int dup = 0, full = 0;
    while (S->g[p] == S->gen) { if (S->h[p] == h) { dup = 1; break; } p = (p + 1) & 65535; if (++full > 64) break; }
    if (dup) continue; if (full <= 64) { S->g[p] = S->gen; S->h[p] = h; }
    ops[depth] = *o; dfs(v, ops, depth + 1, left - 1, un, sets, 0, 0);
  }
}
static void *worker(void *a) {
  (void)a; Set *sets = calloc(5, sizeof *sets); V v[10][16]; Op ops[6]; memset(ops, 0, sizeof ops);
  for (int i = 0; i < NA; i++) memcpy(v[i], TV[i], 256);
  for (int k; (k = atomic_fetch_add(&nextop, 1)) * 8 < nL[NA] && !stop; ) { if (budget == 1 && k) break; dfs(v, ops, 0, budget, 0, sets, k * 8, k * 8 + 8); }
  free(sets); return 0;
}
static void *clockw(void *a) { (void)a; for (;;) { nanosleep(&(struct timespec){0, 20000000}, 0); if (now() > deadline) { stop = 1; return 0; } } }
static int least(void) { int m = 99; for (int i = 0; i < nsol; i++) if (best[i].ops < m) m = best[i].ops; return m; }
static void join(void) {                                        /* a mask as m1 | m2 or m1 & m2 */
  for (int w = 0; w < 2; w++) for (int i = 0; i < np_[w]; i++) for (int j = i + 1; j < np_[w]; j++) {
    Part *p = &Pa[w][i], *q = &Pa[w][j]; if (p->n + q->n + 1 > 5 || (nsol && !fast && p->n + q->n + 1 > least())) continue;
    int t = 0; for (; t < 16; t++) { V a = vld1q_u8(p->y + 16 * t), b = vld1q_u8(q->y + 16 * t); if (vminvq_u8(vceqq_u8(w ? vandq_u8(a, b) : vorrq_u8(a, b), TY[t])) != 255) break; }
    if (t < 16) continue;
    Sol s = {.n = p->n + q->n + 1}; memcpy(s.o, p->o, p->n * sizeof(Op));
    for (int k = 0; k < q->n; k++) { Op o = q->o[k]; if (o.a >= NA && o.a < K) o.a += p->n; if (o.code < NEG && o.b >= NA && o.b < K) o.b += p->n; s.o[p->n + k] = o; }
    s.o[s.n - 1] = (Op){w ? AND : ORR, 0, NA + p->n - 1, NA + s.n - 2};
    int bad = 0; for (int k = 0; k < NT && !bad; k++) bad = val(s.o, s.n, k, s.tab) != YB[k]; if (!bad) keep(s);
  }
}
static int bysol(const void *a, const void *b) { int d = rank(a) - rank(b); return d ? d : memcmp(((const Sol *)a)->o, ((const Sol *)b)->o, sizeof best[0].o); }
int main(int argc, char **argv) {               /* max seconds threads fast */
  int max = atoi(argv[1]), nt = atoi(argv[3]); double t0 = now(); deadline = t0 + atof(argv[2]); fast = atoi(argv[4]); if (fast) CW = 1, LW = 100;
  for (int i = 0; i < 256; i++) C[i] = vdupq_n_u8(i);
  for (int x = 0; x < (NA == 2 ? 65536 : 256); x++) { uint8_t v[2] = {x, x >> 8}; if (!pre(v)) continue; for (int i = 0; i < NA; i++) IN[i][NT] = v[i]; YB[NT++] = spec(v); }
  if (!NT) { printf("NOINPUT\n"); return 0; }
  uint8_t *t[3]; for (int i = 0; i < 3; i++) t[i] = aligned_alloc(16, 256);
  u64 s = 88172645463325252ull;
  for (int j = 0; j < 256; j++) { s ^= s << 13; s ^= s >> 7; s ^= s << 17; int x = NT <= 256 ? j % NT : (int)(s % NT); for (int i = 0; i < NA; i++) t[i][j] = IN[i][x]; t[2][j] = YB[x]; }
  /* spread the inputs: each test vector must see each kind of result */
  for (int j = 255; j > 0; j--) { s ^= s << 13; s ^= s >> 7; s ^= s << 17; int k = s % (j + 1); for (int i = 0; i < 3; i++) { if (i == 1 && NA == 1) continue; uint8_t x = t[i][j]; t[i][j] = t[i][k]; t[i][k] = x; } }
  int sc[16]; for (int i = 0; i < 16; i++) { int hist[256] = {0}, d = 0; for (int j = 0; j < 16; j++) if (!hist[t[2][16 * i + j]]++) d += 16; for (int j = 0; j < 16; j++) d -= hist[t[2][16 * i + j]]; sc[i] = d; order[i] = i; }
  for (int i = 0; i < 16; i++) for (int j = i + 1; j < 16; j++) if (sc[order[j]] > sc[order[i]]) { int x = order[i]; order[i] = order[j]; order[j] = x; }
  for (int i = 0; i < NA; i++) TV[i] = (V *)t[i]; TY = (V *)t[2]; YT = t[2]; last = max;
  for (int a = 0; a < NA; a++) for (int k = 0; k < 4; k++) {       /* y = x ^ h, x - h, x + h, h - x */
    if (ng == 8) break; V *g = TG[ng] = aligned_alloc(16, 256);
    for (int i = 0; i < 16; i++) g[i] = k == 0 ? veorq_u8(TV[a][i], TY[i]) : k == 1 ? vsubq_u8(TV[a][i], TY[i]) : k == 2 ? vsubq_u8(TY[i], TV[a][i]) : vaddq_u8(TV[a][i], TY[i]);
    GO[ng++] = k == 0 ? (Op){EOR, 0, a, 99} : k == 1 ? (Op){SUB, 0, a, 99} : k == 2 ? (Op){ADD, 0, a, 99} : (Op){SUB, 0, 99, a};
  }
  for (int w = 0; w < 2; w++) Pa[w] = malloc(PMAX * sizeof(Part));
  int all[256]; for (int i = 0; i < 256; i++) all[i] = i;
  pthread_t w; pthread_create(&w, 0, clockw, 0); int full = 0;
  for (budget = 1; budget <= max && (fast || least() > budget - 1) && !stop; budget++) {
    int ev_ = budget < 3 || ALLK; const int *cs = ev_ ? all : CONST; int nc = ev_ ? 256 : NCONST;
    for (int n = NA; n < NA + budget; n++) {
      free(L[n]); L[n] = gen(n, &nL[n], cs, nc);
      for (unsigned m = 0; m < 1u << (n - NA); m++) {
        Op *f = malloc(nL[n] * sizeof *f + 1); int q = 0;
        for (int i = 0; i < nL[n]; i++) { Op *o = &L[n][i]; unsigned us = (o->a < K ? 1u << o->a : 0) | (o->code < NEG && o->b < K ? 1u << o->b : 0); if (!((m << NA) & ~us)) f[q++] = *o; }
        free(F[n][m]); F[n][m] = f; nF[n][m] = q;
      }
    }
    nextop = 0; pthread_t th[64]; for (int i = 0; i < nt; i++) pthread_create(&th[i], 0, worker, 0);
    for (int i = 0; i < nt; i++) pthread_join(th[i], 0);
    if (!stop) full = budget;
  }
  if (MASKS && max > 2) join();
  qsort(best, nsol, sizeof *best, bysol);
  printf("DONE %d %d %.2f %llu\n", full, (int)stop, now() - t0, (unsigned long long)tried);
  for (int i = 0, out = 0; i < nsol && out < 400; i++) {
    if (i && !memcmp(best[i].o, best[i - 1].o, sizeof best[i].o)) continue;
    Sol *q = &best[i]; int reg[256], nr = 16; memset(reg, -1, sizeof reg); printf("SOL %d %d ", q->ops, q->lat);
    for (int k = 0; k < q->n; k++) {
      Op *o = &q->o[k]; int c = o->code; char A[8], B[8]; const char *ar = c == AND || c == ORR ? "" : ""; (void)ar;
      for (int z = 0; z < 2; z++) { int x = z ? o->b : o->a; char *d = z ? B : A; if (c == TBL && z) break;
        if (x >= K && !shim(c) && !(z && zeroform(o)) && !(z && c >= NEG)) { if (reg[x - K] < 0) reg[x - K] = nr++; sprintf(d, "v%d", reg[x - K]); } else if (x < K) sprintf(d, "v%d", x < NA ? x : 2 + x - NA); }
      int d = k == q->n - 1 ? 0 : 2 + k; if (is3(c) && reg[o->k] < 0) reg[o->k] = nr++; int kr = reg[o->k];
      if (is3(c)) { printf("%s v%d.16b, ", nm[c], d); if (c == BCAX1) printf("v%d.16b, %s.16b, %s.16b;", kr, A, B); else if (c == BCAX3) printf("%s.16b, v%d.16b, %s.16b;", A, kr, B); else printf("%s.16b, %s.16b, v%d.16b;", A, B, kr); continue; }
      if (c == TBL) { printf("tbl v%d.16b, {v24.16b", d); for (int z = 1; z < o->b; z++) printf(", v%d.16b", 24 + z); printf("}, %s.16b;", A); }
      else if (shim(c)) printf("%s v%d.16b, %s.16b, #%d;", nm[c], d, A, c == SHL ? o->b - K : 256 - (o->b - K));
      else if (c >= NEG) printf("%s v%d.16b, %s.16b;", nm[c], d, A);
      else if (zeroform(o)) printf("%s v%d.16b, %s.16b, #0;", nm[c], d, A);
      else printf("%s v%d.16b, %s.16b, %s.16b;", nm[c], d, A, B);
    }
    printf("|"); for (int k = 0; k < 256; k++) if (reg[k] >= 0) printf("v%d=%d ", reg[k], k);
    for (int y = 0; y < q->n; y++) if (q->o[y].code == TBL) for (int z = 0; z < q->o[y].b; z++) { printf("v%d=", 24 + z); for (int k = 0; k < 16; k++) printf("%02x", q->tab[16 * z + k]); printf(" "); }
    printf("\n"); out++;
  }
  return 0;
}
"""

NCHECK = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <ctype.h>
typedef uint64_t u64;
@GEN@
@PROTO@
static void (*FN[])(const uint8_t *, uint8_t *) = { @FNS@ };
int main(void) {
  static uint8_t in[2][65536 + 16]; static uint8_t want[65536 + 16]; int n = 0;
  for (int x = 0; x < (NA == 2 ? 65536 : 256); x++) { uint8_t v[2] = {x, x >> 8}; if (!pre(v)) continue; in[0][n] = v[0]; in[1][n] = v[1]; want[n++] = spec(v); }
  for (int f = 0; f < NF; f++) {
    int bad = 0;
    for (int i = 0; i < n; i += 16) { uint8_t b[32], r[16]; memcpy(b, in[0] + i, 16); memcpy(b + 16, in[1] + i, 16); FN[f](b, r); for (int k = 0; k < 16 && i + k < n; k++) bad |= r[k] != want[i + k]; }
    printf("F %d\n", bad);
  }
  printf("N %d\n", n); return 0;
}
"""
