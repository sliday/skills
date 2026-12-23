#!/bin/sh
# An image: w pixels, h rows, rows ds and ss bytes apart, 0 to 64 bytes of padding. GAIN=1..1 races the integer path.
# One row too long or a read past the last pixel is a fault: the last row has no padding. In place: --alias dst=src
cd "$(dirname "$0")"
exec ../../scripts/mc race --asm premul.s --ref premul_ref.c --sym premul --sig "void (out u8 dst[(h-1)*ds+4*w], in u8 src[(h-1)*ss+4*w], \
size w=1..256, size h=1..8, size ds=4*w..4*w+64, size ss=${SS:-4*w..4*w+64}, f32 gain=${GAIN:-0..4})" "$@"
