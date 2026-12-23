#!/bin/sh
cd "$(dirname "$0")"
exec ../../scripts/mc race --asm popcount.s --ref popcount_ref.c --sym popcount --sig "u64 (in u64 p[n], size n)" "$@"
