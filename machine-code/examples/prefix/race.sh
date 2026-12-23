#!/bin/sh
cd "$(dirname "$0")"
exec ../../scripts/mc race --asm prefix.s --ref prefix_ref.c --sym prefix --sig "u32 (out u32 d[n], in u32 s[n], size n)" "$@"
