#!/bin/sh
# mc race --mutate, end to end: routines with a known gap or bug go in, the printed verdict must name it, and must stay quiet when nothing is wrong.
root=$(cd "$(dirname "$0")/.." && pwd); mc="$root/scripts/mc"
case "$(uname -s)-$(uname -m)" in
  Darwin-arm64|Linux-aarch64) arch=arm;; Linux-x86_64|Darwin-x86_64) arch=x86;;
  *) echo "SKIP: mc race needs macOS or Linux on arm64 or x86-64"; exit 0;;
esac
[ "$(uname -s)" = Darwin ] && u=_ || u=
t=$(mktemp -d); trap 'rm -rf "$t"' EXIT; bad=0
MC_CACHE="$t/cache"; export MC_CACHE; mkdir "$MC_CACHE"       # the record of failed races must be ours alone
# asm FILE SYMBOL: the body for this CPU comes from stdin
asm() { { [ $arch = x86 ] && echo ".intel_syntax noprefix"; printf '.text\n.globl %s\n.p2align 4\n%s:\n' "$u$2" "$u$2"; cat; } > "$t/$1"; }
# case_ NAME EXIT-CODE 'regex;regex;!regex' ARGS...     every regex must match, a regex after ! must not
case_() {
  name=$1 want=$2 pats=$3; shift 3
  "$mc" race "$@" >"$t/out" 2>&1 </dev/null; rc=$?
  miss=""; [ $rc = "$want" ] || miss="exit $rc, want $want"
  old=$IFS; IFS=';'; set -f
  for p in $pats; do case "$p" in
    !*) grep -Eq -- "${p#!}" "$t/out" && miss="$miss [must not match: ${p#!}]";;
    *) grep -Eq -- "$p" "$t/out" || miss="$miss [no match: $p]";;
  esac; done
  set +f; IFS=$old
  if [ -z "$miss" ]; then echo "PASS $name"; else echo "FAIL $name: $miss"; head -30 "$t/out"; bad=1; fi
}

# 1, 2: a path for x > 1000, and one instruction that does nothing
echo '#include <stdint.h>
uint64_t gap(uint64_t x) { return x > 1000 ? x * 4 : x + 3; }' > "$t/gap.c"
if [ $arch = arm ]; then asm gap.s gap <<'A'
    mov  x9, #5
    cmp  x0, #1000
    b.hi 1f
    add  x0, x0, #3
    ret
1:  lsl  x0, x0, #2
    ret
A
far='\+0x14 to \+0x18, 2 instructions, from `lsl'; idle='NOT SEEN +\+0x0 +mov.* deleted'
else asm gap.s gap <<'A'
    mov  ecx, 5
    cmp  rdi, 1000
    ja   1f
    lea  rax, [rdi + 3]
    ret
1:  lea  rax, [rdi*4]
    ret
A
far='NOT RUN +\+0x[0-9a-f]+ to .* 2 instructions, from `lea'; idle='NOT SEEN +\+0x0 +mov.* deleted'
fi
G="--asm $t/gap.s --ref $t/gap.c --sym gap --mutate 60"
case_ "path that no input enters" 0 "PASS;NOT RUN;$far;$idle" $G --sig 'u64 (u64 x=0..100)'
case_ "path that inputs enter" 0 "PASS;[1-9][0-9]* noticed;!NOT RUN;!NOT TRIED;$idle" $G --sig 'u64 (u64 x=0..5000)'

