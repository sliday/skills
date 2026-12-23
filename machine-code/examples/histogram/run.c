#include <stdint.h>
#include <string.h>
#include <stddef.h>
void gen(uint8_t *p, size_t bytes, uint64_t seed) { memset(p, (int)(seed * 0x9e3779b97f4a7c15 >> 56), bytes); }
