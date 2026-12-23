#!/bin/sh
cd "$(dirname "$0")"
exec ../../scripts/mc race --asm argmin.s --ref argmin_ref.c --sym argmin --sig "u64 (in f32 a[n], size n)" "$@"
