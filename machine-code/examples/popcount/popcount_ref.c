#include <stddef.h>
#include <stdint.h>
uint64_t popcount(const uint64_t *p, size_t n) {
  uint64_t t = 0;
  for (size_t i = 0; i < n; i++) t += __builtin_popcountll(p[i]);
  return t;
}
