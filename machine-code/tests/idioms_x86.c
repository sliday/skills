// Oracles for references/idioms-x86_64.md. Built for x86-64, run natively or through Rosetta.
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint64_t u64; typedef uint32_t u32; typedef int64_t i64; typedef uint8_t u8;
#define ALL(X) X(clamp) X(abs64) X(subsat) X(addsat) X(inrange) X(mask) X(lowbit) X(poplow) X(ispow2) X(popcnt) X(field) X(roundup) X(haszero) X(pack8) X(spread8) X(prefixxor) X(mulhi) X(div10) X(avg) X(mum) X(crc32c8) X(bucket) X(find32) X(count32) X(tailcount) X(diff32) X(escape32) X(sum32) X(ascii32) X(pagesafe) X(parse8) X(hex16)
#define D(n) u64 n##_x(u64, u64, u64) __asm__("_" #n);
ALL(D)
static u64 s = 88172645463325252ull;
static u64 r64(void) { s ^= s << 13; s ^= s >> 7; s ^= s << 17; return s * 0x9E3779B97F4A7C15ull; }
static u64 num(void) {
  static const u64 e[] = {0, 1, 2, 3, 127, 128, 255, 256, 0x7fffffff, 0x80000000, 0xffffffff, 1ull << 32, 1ull << 62, (1ull << 63) - 1, 1ull << 63, -1ull, -2ull, 0x0100010001000100, 0x8080808080808080, 0x0101010101010101};
  u64 k = r64() % 6;
  return k == 0 ? e[r64() % 20] : k == 1 ? r64() >> r64() % 64 : k == 2 ? 1ull << r64() % 64 : k == 3 ? r64() & r64() & r64() : r64();
}
static int bad, tests, names;
static void ck(const char *n, u64 got, u64 want, u64 a, u64 b, u64 c) {
  tests++;
  if (got != want && bad++ < 10) printf("FAIL %s(%llx, %llx, %llx) = %llx, want %llx\n", n, (long long)a, (long long)b, (long long)c, (long long)got, (long long)want);
}
#define T(n, A, B, C, want) { names++; for (int i = 0; i < 100000; i++) { u64 a = (A), b = (B), c = (C); (void)b; (void)c; ck(#n, n##_x(a, b, c), (u64)(want), a, b, c); } }
static u64 crc(u32 c, u64 x) { for (int i = 0; i < 8; i++) { c ^= (u8)(x >> 8 * i); for (int k = 0; k < 8; k++) c = c >> 1 ^ (0x82f63b78 & -(c & 1)); } return c; }
static u64 field(u64 x, u64 p, u64 l) { x >>= p; return l > 63 ? x : x & ((1ull << l) - 1); }
static u64 hz(u64 x) { for (int i = 0; i < 8; i++) if (!(x >> 8 * i & 255)) return i + 1; return 0; }
static u64 hzg(u64 m) { return m ? __builtin_ctzll(m) / 8 + 1 : 0; }
static u64 p8(u64 x) { u64 r = 0; for (int i = 0; i < 8; i++) r |= (x >> 8 * i & 1) << i; return r; }
static u64 s8(u64 x) { u64 r = 0; for (int i = 0; i < 8; i++) r |= (x >> i & 1) << 8 * i; return r; }
static u64 px(u64 x) { for (int k = 1; k < 64; k *= 2) x ^= x << k; return x; }
#define W(x) ((unsigned __int128)(x))
int main(void) {
  names++; for (int i = 0; i < 100000; i++) { i64 a = num(), b = num(), c = num(); if (b <= c) ck("clamp", clamp_x(a, b, c), a < b ? b : a > c ? c : a, a, b, c); }
  names++; for (int i = 0; i < 100000; i++) { u64 a = num(), b = num(), c = num(); if (b <= c) ck("inrange", inrange_x(a, b, c), a >= b && a < c, a, b, c); }
  T(abs64, num(), 0, 0, (i64)a < 0 ? -a : a)
  T(subsat, num(), num(), 0, a > b ? a - b : 0)
  T(addsat, num(), num(), 0, a + b < a ? -1ull : a + b)
  T(mask, num(), 0, 0, a ? -1ull : 0)
  T(lowbit, num(), 0, 0, a & -a)
  T(poplow, num(), 0, 0, a & (a - 1))
  T(ispow2, num(), 0, 0, a && !(a & (a - 1)))
  T(popcnt, num(), 0, 0, __builtin_popcountll(a))
  T(field, num(), r64() % 64, r64() % 65, field(a, b, c))
  T(roundup, num() >> 1, 1ull << r64() % 63, 0, (a + b - 1) / b * b)
  names++; for (int i = 0; i < 100000; i++) { u64 a = num(); ck("haszero", hzg(haszero_x(a, 0, 0)), hz(a), a, 0, 0); }
  T(pack8, num(), 0, 0, p8(a))
  T(spread8, num(), 0, 0, s8(a & 255))
  T(prefixxor, num(), 0, 0, px(a))
  T(mulhi, num(), num(), 0, W(a) * b >> 64)
  T(div10, num(), 0, 0, (u32)a / 10)
  T(avg, num(), num(), 0, (W(a) + b) >> 1)
  T(mum, num(), num(), 0, (u64)(W(a) * b >> 64) ^ a * b)
  T(crc32c8, num(), num(), 0, crc(a, b))
  T(bucket, num(), num(), 0, (u64)(u32)a * (u32)b >> 32)
  T(pagesafe, num(), 0, 0, (a & 4095) <= 4096 - 32)
  u8 p[64], q[64];
  names += 9;
  for (int i = 0; i < 200000; i++) {
    int few = i % 4, o = r64() % 32;
    for (int k = 0; k < 64; k++) p[k] = few == 0 ? r64() : few == 1 ? 'a' + r64() % 3 : few == 2 ? 32 + r64() % 95 : 'a';
    if (i % 3 == 0) p[r64() % 64] = (u8[]){'"', '\\', 31, 32, 0, 127, 128, 255}[r64() % 8];
    u8 c = i & 1 ? p[r64() % 64] : r64(), *a = p + o;
    u64 n = r64() % 33, f = 32, cnt = 0, tc = 0, d = 32, e = 32, sum = 0, asc = 1;
    memcpy(q, p, 64);
    if (i % 5) q[r64() % 64] ^= 1 << r64() % 8;
    for (int k = 31; k >= 0; k--) {
      if (a[k] == c) f = k, cnt++, tc += (u64)k < n;
      if (a[k] != q[o + k]) d = k;
      if (a[k] < 32 || a[k] == '"' || a[k] == '\\') e = k;
      sum += a[k]; asc &= a[k] < 128;
    }
    u64 A = (u64)a, hi = r64() << 8;  // dirty upper bits: the code may only use the low byte of c
    ck("find32", find32_x(A, c | hi, 0), f, i, c, 0); ck("count32", count32_x(A, c | hi, 0), cnt, i, c, 0);
    ck("tailcount", tailcount_x(A, c | hi, n), tc, i, c, n); ck("diff32", diff32_x(A, (u64)(q + o), 0), d, i, 0, 0);
    ck("escape32", escape32_x(A, 0, 0), e, i, 0, 0); ck("sum32", sum32_x(A, 0, 0), sum, i, 0, 0); ck("ascii32", ascii32_x(A, 0, 0), asc, i, 0, 0);
    char t[40]; u32 v = r64() % 100000000;
    snprintf(t, sizeof t, "%08u", v); ck("parse8", parse8_x((u64)t, 0, 0), v, v, 0, 0);
    u64 x = num();
    memset(q, 7, 64); hex16_x((u64)q, x, 0); snprintf(t, sizeof t, "%016llx", (long long)x);
    ck("hex16", memcmp(q, t, 16) || q[16] != 7, 0, x, 0, 0);
  }
  printf("idioms x86-64: %d checked, %d tests, %d failed\n", names, tests, bad);
  return bad != 0;
}
