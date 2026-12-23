#!/bin/sh
# Random bytes. RUN=1: one value repeated, the worst case for a counter table
cd "$(dirname "$0")"
[ -z "$RUN" ] || set -- --gen run.c "$@"
exec ../../scripts/mc race --asm histogram.words --ref histogram_ref.c --sym histogram --sig "void (in u8 p[n], size n, out u32 h[256])" "$@"
