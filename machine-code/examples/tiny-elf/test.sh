#!/bin/sh
# correctness tests; run inside alpine. usage: t.sh ./wcl
W=${1:-./wcl}
fail=0
chk() { # name expected
  got=$($3)
  [ "$got" = "$2" ] && echo "ok   $1" || { echo "FAIL $1: got '$got' want '$2'"; fail=1; }
}
t() { # name; stdin produced by function in $2 ; compare with wc
  exp=$(sh -c "$2" | wc -lc | awk '{print $1" "$2}')
  got=$(sh -c "$2" | $W)
  [ "$got" = "$exp" ] && echo "ok   $1 -> $got" || { echo "FAIL $1: got '$got' want '$exp'"; fail=1; }
}
t empty 'true'
t one-nl 'printf "\n"'
t no-trailing 'printf "abc"'
t a-nl-b 'printf "a\nb"'
for n in 1 15 16 17 31 32 33 4095 4096 4097 65535 65536 65537 131072 131073 1000000; do
  t "nl-run-$n" "head -c $n /dev/zero | tr '\\0' '\\n'"
  t "zero-run-$n" "head -c $n /dev/zero"
  head -c $n /dev/urandom > /tmp/r.bin
  t "urandom-$n" "cat /tmp/r.bin"
done
# short read after a full buffer of newlines: stale-buffer / zero-pad test
t stale-tail "{ head -c 65536 /dev/zero | tr '\\0' '\\n'; sleep 0.3; printf abc; }"
t stale-tail2 "{ head -c 65536 /dev/zero | tr '\\0' '\\n'; sleep 0.3; printf 'ab\\ncd'; sleep 0.3; printf x; }"
t trickle "{ printf a; sleep 0.1; printf '\\n'; sleep 0.1; printf 'b\\nc\\n'; }"
# file as stdin, and /dev/null
exp="0 0"; got=$($W </dev/null); [ "$got" = "$exp" ] && echo "ok   devnull" || { echo "FAIL devnull $got"; fail=1; }
head -c 3000000 /dev/urandom > /tmp/f.bin; exp=$(wc -lc </tmp/f.bin | awk '{print $1" "$2}'); got=$($W </tmp/f.bin)
[ "$got" = "$exp" ] && echo "ok   file-stdin $got" || { echo "FAIL file-stdin $got vs $exp"; fail=1; }
# read error (stdin is a directory -> EISDIR): nonzero exit, and no output unless PARTIAL=1 (like wc: the counts so far)
out=$($W </ 2>&1); rc=$?
{ [ -z "$out" ] || [ "$PARTIAL" = 1 ]; } && [ $rc -ne 0 ] && echo "ok   read-error exit=$rc" || { echo "FAIL read-error out='$out' rc=$rc"; fail=1; }
exit $fail
