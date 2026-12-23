#!/bin/bash
# mc lint: each check must catch a planted bug on the right line and stay silent on the clean twin. No args.
cd "$(dirname "$0")/.." || exit 2
ROOT=$PWD; MC="$ROOT/scripts/mc"
export PYTHONDONTWRITEBYTECODE=1
T=$(mktemp -d "${TMPDIR:-/tmp}/mc-test-lint.XXXXXX") || exit 2
cd "$T" || exit 2
P=0; F=0
ok() { P=$((P+1)); echo "PASS $1"; }
no() { F=$((F+1)); echo "FAIL $1"; echo "$2" | head -12 | sed 's/^/     /'; }
command -v clang >/dev/null || { echo "SKIP no clang"; exit 0; }
PRE=$'.text\n.globl _f\n'          # line 3 is the first line of each case
# bad NAME RC LINE CODE SRC [flags]: RC 1 error, 0 warn or info
bad() { local n=$1 rc=$2 ln=$3 code=$4 src=$5 out r; shift 5; printf '%s%s\n' "$PRE" "$src" > t.s
  out=$("$MC" lint --os darwin --all t.s "$@" 2>&1); r=$?
  if [ $r = "$rc" ] && grep -qE "^t\.s:$ln $code " <<<"$out"; then ok "catches $n"; else no "catches $n" "rc=$r want $rc, want t.s:$ln $code, got: $out"; fi; }
# good NAME SRC [flags]: no error, no warning, no info
good() { local n=$1 src=$2 out r; shift 2; printf '%s%s\n' "$PRE" "$src" > t.s
  out=$("$MC" lint --os darwin --all t.s "$@" 2>&1); r=$?
  if [ $r = 0 ] && grep -q ' 0 errors, 0 warnings, 0 info' <<<"$out"; then ok "passes $n"; else no "passes $n" "rc=$r: $out"; fi; }
want() { local n=$1 rc=$2 pat=$3 out r; shift 3; out=$("$@" 2>&1); r=$?
  if [ $r = "$rc" ] && grep -qE -- "$pat" <<<"$out"; then ok "$n"; else no "$n" "rc=$r want $rc, want /$pat/, got: $out"; fi; }
IN=$'stp x29, x30, [sp, #-32]!\nmov x29, sp\n'; OUT=$'\nldp x29, x30, [sp], #32\nret'     # IN is 2 lines

echo "== speed"
bad  "two word stores, one doubleword load" 0 5 fwd-split $'_f: str w0, [x1]\nstr w0, [x1, #4]\nldr x0, [x1]\nret'
bad  "byte store, word load" 0 4 fwd-split $'_f: strb w0, [x1, #3]\nldr w0, [x1]\nret'
bad  "pair store, vector load, moved base" 0 4 fwd-split $'_f: stp x0, x2, [x1], #16\nldr q0, [x1, #-16]\nret'
bad  "half lane read after a float result" 0 4 half-read $'_f: fcvt s7, h0\nfadd h1, h7, h2\nfmov w0, h1\nret'
good "half lane kept in its own register" $'_f: fcvt s7, h0\nfadd h1, h0, h2\nfmov w0, h1\nfadd s0, s7, s7\nret'
bad  "base used as scratch" 0 4 lost-base $'_f: mov x9, #4096\nadd x9, x9, x9\nldr x0, [x1, x9]\nret'
good "constant in a second register" $'_f: mov x9, #4096\nadd x10, x1, x9\nldr x0, [x10]\nret'
good "load inside one store" $'_f: str x0, [x1]\nldr w0, [x1, #4]\nstp x0, x2, [x1]\nldp x0, x2, [x1]\nret'
good "load beside the stores, base rewritten" $'_f: str w0, [x1]\nldr x2, [x1, #8]\nadd x1, x1, x2\nldr x0, [x1]\nret'
bad  "ld1 to a lane starts the turn" 0 3 lane-chain $'_f: ld1 {v0.s}[0], [x0], #4\nscvtf v1.4s, v0.4s\nfadd v2.4s, v1.4s, v1.4s\nstr q2, [x1], #16\nsubs x2, x2, #1\nb.ne _f\nret'
good "ldr s first, then lanes" $'_f: ldr s0, [x0], #4\nld1 {v0.s}[1], [x0], #4\nstr d0, [x1], #8\nsubs x2, x2, #1\nb.ne _f\nret'
bad  "eor to zero" 0 3 zero-idiom $'_f: eor v0.16b, v0.16b, v0.16b\nret'
bad  "sub to zero" 0 3 zero-idiom $'_f: sub x0, x0, x0\nret'
good "movi to zero" $'_f: movi v0.2d, #0\nmov x0, #0\nret'

