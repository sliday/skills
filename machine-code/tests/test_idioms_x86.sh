#!/bin/sh
# Every function in references/idioms-x86_64.md: bytes match their text, results match a C oracle.
# The build stays in the system temp folder.
set -e
here=$(cd "$(dirname "$0")/.." && pwd)
case "$(uname -s) $(uname -m)" in
  "Darwin arm64") arch -x86_64 /usr/bin/true 2>/dev/null || { echo "SKIP idioms x86-64: no Rosetta"; exit 0; } ;;
  *x86_64) ;;
  *) echo "SKIP idioms x86-64: no x86-64 here"; exit 0 ;;
esac
cc="cc"; [ "$(uname -s)" = Darwin ] && cc="clang -arch x86_64"
t=$(mktemp -d)
{ echo ".arch x86_64"; awk '/^```/{f=!f; next} f' "$here/references/idioms-x86_64.md"; } > "$t/i.words"
"$here/scripts/mc" words "$t/i.words" -o "$t/i.bin" | tail -1
awk 'BEGIN{print ".text"} /^_/{n=$1; sub(":", "", n); print ".globl " n "\n.p2align 5\n" n ":"; next} /^[0-9a-f][0-9a-f] /{split($0, a, ";"); k=split(a[1], b, " "); s=".byte "; for(i=1;i<=k;i++) s=s (i>1?",":"") "0x" b[i]; print s}' "$t/i.words" > "$t/i.s"
$cc -O1 -o "$t/i" "$t/i.s" "$here/tests/idioms_x86.c"
"$t/i"
