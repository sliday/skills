#!/bin/sh
# Fuzz the three kernels against ref.c and race them against clang -O3.
cd "$(dirname "$0")"
MC=${MC:-../../../scripts/mc}
K="race --asm ../kernel.s --ref ref.c --cflags=-ffp-contract=off"
set -e
"$MC" $K --sym wave  --sig "void (out i16 o[n], u32 phase, u32 step, size n=8..4096/8)" "$@"
"$MC" $K --sym dist2 --sig "void (out f32 o[n], f32 c=-60000..60000, f32 k=0..4096, size n=8..4096/8)" "$@"
"$MC" $K --sym row   --sig "void (out u32 px[n], in i16 X[n], in i16 D[n], in f32 dx2[n]=0..1e9, f32 dy2=0..1e9, u32 y, u32 t, size n=16..4096/16)" "$@"
