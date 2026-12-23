#!/bin/sh
# SME against tuned NEON and clang. The crossover is the lesson: --n 4096,8192,16384,32768
cd "$(dirname "$0")"
[ "$(sysctl -n hw.optional.arm.FEAT_SME2 2>/dev/null)" = 1 ] || { echo "no SME2 here"; exit 0; }
exec ../../scripts/mc race --asm sum8.s --vs sum8_neon.s --ref sum8_ref.c --sym sum8 --sig "u64 (in u8 s[n], size n)" "$@"
