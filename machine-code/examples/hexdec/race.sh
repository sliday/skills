#!/bin/sh
# Speed on valid digits (valid.c), correctness also with one flipped bit. RANDOM_BYTES=1: any bytes.
# `valid ret`: after a bad digit only dst[0..ret) must match
cd "$(dirname "$0")"
[ -n "$RANDOM_BYTES" ] || set -- --gen valid.c "$@"
exec ../../scripts/mc race --asm hexdec.s --ref hexdec_ref.c --sym hexdec --sig "u64 (out u8 dst[n] valid ret, in u8 src[2*n], size n)" "$@"
