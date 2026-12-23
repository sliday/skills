#!/bin/sh
cd "$(dirname "$0")"
exec ../../scripts/mc race --asm countge.s --ref countge_ref.c --sym countge --sig "u64 (in u8 s[n], size n, u32 k=0..255)" "$@"
