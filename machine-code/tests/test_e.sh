#!/bin/sh
# Lane E: kernels are correct, ABI clean and never over-read; the harness catches broken kernels; the racer claims no false win.
root=$(cd "$(dirname "$0")/.." && pwd); k="$root/assets/kernels"
[ "$(uname -s) $(uname -m)" = "Darwin arm64" ] || { echo "SKIP: kernels are macOS arm64 only"; exit 0; }
sme=$(sysctl -n hw.optional.arm.FEAT_SME2 2>/dev/null || echo 0)
t=$(mktemp -d); trap 'rm -rf "$t"' EXIT; bad=0
ok() { echo "PASS $1"; }; no() { echo "FAIL $1"; bad=1; }
mkdir "$t/o"; if OUT="$t/o" "$k/run.sh" fuzz >"$t/log" 2>&1; then ok "fuzz + guard pages + ABI: $(tail -1 "$t/log")"; else no "fuzz"; tail -5 "$t/log"; fi
# must_fail NAME KERNEL FILE SED EXPECTED-TEXT
must_fail() {
  d="$t/$1"; mkdir "$d" "$d/o"; cp "$k"/*.c "$k"/*.s "$k/run.sh" "$d/"; sed "$4" "$k/$3" >"$d/$3"
  cmp -s "$k/$3" "$d/$3" && { no "$1: mutation did not apply"; return; }
  OUT="$d/o" "$d/run.sh" fuzz "$2" >"$d/log" 2>&1; rc=$?
  [ -x "$d/o/race" ] || { no "$1: mutant did not build"; return; }
  if [ $rc -eq 1 ] && grep -q "$5" "$d/log"; then ok "must fail: $1"; else no "must fail: $1 was not caught (exit $rc)"; tail -2 "$d/log"; fi
}
must_fail wrong-result b64enc b64enc.s 's/sli     v6.16b, v1.16b, #2/sli     v6.16b, v1.16b, #1/' 'wrong output'
must_fail clobber-x19 jsonscan jsonscan.s 's/^    movi    v28.16b, #2$/    movi    v28.16b, #2\
    mov     x19, #1/' 'broken: x19'
must_fail clobber-d8 dotf32 dotf32.s 's/^    movi    v0.2d, #0$/    movi    v0.2d, #0\
    movi    v8.2d, #0/' 'broken: d8'
must_fail over-read-1-byte jsonscan jsonscan.s 's/^    ldrb    w5, \[x0\]$/    ldrh    w5, [x0]\
    and     w5, w5, #0xff/' 'jsonscan: signal'
must_fail under-read lineclear lineclear.s 's/^    ldp     q0, q1, \[x1\]$/    ldurb   w9, [x1, #-1]\
    ldp     q0, q1, [x1]/' 'lineclear: signal'
must_fail write-past-end b64enc b64enc.s 's/^Ldone:$/Ldone:  strb wzr, [x0]/' 'b64enc: signal'
# state the first version of the harness did not check: these passed as clean
must_fail leaked-sp lineclear lineclear.s 's/^    ret$/    sub     sp, sp, #32\
    ret/' 'broken: sp'
must_fail clobber-x29 lineclear lineclear.s 's/^    ret$/    mov     x29, #8\
    ret/' 'broken: x29'
must_fail clobber-x18 b64enc b64enc.s 's/^Ldone:$/Ldone:  mov x18, #5/' '20000 failures'
must_fail changed-fpcr dotf32 dotf32.s 's/^2:  ret$/2:  mov     x9, #0x1000000\
    msr     fpcr, x9\
    ret/' 'FPCR'
if [ "$sme" = 1 ]; then
  must_fail column-overrun sgemm sgemm.s 's/whilelo pn8.s, x14, x3, vlx4/ptrue   pn8.s/' 'sgemm: signal'
  must_fail za-left-on sgemm sgemm.s 's/^    smstop$/    smstop  sm/' 'SVCR'
  must_fail streaming-left-on dotf32 dotf32.s 's/^    smstop$/    smstop  za/' 'SVCR'
fi
# command line: nothing may exit 0 without having run
for a in 'fuzz nosuch' 'fuzz dotf32_sme' 'time nosuch' bogus jsonscan; do
  "$k/run.sh" $a >"$t/log" 2>&1; rc=$?; if [ $rc = 2 ] && grep -q usage "$t/log"; then ok "usage error: run.sh $a"; else no "run.sh $a gave exit $rc"; fi
done
(cd "$t" && OUT='rel dir/o' "$k/run.sh" fuzz b64enc) >"$t/log" 2>&1 && [ -x "$t/rel dir/o/race" ] && ok "relative OUT with a space" || no "relative OUT"
NOSME=1 CPU=apple-m1 "$k/run.sh" fuzz >"$t/log" 2>&1 && grep -q ' 140000 calls, 0 failures' "$t/log" && ok "M1 target, no SME: NEON kernels build and run" || no "M1 target"
# racer: code against itself must get no verdict; a real 5x must still win
d="$t/aa"; mkdir "$d"; cp "$k"/*.c "$k"/*.s "$k/run.sh" "$d/"
sed 's/W(b_r,b64enc_ref/W(b_r,b64enc/;s/W(l_r,l_(line_clear_ref))/W(l_r,l_(line_clear))/' "$k/race.c" >"$d/race.c"
{ RUNS=3 "$d/run.sh" time b64enc; RUNS=3 "$d/run.sh" time lineclear | grep -v branchy; } >"$t/log" 2>&1
if [ "$(grep -c ' runs) ' "$t/log")" = 8 ] && ! grep -Eq ' (WIN|LOSS) ' "$t/log"; then ok "A/A race: no verdict on identical code"; else no "A/A race"; cat "$t/log"; fi
RUNS=3 "$k/run.sh" time b64enc | grep 'n=3072' | grep -q ' WIN ' && ok "race still sees a real win" || no "real win not seen"
cc -O2 -mcpu=native -w "$k/membench.c" -o "$t/mb" && "$t/mb" P m | grep -q 'mispredict cost' && ok "membench builds and runs" || no "membench"
"$t/mb" X q >/dev/null; [ $? = 2 ] && ok "membench rejects bad arguments" || no "membench bad arguments"
# the claim behind the .p2align advice: a small loop that straddles a 4 KB boundary is slower
cat >"$t/s.s" <<'EOF'
.macro L name, at
.p2align 14
.globl \name
\name:
    mov x9, #20000
    b 5f
    .space \at - 8
5:  add x1, x2, #1
    add x3, x2, #1
    subs x9, x9, #1
    b.ne 5b
    ret
.endm
L _in, 64
L _across, 4088
EOF
cat >"$t/s.c" <<'EOF'
#include <stdint.h>
#include <stdio.h>
#include <pthread.h>
int thread_selfcounts(uint32_t,void*,unsigned long); void in(void),across(void);
static double m(void(*f)(void)){double b=1e18;for(int i=0;i<2000;i++){uint64_t x[2],y[2];thread_selfcounts(1,x,16);f();thread_selfcounts(1,y,16);if(y[1]-x[1]<b)b=y[1]-x[1];}return (b-400)/20000;}
int main(){pthread_set_qos_class_self_np(QOS_CLASS_USER_INTERACTIVE,0);double a=m(in),b=m(across);printf("%.2f against %.2f cycles\n",a,b);return !(a<1.1&&b>1.8);}
EOF
case "$(sysctl -n machdep.cpu.brand_string)" in *M4*)
  if cc -O1 "$t/s.c" "$t/s.s" -o "$t/s" && { r=$("$t/s") || r=$("$t/s") || r=$("$t/s"); }; then ok "4 KB straddle doubles a 4-instruction loop: $r"; else no "4 KB straddle: $r"; fi;; esac
exit $bad
