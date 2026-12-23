#!/bin/sh
# mc step: shows what each instruction changed, and names the instruction and registers behind a fault.
root=$(cd "$(dirname "$0")/.." && pwd); mc="$root/scripts/mc"; core="$root/examples/bitboard/core.words"
case "$(uname -s)-$(uname -m)" in Darwin-arm64|Linux-aarch64) ;; *) echo "SKIP: mc step needs an arm64 Mac or Linux host"; exit 0;; esac
t=$(mktemp -d); trap 'rm -rf "$t"' EXIT; bad=0
# case NAME EXIT-CODE 'regex;regex;...' ARGS...     every regex must match the output
case_() {
  name=$1 want=$2 pats=$3; shift 3
  "$mc" step "$@" >"$t/out" 2>&1 </dev/null; rc=$?
  miss=""; [ $rc = "$want" ] || miss="exit $rc, want $want"
  old=$IFS; IFS=';'; set -f
  for p in $pats; do grep -Eq -- "$p" "$t/out" || miss="$miss [no match: $p]"; done
  set +f; IFS=$old
  if [ -z "$miss" ]; then echo "PASS $name"; else echo "FAIL $name: $miss"; head -20 "$t/out"; bad=1; fi
}
B=b=u16:0xe007x28,0xffffx8

case_ "one-off text" 0 'x0 = 5;x0 5 -> 40;end of code after 2' -e "mov x0, #5; lsl x0, x0, #3"
case_ "flags and branches" 0 'flags ---- -> -ZC-;b.eq .*taken to;cbz .*not taken' -e "mov x1,#1; cmp x1,#1; b.eq 1f; nop; 1: cbz x1,1b"
case_ "floats as floats" 0 's0 = 1\.5;d3 2\.0 -> 1\.414213;v4\.4s = all 1\.5;v6\.4s = \{-1 -1 -1 0\}' \
  -e "ldr s0,[x0]; fadd s0,s0,s0; scvtf d3,w1; fsqrt d3,d3; fmov v4.4s,#1.5; fadd v4.4s,v4.4s,v5.4s; fcmgt v6.4s,v4.4s,#0.0" \
  --set x0=@f,w1=2,v5.4s=1.5,2,3,-4 --buf f=f32:1.5
case_ "stack, call, labels" 0 'sp sp0 -> sp0-16;\[sp0-16\] = \{\?x29 caller\};bl f .*to f;sp sp0-16 -> sp0;x0 = 8' \
  -e "stp x29,x30,[sp,#-16]!; mov x9,#7; bl f; ldp x29,x30,[sp],#16; ret; f: add x0,x9,#1; ret"
case_ "exclusive pair finishes" 0 'ran as one unit;\[@m\] 7 -> 10' -e "1: ldaxr w9,[x0]; add w9,w9,#3; stlxr w10,w9,[x0]; cbnz w10,1b; ret" --set x0=@m --buf m=u32:7

if [ -f "$core" ]; then
case_ "core_fits: free" 0 'x8 = @b\+8;returned after 7 steps, x0 = 1' "$core" --sym core_fits --set x0=@b,x1=0x660,w2=0,w3=4 --buf $B
case_ "core_fits: wall" 0 'returned after 7 steps, x0 = 0' "$core" --sym core_fits --set x0=@b,x1=0x660,w2=3,w3=4 --buf $B
case_ "core_drop: rests on the floor" 0 'v1\.8h = all 0x0660;v5\.16b = x\{01 02 04 08;returned after 60 steps, x0 = 27' "$core" --sym core_drop --set x0=@b,x1=0x660,w2=0,w3=4 --buf $B
case_ "core_sweep: two full rows, loop collapsed" 0 'x8 @b\+54 -> @b\+52;25 more passes of row \(steps 27-276\);b.ne fill .*taken to fill;returned after 302 steps, x0 = 2' \
  "$core" --sym core_sweep --set x0=@b,x1=@c --buf b=u16:0xe007x24,0xffff,0xe00f,0xffff,0xf007,0xffffx8 --buf c=zero:512 --max 400