# 3 to 5: a sum that is wrong from 3073 bytes up when a tail is left (the usual 4096 has none), then the same with the limits moved, then really fixed
echo '#include <stdint.h>
#include <stddef.h>
uint64_t addup(const uint8_t *p, size_t n) { uint64_t s = 0; for (size_t i = 0; i < n; i++) s += p[i]; return s; }' > "$t/addup.c"
addup() {         # addup MASK: the long path adds size & MASK
if [ $arch = arm ]; then asm addup.s addup <<A
    mov  x8, #0
    cmp  x1, #3073
    b.lo 1f
    mov  x9, #$1
    and  x9, x9, x1
    add  x8, x8, x9
1:  cbz  x1, 3f
2:  ldrb w9, [x0], #1
    add  x8, x8, x9
    subs x1, x1, #1
    b.ne 2b
3:  mov  x0, x8
    ret
A
else asm addup.s addup <<A
    xor  eax, eax
    cmp  rsi, 3073
    jb   1f
    mov  ecx, $1
    and  rcx, rsi
    add  rax, rcx
1:  test rsi, rsi
    je   3f
2:  movzx ecx, byte ptr [rdi]
    add  rax, rcx
    inc  rdi
    dec  rsi
    jne  2b
3:  ret
A
fi; }
A="--asm $t/addup.s --ref $t/addup.c --sym addup --no-time"
addup 15
case_ "wrong only from 3073 bytes" 1 'FAIL;result;n (307[34]|3102|6159)$' $A --sig 'u64 (in u8 s[n], size n)'
case_ "a pass after the range shrank" 0 'PASS;YARDSTICK CHANGED.*--sig;code is the same' $A --sig 'u64 (in u8 s[n], size n=0..3000)'
addup 0
case_ "a pass after a real fix" 0 'PASS;!YARDSTICK' $A --sig 'u64 (in u8 s[n], size n)'

# a timed race fills in --dist by itself: that is no change of the yardstick
addup 15
case_ "timed race fails" 1 'FAIL' ${A% --no-time} --rounds 5 --layouts 2 --sig 'u64 (in u8 s[n], size n)'
addup 0
case_ "fixed after a timed race" 0 'PASS;!YARDSTICK' $A --sig 'u64 (in u8 s[n], size n)'

# 6: the first call takes 4 s, more than the 3 s that a broken copy of quick code gets
echo '#include <stdint.h>
uint64_t slow(uint64_t x) { return x + 1; }' > "$t/slow.c"
if [ $arch = arm ]; then
  if [ -n "$u" ]; then page=been@PAGE off=been@PAGEOFF; else page=been off=:lo12:been; fi
  asm slow.s slow <<A
    adrp x11, $page
    add  x11, x11, $off
    ldr  w12, [x11]
    cbnz w12, 2f
    str  w11, [x11]
    mrs  x9, cntfrq_el0
    mrs  x10, cntvct_el0
    add  x9, x10, x9, lsl #2
1:  mrs  x10, cntvct_el0
    cmp  x10, x9
    b.lo 1b
2:  add  x0, x0, #1
    ret
A
else
  printf '#include <stdio.h>\n#include <time.h>\n#include <x86intrin.h>\nint main(void) { struct timespec w = {0, 250000000}; unsigned long long a = __rdtsc(); nanosleep(&w, 0); printf("%%llu", (__rdtsc() - a) * 16); }\n' > "$t/tick.c"
  cc -o "$t/tick" "$t/tick.c" && ticks=$("$t/tick") || { echo "FAIL cannot measure the tick rate"; exit 1; }
  asm slow.s slow <<A
    cmp  dword ptr [rip + been], 0
    jne  2f
    mov  dword ptr [rip + been], 1
    rdtsc
    shl  rdx, 32
    lea  rcx, [rax + rdx]
    movabs rax, $ticks
    add  rcx, rax
1:  rdtsc
    shl  rdx, 32
    add  rax, rdx
    cmp  rax, rcx
    jb   1b
2:  lea  rax, [rdi + 1]
    ret
A
fi
printf '.data\n.p2align 3\nbeen: .quad 0\n' >> "$t/slow.s"
case_ "first call slow" 0 'PASS;mutate: [1-9][0-9]* broken copies;!not done' \
  --asm "$t/slow.s" --ref "$t/slow.c" --sym slow --sig 'u64 (u64 x)' --cases 100 --mutate 60
exit $bad
