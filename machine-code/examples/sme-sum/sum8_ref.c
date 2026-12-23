#include <stdint.h>
#include <stddef.h>
uint64_t sum8(const uint8_t*s,size_t n){uint64_t t=0;for(size_t i=0;i<n;i++)t+=s[i];return t;}
