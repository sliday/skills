#!/bin/sh
# Clean strings by default (clean.c): on random bytes a search stops at once. RANDOM_BYTES=1 turns that off.
cd "$(dirname "$0")"
[ -n "$RANDOM_BYTES" ] || set -- --gen clean.c "$@"
exec ../../scripts/mc race --asm first_escape.s --ref first_escape_ref.c --sym first_escape --sig "u64 (in u8 s[n], size n)" "$@"
