#!/bin/sh
# ./run.sh        prove, then time against clang -O3        ./run.sh fuzz   prove only
set -e
cd "$(dirname "$0")"; t=$(mktemp -d); trap 'rm -r "$t"' EXIT
cc -O3 -mcpu=native -Dutf8=utf8_ref -c utf8_ref.c -o "$t/r.o"
cc -O2 -mcpu=native -w test.c utf8.s "$t/r.o" -o "$t/t"
"$t/t" "$@"
