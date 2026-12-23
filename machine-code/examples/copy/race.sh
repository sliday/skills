#!/bin/sh
cd "$(dirname "$0")"
exec ../../scripts/mc race --asm cp.s --ref cp_ref.c --sym cp --sig "void (out u8 d[n], in u8 s[n], size n)" --n 3,8,16,32,64,128,256,1024,4096,65536 "$@"