bad  "double loaded over a float that is still needed" 0 5 half-read $'_f: ldr d1, [x0]\nstr d1, [x1]\nstr s1, [x1, #8]\nret'
good "a pair of floats loaded as one double" $'_f: ldr d1, [x0]\nfmov s0, s1\nstr s1, [x1, #8]\nret'
good "double, then the float loaded again" $'_f: ldr d1, [x0]\nstr d1, [x1]\nldr s1, [x0, #8]\nstr s1, [x1, #8]\nret'

echo "== values across a call"
bad  "x9 read after bl" 1 7 dead-reg "_f: ${IN}mov x9, #1
bl _g
add x0, x0, x9$OUT"
bad  "argument left over from the call before" 1 7 dead-reg "_f: ${IN}mov w2, #5
bl _g
bl _memcpy$OUT"
bad  "x1 left over from strcmp" 1 6 dead-reg "_f: ${IN}bl _strcmp
add x0, x0, x1$OUT"
bad  "x0 read after free" 1 6 dead-reg "_f: ${IN}bl _free
add x0, x0, #1$OUT"
good "x19 across a call" "_f: ${IN}str x19, [sp, #16]
mov x19, #1
bl _g
add x0, x0, x19
ldr x19, [sp, #16]$OUT"
good "results x0 x1 v0-v3" "_f: ${IN}bl _g
add x0, x0, x1
fadd d0, d2, d3$OUT"
bad  "dead only around a loop" 1 6 dead-reg "_f: ${IN}mov x10, #3
1: subs x10, x10, #1
bl _g
b.ne 2f
b 1b
2:$OUT"
bad  "v16 after bl" 1 8 dead-reg "_f: ${IN}movi v16.16b, #1
bl _g
mov w9, #1
str q16, [x0]$OUT"
D8="stp d8, d9, [sp, #16]"; L8="ldp d8, d9, [sp, #16]"
bad  "upper half of v8 after bl" 1 8 dead-upper "_f: ${IN}$D8
movi v8.16b, #1
bl _g
add v0.16b, v0.16b, v8.16b
$L8$OUT"
good "low half of v8 after bl" "_f: ${IN}$D8
fmov d8, #1.0
bl _g
fadd d0, d0, d8
$L8$OUT"

echo "== local leaves"
LEAF=$'\nleaf: mov x10, #7\nadd x0, x0, x10\nret'
bad  "register a leaf happens to spare (info)" 0 8 relies-on-leaf "_f: ${IN}mov x9, #1
mov x0, #2
bl leaf
add x0, x0, x9$OUT$LEAF" 
bad  "register the leaf overwrites" 1 8 dead-reg "_f: ${IN}mov x10, #1
mov x0, #2
bl leaf
add x0, x0, x10$OUT$LEAF"
good "leaf used by the ABI" "_f: ${IN}mov x0, #2
bl leaf$OUT$LEAF"
bad  "leaf needs x11, the caller never sets it" 1 7 uninit "_f: ${IN}mov x0, #2
nop
bl leaf$OUT
leaf: add x0, x0, x11
ret"
good "leaf needs x11, the caller sets it" "_f: ${IN}mov x0, #2
mov x11, #3
bl leaf$OUT
leaf: add x0, x0, x11
ret"

TWO=$'\n_two: cbz x1, 1f\nstr x1, [x0]\n1: ret'
bad  "second argument never set" 0 7 stale-arg "_f: ${IN}bl _ext
mov x0, x29
bl _two$OUT$TWO"
good "second argument set" "_f: ${IN}bl _ext
mov x0, x29
mov x1, #0
bl _two$OUT$TWO"
good "two results handed on" "_f: ${IN}bl _ext
bl _two$OUT$TWO"
good "own second argument handed on" "_f: ${IN}mov x0, x29
bl _two$OUT$TWO"
PRIV=$'\nleaf: fmov d8, d0\nfadd d0, d8, d8\nret'
bad  "private leaf spoils d8 of the public caller" 1 5 callee-saved "_f: ${IN}bl leaf$OUT$PRIV"
printf '%s%s\n' "$PRE" "_f: ${IN}str d8, [sp, #16]
bl leaf
ldr d8, [sp, #16]$OUT$PRIV" > t.s
want "private leaf spoils d8, the caller saved it" 0 ' 0 errors, 0 warnings, 1 info' "$MC" lint --os darwin t.s

echo "== callee-saved, x30, sp"
bad  "x19 never saved" 1 4 callee-saved $'_f: nop\nmov x19, x0\nadd x0, x19, #1\nret'
bad  "x19 not restored on one path" 1 10 callee-saved $'_f: str x19, [sp, #-16]!\nmov x19, x0\ncbz x0, 1f\nldr x19, [sp], #16\nret\n1: mov x0, #1\nadd sp, sp, #16\nret'
good "x19 restored on both paths" $'_f: str x19, [sp, #-16]!\nmov x19, x0\ncbz x0, 1f\nldr x19, [sp], #16\nret\n1: mov x0, #1\nldr x19, [sp], #16\nret'
bad  "restore slots swapped" 1 6 callee-saved $'_f: stp x19, x20, [sp, #-16]!\nmovi d0, #0\nldp x20, x19, [sp], #16\nret'
bad  "d8 never saved" 1 3 callee-saved $'_f: fmov d8, d0\nfadd d0, d8, d8\nret'
good "d8 saved, sp moved in two steps" $'_f: sub sp, sp, #32\nstp d8, d9, [sp, #16]\nfmov d8, d0\nfadd d0, d8, d8\nldp d8, d9, [sp, #16]\nadd sp, sp, #32\nret'
bad  "smstart wipes d8-d15" 1 3 callee-saved $'_f: smstart\nsmstop\nret'
bad  "bl without saving x30" 1 4 lr $'_f: nop\nbl _g\nret'
good "tail call" $'_f: mov x0, #1\nb _g'
bad  "x30 saved, not restored" 1 6 lr $'_f: str x30, [sp, #-16]!\nbl _g\nadd sp, sp, #16\nret'
bad  "sp off at ret" 1 5 sp-balance $'_f: sub sp, sp, #32\nstr x0, [sp]\nret'
bad  "sp differs where paths meet" 1 5 sp-balance $'_f: cbz x0, 1f\nsub sp, sp, #16\n1: mov x0, #0\nret'
good "sp reset from x29 after a push loop" "_f: ${IN}1: str x0, [sp, #-16]!
subs x0, x0, #1
b.ne 1b
mov sp, x29$OUT"
bad  "sp misaligned at bl" 1 5 sp-align $'_f: str x30, [sp, #-16]!\nsub sp, sp, #8\nbl _g\nadd sp, sp, #8\nldr x30, [sp], #16\nret'
bad  "sp misaligned at an access" 1 3 sp-align $'_f: str x0, [sp, #-8]!\nldr x0, [sp], #8\nret'
good "alloca" "_f: ${IN}sub sp, sp, x0, lsl #4
mov x0, sp
bl _g
mov sp, x29$OUT"

echo "== x18, flags, unwritten registers, dead code"
bad  "x18" 1 3 x18 $'_f: mov x18, x0\nmov x0, x18\nret'
printf '.text\n.globl f\nf: mov x18, x0\nmov x0, x18\nret\n' > l.s
want "x18 is free on Linux" 0 ' 0 errors, 0 warnings' "$MC" lint --os linux l.s
bad  "flags without a setter on one path" 1 5 flags $'_f: cbz x1, 1f\ncmp x0, #3\n1: cset w0, eq\nret'
bad  "flags across a call" 1 7 flags "_f: ${IN}cmp x0, #3
bl _g
cset w0, eq$OUT"
bad  "add does not set flags" 1 4 flags $'_f: add x0, x0, #1\nb.eq 1f\nmov x0, #0\n1: ret'
good "flags survive loads and moves" $'_f: subs x1, x1, #1\nldr x0, [x0]\nadd x0, x0, #1\ncsel x0, x0, x1, eq\nret'
bad  "accumulator never cleared" 1 3 uninit $'_f: add x9, x9, x0\nsubs x0, x0, #1\nb.ne _f\nmov x0, x9\nret'
good "accumulator cleared, also by bic" $'_f: bic x9, x9, x9\n1: add x9, x9, x0\nsubs x0, x0, #1\nb.ne 1b\nmov x0, x9\nret'
bad  "x19 used, never set" 1 3 uninit $'_f: add x0, x19, #1\nret'
bad  "unwritten on one path (warn)" 0 5 uninit $'_f: cbz x0, 1f\nmov x9, #1\n1: add x0, x0, x9\nret'
bad  "movk without movz" 1 3 uninit $'_f: movk x9, #1, lsl #16\nmov x0, x9\nret'
bad  "unreachable code (warn)" 0 4 unreachable $'_f: ret\nmov x0, #1\nret'
bad  "function nobody calls (warn)" 0 4 unreachable $'_f: ret\nlost: mov x0, #1\nret'
good "data after ret" $'_f: ret\n.long 1, 2, 3\n.asciz "text"'
good "function used through a table" $'_f: ret\ncb: mov x0, #1\nret\n.section __DATA,__const\n.p2align 3\n.quad cb'
good "jump table of branches" $'_f: and x0, x0, #1\nadr x9, 2f\nadd x9, x9, x0, lsl #2\nbr x9\n2: b 3f\nb 4f\n3: mov x0, #5\nret\n4: mov x0, #6\nret'
bad  "end of function without ret" 1 4 falls-off $'_f: mov x0, #1\nadd x0, x0, #1'
bad  "running into data" 1 3 falls-off $'_f: mov x0, #1\n.long 0, 0\n.globl _h\n_h: ret'
good "no ret after exit" "_f: ${IN}mov w0, #1
bl _exit"
good "exit by syscall" $'_f: mov x0, #0\nmov x16, #1\nsvc #0x80'
bad  "negative w index (info)" 0 4 neg-index $'_f: sub w1, w1, #1\nldr w0, [x0, x1, lsl #2]\nret'
good "same index, sign-extended" $'_f: sub w1, w1, #1\nldr w0, [x0, w1, sxtw #2]\nret'
good "31 - (0..15) cannot be negative" $'_f: and w1, w1, #15\nmov w2, #31\nsub w1, w2, w1\nldr w0, [x0, x1, lsl #2]\nret'

echo "== Darwin variadics and objc"
fmt() { printf '\n.section __TEXT,__cstring,cstring_literals\nL0: .asciz "%s"' "$1"; }
LA=$'adrp x0, L0@PAGE\nadd x0, x0, L0@PAGEOFF\n'
bad  "printf arguments in registers" 1 8 variadic "_f: ${IN}${LA}mov x1, #7
bl _printf$OUT$(fmt '%d\n')"
bad  "printf with one of two stored" 1 9 variadic "_f: ${IN}sub sp, sp, #16
str x0, [sp]
${LA}bl _printf
add sp, sp, #16$OUT$(fmt '%d %.*f\n')"
good "printf with both stored" "_f: ${IN}sub sp, sp, #16
stp x0, x1, [sp]
${LA}bl _printf
add sp, sp, #16$OUT$(fmt '%d %s 100%%\n')"
good "printf without conversions" "_f: ${IN}${LA}bl _printf$OUT$(fmt 'plain 5%%')"
bad  "open O_CREAT, mode in x2" 1 7 variadic "_f: ${IN}mov w1, #0x601
mov w2, #420
bl _open$OUT"
good "open O_CREAT, mode on the stack" "_f: ${IN}mov w1, #0x601
mov w9, #420
str x9, [sp, #-16]!
bl _open
add sp, sp, #16$OUT"
good "open without O_CREAT" "_f: ${IN}mov w1, #0
bl _open$OUT"
bad  "fcntl F_SETFL" 1 7 variadic "_f: ${IN}mov w1, #4
mov w2, #4
bl _fcntl$OUT"
good "fcntl F_GETFL" "_f: ${IN}mov w1, #3
bl _fcntl$OUT"
bad  "ioctl with a pointer in x2" 1 7 variadic "_f: ${IN}movz x1, #0x7468
movk x1, #0x4008, lsl #16
bl _ioctl$OUT"
II=$'\n.section __DATA,__objc_imageinfo,regular,no_dead_strip\n.long 0, 64'
NS=$'\n.section __DATA,__cfstring\n.p2align 3\ncf: .quad ___CFConstantStringClassReference, 0x7c8, L0, 2'
send() { printf '_f: %sadrp x2, cf@PAGE\nadd x2, x2, cf@PAGEOFF\n%s\nbl "_objc_msgSend$stringWithFormat:"\nadd sp, sp, #0%s%s%s%s' "$IN" "$1" "$OUT" "$(fmt '%d')" "$NS" "$2"; }
bad  "stringWithFormat: argument in x3" 1 8 variadic "$(send 'mov x3, #1' "$II")"
SELREF=$'\n.section __TEXT,__objc_methname,cstring_literals\nL1: .asciz "stringWithFormat:"\n.section __DATA,__objc_selrefs,literal_pointers,no_dead_strip\n.p2align 3\nL2: .quad L1'
raw() { printf '_f: %s%sadrp x2, cf@PAGE\nadd x2, x2, cf@PAGEOFF\nadrp x1, L2@PAGE\nldr x1, [x1, L2@PAGEOFF]\nbl _objc_msgSend%s%s%s%s%s' "$IN" "$1" "$2" "$(fmt '%d')" "$NS" "$SELREF" "$II"; }
bad  "same send through a selref" 1 9 variadic "$(raw '' "$OUT")"
good "same send, argument stored" "$(raw $'str x3, [sp, #-16]!\n' $'\nadd sp, sp, #16'"$OUT")"
bad  "msgSend stub without imageinfo" 1 5 imageinfo "_f: ${IN}bl _objc_msgSend\$run$OUT"
good "msgSend stub with imageinfo" "_f: ${IN}bl _objc_msgSend\$run$OUT$II"

echo "== tool"
mkdir -p inc; printf '.macro ONE\n  mov x0, #N\n.endm\n' > inc/m.inc
printf '.include "m.inc"\n.text\n.globl _f\n_f: ONE\nret\n' > i.s
want "include folder and symbol" 0 ' 0 errors' "$MC" lint -I inc -D N=1 i.s
want "a missing include names -I" 2 'folder with -I' "$MC" lint i.s
printf '%s%s\n' "$PRE" $'_f: nop\nmov x19, x0\nret' > b.s
want "save the findings" 0 '1 findings saved' "$MC" lint --save b.txt b.s
printf '%s%s\n' "$PRE" $'_f: nop\nnop\nnop\nmov x19, x0\nret' > b.s
want "known finding stays quiet when its line moves" 0 ' 0 errors.* 1 known' "$MC" lint --baseline b.txt b.s
printf '%s%s\n' "$PRE" $'_f: nop\nmov x19, x0\nmov x20, x0\nret' > b.s
want "new finding shows beside the known one" 1 'b.s:5 callee-saved x20' "$MC" lint --baseline b.txt b.s
good "suppression on the line" $'_f: mov x0, x18 // lint: ok x18 the test wants it\nret' 
bad  "suppression of another code" 1 3 x18 $'_f: mov x0, x18 // lint: ok flags\nret'
good "suppression in the comment above" $'_f: nop\n// lint: ok uninit, x18\nmov x0, x18\nret'
printf '.text\n.globl _f\n.macro two\nbl _g\nadd x0, x0, x9\n.endm\n_f: str x30, [sp, #-16]!\nmov x9, #1\ntwo\nldr x30, [sp], #16\nret\n' > m.s
want "bug in a macro reports the line of its use" 1 '^m\.s:9 dead-reg' "$MC" lint m.s
printf '.text\n.globl _a\n_a: str x30, [sp, #-16]!\nmov x9, #1\nbl _b\nadd x0, x0, x9\nldr x30, [sp], #16\nret\n' > a.s
printf '.text\n.globl _b\n_b: mov x9, #2\nret\n' > b.s
want "two files: callee in the other one" 1 '^a\.s:6 dead-reg .*_b overwrites it' "$MC" lint a.s b.s
printf 'f:\naa0003f3 ; mov x19, x0\n91000660 ; add x0, x19, #1\nd65f03c0 ; ret\n' > w.words
want "words listing, its own lines" 1 '^w\.words:2 callee-saved' "$MC" lint w.words
printf 'f:\naa0003e9 ; mov x9, x0\n91000520 ; add x0, x9, #1\nd65f03c0 ; ret\n' > w.words
want "clean words listing" 0 ' 0 errors, 0 warnings' "$MC" lint w.words
want "json" 1 '"code": "dead-reg"' "$MC" lint --json a.s b.s
printf '.intel_syntax noprefix\nmov rax, 1\nret\n' > x.s
want "x86-64 .s refused" 2 'AArch64 only' "$MC" lint x.s
printf '.arch x86_64\nc3 ; ret\n' > x.words
want "x86-64 words refused" 2 'AArch64 only' "$MC" lint x.words
want "--arch x86_64 refused" 2 'AArch64 only' "$MC" lint --arch x86_64 a.s
printf "bogus x0\\n" > e.s
want "source that does not assemble" 2 "does not assemble" "$MC" lint e.s

echo "== real programs stay silent"
want "plasma" 0 ' 0 errors, 0 warnings' "$MC" lint "$ROOT"/examples/plasma/*.s
want "bitboard" 0 ' 0 errors, 0 warnings' "$MC" lint "$ROOT/examples/bitboard/core.words"
for k in b64enc dotf32 jsonscan lineclear sgemm; do want "kernel $k" 0 ' 0 errors, 0 warnings' "$MC" lint "$ROOT/assets/kernels/$k.s"; done
for k in m01_variadic m04_redzone m06_syscall m09_pac m10_jit m11_objc m12_metal m13_window m17_cost l1_arm64; do
  want "proof $k" 0 ' 0 errors, 0 warnings' "$MC" lint "$ROOT/tests/proofs/$k.s"; done
printf '.text\n.globl _f\n_f: mov x19, x0\nfmov d8, x1\nbl _g\nadd x0, x0, x19\nfmov x1, d8\nret\n_g: ret\n' > "$T/fr.s"
want "frame for a caller" 1 'stp x29, x30, \[sp, #-48\]!; mov x29, sp; str x19, \[sp, #16\]; str d8, \[sp, #32\]' "$MC" lint "$T/fr.s"
printf '.text\n.globl _f\n_f: stp x29, x30, [sp, #-48]!\nmov x29, sp\nstr x19, [sp, #16]\nstr d8, [sp, #32]\nmov x19, x0\nfmov d8, x1\nbl _g\nadd x0, x0, x19\nfmov x1, d8\nldr d8, [sp, #32]\nldr x19, [sp, #16]\nldp x29, x30, [sp], #48\nret\n_g: ret\n' > "$T/fx.s"
want "the printed frame repairs it" 0 ' 0 errors, 0 warnings' "$MC" lint "$T/fx.s"
printf '.text\n.globl _f\n_f: mov x19, x0\nldr q9, [x1]\nstr q9, [x19]\nret\n' > "$T/fl.s"
want "a leaf gets free registers" 1 'x19 -> x9, v9 -> v16' "$MC" lint "$T/fl.s"
for k in argmin prefix; do want "example $k" 0 ' 0 errors, 0 warnings' "$MC" lint "$ROOT/examples/$k/$k.s"; done
python3 -c 'import shutil,sys; shutil.rmtree(sys.argv[1])' "$T"
echo "test_lint: $P passed, $F failed"; [ $F = 0 ]