[ "$(wc -l <"$t/out")" -lt 60 ] && echo "PASS collapsed output is short" || { echo "FAIL collapsed output is long"; bad=1; }
case_ "--until label, --last, --regs" 0 'earlier steps;x9, x9, x15, lsl #1 *(x9 .*)?$;stopped before fill' "$core" --sym core_sweep --until fill --last 12 --regs x9 --max 400 \
  --set x0=@b,x1=@c --buf b=u16:0xe007x27,0xffffx9 --buf c=zero:512
case_ "fault: one row past the board" 1 'FAULT in step 2 at _core_fits\+0x4: ldr x8, \[x8\];read 8 bytes at @b\+66: past the end of @b \(72 bytes\);x8 = @b\+66 \(step 1: add x8' \
  "$core" --sym core_fits --set x0=@b,x1=0x660,w2=0,w3=33 --buf $B
fi

case_ "fault: one byte over" 1 'FAULT in step 2;read 1 bytes at @b\+3: past the end;x1 = 3 \(from --set\)' -e "ldrb w2,[x0]; ldrb w2,[x0,x1]" --set x0=@b,x1=3 --buf b=001122
case_ "fault: pointer never set" 1 'x5 = \?x5 \(never set' -e "ldr x1,[x5]"
case_ "before the buffer" 0 'OUT OF BOUNDS: @b-1' -e "ldurb w1,[x0,#-1]" --set x0=@b --buf b=001122
case_ "fault: null write" 1 'cannot write 8 bytes at 0x0: a null' -e "mov x1,#0; str x0,[x1]" --set x0=1
case_ "fault: sp misaligned" 1 'sp is not 16-byte aligned' -e "sub sp,sp,#8; str xzr,[sp]"
case_ "fault: wild branch" 1 'jumps to 0x40, outside the code' -e "mov x1,#64; br x1"
case_ "fault: illegal word" 1 'illegal instruction' -e "udf #0"
case_ "runaway loop" 1 'more passes;STOPPED at --max 200' -e "1: add x0,x0,#1; b 1b" --set x0=0
case_ "self branch" 1 'STOPPED at --max 50' -e "b ." --max 50
case_ "ABI: x19 and d8 clobbered" 1 'ABI BROKEN: x19 d8' -e "mov x19,#1; movi d8,#0; ret"
case_ "unset source register" 0 'x3 was never set' -e "add x0,x3,#1"

printf 'f:\nd2800540 ; mov x0, #43\nd65f03c0 ; ret\n' >"$t/w.words"
case_ "wrong word is named, then run as written" 1 'wrote 42 .*need 43;WRONG WORDS;x0 = 42' "$t/w.words"
printf 'f:\nd2800540 ; mov x0, #42\nk:\n.quad 1\n' >"$t/d.words"
case_ "fall into data" 1 'ran into data at k' "$t/d.words"
printf '\100\005\200\322\300\003\137\326' >"$t/a.bin"
case_ "raw .bin" 0 'returned after 2 steps, x0 = 42' "$t/a.bin"
"$mc" step - <"$t/d.words" 2>&1 | grep -q 'ran into data at k' && echo "PASS stdin" || { echo "FAIL stdin"; bad=1; }
"$mc" step "$t/a.bin" --json | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["ok"] and d["x"][0]=="0x2a" and len(d["trace"])==2' \
  && echo "PASS --json" || { echo "FAIL --json"; bad=1; }
printf '.arch x86_64\n90 ; nop\n' >"$t/x.words"
case_ "x86-64 refused" 2 'arm64 code only' "$t/x.words"
case_ "bad buffer name" 2 "no buffer 'zz'" -e "nop" --set x0=@zz
exit $bad
