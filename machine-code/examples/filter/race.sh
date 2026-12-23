#!/bin/sh
# About half of the values stay. K=10..10: one in a hundred, K=990..990: nearly all. In place: --alias dst=src
cd "$(dirname "$0")"
exec ../../scripts/mc race --asm filter.words --ref filter_ref.c --sym filter --sig "u64 (out u32 dst[n] valid ret, in u32 src[n]=0..999, size n, u32 k=${K:-500..500})" "$@"
