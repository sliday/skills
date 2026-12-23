#!/bin/sh
# Every function in references/idioms.md: words match their text, results match a C oracle.
set -e
here=$(cd "$(dirname "$0")/.." && pwd)
[ "$(uname -s) $(uname -m)" = "Darwin arm64" ] || { echo "SKIP idioms: macOS arm64 only"; exit 0; }
t=$(mktemp -d); trap 'rm -f "$t"/*; rmdir "$t"' EXIT
awk '/^```/{f=!f; next} f' "$here/references/idioms.md" > "$t/i.words"
"$here/scripts/mc" words "$t/i.words" -o "$t/i.bin"
"$here/scripts/mc" build "$t/i.words" "$here/tests/idioms.c" -o "$t/i" > "$t/log" 2>&1 || { cat "$t/log"; exit 1; }
"$t/i"
