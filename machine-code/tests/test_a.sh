#!/bin/sh
# Lane A tests: enc, dis, probe, insn, race. No arguments. Prints PASS/FAIL per case, exits 1 on any failure.
# MC_ARCH=x86_64 on an Apple Silicon Mac runs the x86 half under Rosetta.
here=$(cd "$(dirname "$0")" && pwd)
mc="$here/../scripts/mc"
T=$(mktemp -d "${TMPDIR:-/tmp}/mc-test-a.XXXXXX")
trap 'cd /; rm -f "$T"/*; rmdir "$T"' EXIT
fails=0
ok()  { echo "PASS  $1"; }
bad() { echo "FAIL  $1"; sed 's/^/      /' "$T/out" | head -20; fails=$((fails+1)); }
# t NAME WANT_RC REGEX cmd...   passes when the exit code matches and the output matches the regex
t() { n=$1 rc=$2 re=$3; shift 3; "$@" >"$T/out" 2>&1; r=$?
      if [ $r -eq "$rc" ] && grep -Eq -- "$re" "$T/out"; then ok "$n"; else echo "(rc $r, want $rc, /$re/)" >>"$T/out"; bad "$n"; fi; }
# num NAME LOW HIGH FIELD cmd...   FIELD is a python expression over the JSON object r. Three tries: the machine is noisy.
num() { n=$1 lo=$2 hi=$3 f=$4; shift 4; i=0
      while [ $i -lt 3 ]; do i=$((i+1)); "$@" --json >"$T/out" 2>&1
        python3 -c "import json,sys; r=json.load(open('$T/out')); v=$f; print(v); sys.exit(not ($lo <= v <= $hi))" >"$T/v" 2>&1 && { ok "$n ($(cat "$T/v"))"; return; }; done
      cat "$T/v" >>"$T/out"; bad "$n"; }
py() { (cd "$here/../scripts" && python3 -B -c "from mclib.common import *
$1"); }
arch=$(py 'print(host()["arch"])')
os=$(uname -s)
cd "$T" || exit 1
# t for the architecture named first; the other one needs clang and llvm-objdump
x() { a=$1; shift; if [ "$a" = "$arch" ] || py 'import sys; sys.exit(not (find_tool("clang") and (find_tool("llvm-objdump") or host()["os"]=="darwin")))'; then t "$@"; else echo "SKIP  $1: no clang + llvm-objdump for $a"; fi; }

# ---------------------------------------------------------------- dispatcher, enc, dis
t "mc lists commands"            0 'race +' "$mc"
t "unknown command"              2 'no command' "$mc" nope
x arm64 "enc arm64 word"               0 'd2800540 ; mov x0, #(0x2a|42)' "$mc" enc --arch arm64 "mov x0, #42"
x arm64 "enc arm64 local branch"       0 '17ffffff ; b 0x0' "$mc" enc --arch arm64 "a: nop; b a"
x x86_64 "enc x86 intel syntax"         0 '48 03 43 08' "$mc" enc --arch x86_64 "add rax,[rbx+8]"
x arm64 "dis arm64 with origin"        0 '1008: 17ffffff ; b 0x1004' "$mc" dis --arch arm64 --org 0x1000 d2800540 d503201f 17ffffff
x x86_64 "dis x86 bytes"                0 'syscall' "$mc" dis --arch x86_64 48c7c02a000000 0f05
x arm64 "enc rejects nonsense"         2 'does not assemble' "$mc" enc --arch arm64 "bogus x0"
x arm64 "enc rejects external symbol"  2 'refers to' "$mc" enc --arch arm64 "bl outside_fn"
x arm64 "dis rejects non hex"          2 'is not hex' "$mc" dis --arch arm64 zzzz
x arm64 "enc takes unquoted asm"       0 '8b020020' "$mc" enc --arch arm64 add x0, x1, x2
x arm64 "enc keeps two statements apart" 0 'd65f03c0' "$mc" enc --arch arm64 nop ret
x arm64 "enc refuses empty text"       2 'nothing to encode' "$mc" enc --arch arm64 ""
x arm64 "enc keeps ; inside a string"  0 '3b ' "$mc" enc --arch arm64 '.ascii "a;b"'
x x86_64 "enc x86 resolves its own labels" 0 'e8 00 00 00 00 .*call 0xc' "$mc" enc --arch x86_64 "lea rax,[rip+foo]; call foo; foo: ret"
command -v clang >/dev/null && t "enc windows flavour (COFF object)" 0 'b8 01 00 00 00' "$mc" enc --arch x86_64 --os windows "mov eax, 1"
t "dis names a missing file"     2 'no such file' "$mc" dis nofile.bin
t "dis bad --org"                2 'org takes a number' "$mc" dis --org zz 90909090
: >empty.bin; t "dis refuses an empty file" 2 'is empty' "$mc" dis empty.bin
[ "$os" = Darwin ] && t "dis takes a slice of a universal binary" 0 '(stp|push|add|sub|pac)' sh -c '"$1" dis /bin/ls | head -40' x "$mc"
x arm64 "python assemble/disassemble round trip" 0 'same' py 'b=assemble("add x1,x2,x3\nfmla v0.4s,v1.4s,v2.4s","arm64")
r=disassemble(b,"arm64",64); print("same" if [x[0] for x in r]==[64,68] and b"".join(x[1] for x in r)==b else r)'

# ---------------------------------------------------------------- probe
t "probe json"                   0 '"traps"' "$mc" probe --json
num "probe: add chain cost" 0.97 1.06 'r["ghz"]["add_chain_cycles"] or 1.0' "$mc" probe

# ---------------------------------------------------------------- insn: known answers
if [ "$arch" = arm64 ]; then A="add x0,x1,x2"; M="mul x0,x1,x2"; F="fmul d0,d1,d2"; L="ldr x0,[x1]"; B="add x0,x0,x1"; W="add w0,w0,w1; eor w0,w0,w1; add w0,w0,w1"
else A="add rax,rbx"; M="imul rax,rbx"; F="mulsd xmm0,xmm1"; L="mov rax,[rbx]"; B="add rax,rbx"; W="add eax,ecx; xor eax,ecx; add eax,ecx"; fi
num "unit: dependent add chain = 1.00" 0.98 1.02 'r["unit"]' "$mc" insn "$A"
num "add latency = 1"            0.98 1.03 'r["latency"][-1]["cycles"]' "$mc" insn "$A"
num "add throughput beats 1 per cycle" 0.05 0.6 'r["rtput"]' "$mc" insn "$A" --tput
num "mul latency 3..4"           2.9 4.2 'r["latency"][-1]["cycles"]' "$mc" insn "$M"
num "fmul chain 3..5"            2.9 5.2 'r["latency"][-1]["cycles"]' "$mc" insn "$F"
num "L1 pointer chase 3..5"      2.9 5.3 'r["latency"][0]["cycles"]' "$mc" insn "$L"
num "chase outside L1 is slower" 10 400 'r["latency"][0]["cycles"]' "$mc" insn "$L" --lat --ws 4M
num "raw self-feeding add = 1"   0.98 1.03 'r["cycles_per_block"]' "$mc" insn --raw "$B"
num "raw block of 3 dependent = 3" 2.95 3.06 'r["cycles_per_block"]' "$mc" insn "$W"
MC_NO_PMC=1; export MC_NO_PMC
num "clock path agrees: add = 1" 0.95 1.06 'r["latency"][-1]["cycles"]' "$mc" insn "$A"
num "clock path agrees: mul"     2.8 4.3 'r["latency"][-1]["cycles"]' "$mc" insn "$M"
unset MC_NO_PMC
num "insn: your label 1: is not the loop's" 0.97 1.05 'r["cycles_per_block"]' "$mc" insn --raw "$B; 1:"
t "insn: an endless block is stopped" 1 'never ends' "$mc" insn "1: $([ "$arch" = arm64 ] && echo b || echo jmp) 1b"
t "insn rejects a typo"          2 'does not assemble' "$mc" insn "addd x0,x1"
[ "$arch" = arm64 ] && t "insn names an illegal instruction" 1 'SIGILL' "$mc" insn --raw ".inst 0"

# ---------------------------------------------------------------- race
cat >sum.c <<'E'
#include <stdint.h>
#include <stddef.h>
uint64_t sum8(const uint8_t *p, size_t n) { uint64_t s = 0; for (size_t i = 0; i < n; i++) s += p[i]; return s; }
E
cat >lib.c <<'E'
#include <stdint.h>
#include <stddef.h>
void rev(int32_t *a, size_t n) { for (size_t i = 0, j = n; i + 1 < j; i++) { int32_t t = a[i]; a[i] = a[--j]; a[j] = t; } }
void *find(const uint8_t *s, int32_t c, size_t n) { for (size_t i = 0; i < n; i++) if (s[i] == (uint8_t)c) return (void *)(s + i); return 0; }
float dot(const float *a, const float *b, size_t n) { float s = 0; for (size_t i = 0; i < n; i++) s += a[i] * b[i]; return s; }
uint32_t low(uint32_t a, uint8_t b) { return a / 3 + b; }
int64_t many(int32_t a, double x, int64_t b, int32_t c, int32_t d, int32_t e, int32_t f, int32_t g, int32_t h, uint8_t i, int32_t j, float y, int64_t k)
{ return a + 2 * b + 3ll * c + 4ll * d + 5ll * e + 6ll * f + 7ll * g + 8ll * h + 9 * i + 10ll * j + 11 * k + (x > 0) + 2 * (y > 0); }
float fmax1(float a, float b) { return a > b ? a : b; }
E
S="u64 (in u8 p[n], size n)"
CC=$(command -v clang || command -v gcc || command -v cc); AF=; [ "$os" = Darwin ] && AF="-arch $arch"
NL='\
'
m() { sed "$2" good.s >"$1"; cmp -s good.s "$1" && { echo "FAIL  mutation $1 changed nothing"; fails=$((fails+1)); }; }
if [ "$arch" = arm64 ]; then N=-mcpu=native
cat >good.s <<'E'
.globl sum8
.p2align 4
sum8:
  mov x8, x0
  mov x0, #0
  subs x1, x1, #64
  b.lo 2f
  movi v0.2d, #0
  movi v1.2d, #0
  movi v2.2d, #0
  movi v3.2d, #0
1:
  ldp q4, q5, [x8], #32
  ldp q6, q7, [x8], #32
  uaddlp v4.8h, v4.16b
  uaddlp v5.8h, v5.16b
  uaddlp v6.8h, v6.16b
  uaddlp v7.8h, v7.16b
  uaddlp v4.4s, v4.8h
  uaddlp v5.4s, v5.8h
  uaddlp v6.4s, v6.8h
  uaddlp v7.4s, v7.8h
  uadalp v0.2d, v4.4s
  uadalp v1.2d, v5.4s
  uadalp v2.2d, v6.4s
  uadalp v3.2d, v7.4s
  subs x1, x1, #64
  b.hs 1b
  add v0.2d, v0.2d, v1.2d
  add v2.2d, v2.2d, v3.2d
  add v0.2d, v0.2d, v2.2d
  addp d0, v0.2d
  fmov x0, d0
2:
  adds x1, x1, #64
  b.eq 4f
3:
  ldrb w9, [x8], #1
  add x0, x0, x9
  subs x1, x1, #1
  b.ne 3b
4:
  ret
E
m x19.s   "s/movi v3.2d, #0/movi v3.2d, #0${NL}  mov x19, #7/"
m v9.s    "s/movi v3.2d, #0/movi v3.2d, #0${NL}  movi v9.2d, #0/"
m v9hi.s  "s/movi v3.2d, #0/movi v3.2d, #0${NL}  mov v9.d[1], x8/"
m over.s  "s/ldrb w9, \[x8\], #1/ldrh w9, [x8], #1${NL}  and w9, w9, #255/"
m under.s "s/mov x0, #0/ldurb w0, [x8, #-1]${NL}  mov x0, #0/"
m wrong.s "s/add v2.2d, v2.2d, v3.2d/nop/"
m sp.s    "s/^  ret/  sub sp, sp, #16${NL}  ret/"
m frame.s "s/^  ret/  str x0, [sp]${NL}  ret/"
m inw.s   "s/mov x0, #0/mov x0, #0${NL}  cbz x1, 4f${NL}  ldrb w9, [x8]${NL}  eor w9, w9, #1${NL}  strb w9, [x8]/"
m x18.s   "s/mov x8, x0/mov x8, x0${NL}  mov x18, #1/"
m hang.s  "s/^  ret/  b ./"
cat >w32.s <<'E'
.globl low
low:
  mov w9, #3
  udiv w0, w0, w9
  add w0, w0, w1, uxtb
  ret
E
sed 's/mov w9, #3/mov x9, #3/; s/udiv w0, w0, w9/udiv x0, x0, x9/' w32.s >w64.s
cat >rev.s <<'E'
.globl rev
rev:
  add x1, x0, x1, lsl #2
1:
  sub x1, x1, #4
  cmp x0, x1
  b.hs 2f
  ldr w8, [x0]
  ldr w9, [x1]
  str w9, [x0], #4
  str w8, [x1]
  b 1b
2:
  ret
E
cat >find.s <<'E'
.globl find
find:
  cbz x2, 2f
1:
  ldrb w8, [x0]
  cmp w8, w1, uxtb
  b.eq 3f
  add x0, x0, #1
  subs x2, x2, #1
  b.ne 1b
2:
  mov x0, #0
3:
  ret
E
cat >dot.s <<'E'
.globl dot
dot:
  movi v2.4s, #0
  movi v3.4s, #0
  subs x2, x2, #8
  b.lo 2f
1:
  ldp q0, q1, [x0], #32
  ldp q4, q5, [x1], #32
  fmla v2.4s, v0.4s, v4.4s
  fmla v3.4s, v1.4s, v5.4s
  subs x2, x2, #8
  b.hs 1b
2:
  fadd v2.4s, v2.4s, v3.4s
  faddp v2.4s, v2.4s, v2.4s
  faddp s2, v2.2s
  adds x2, x2, #8
  b.eq 4f
3:
  ldr s0, [x0], #4
  ldr s1, [x1], #4
  fmadd s2, s0, s1, s2
  subs x2, x2, #1
  b.ne 3b
4:
  fmov s0, s2
  ret
E
printf '.globl fmax1\nfmax1:\n  fmax s0, s0, s1\n  ret\n' >fmax.s
cat >chain.sh <<'E'
echo ".globl chain"; echo "chain:"; i=0; while [ $i -lt $1 ]; do echo "  eor x0, x0, x1"; i=$((i+1)); done; echo "  ret"
E
ASMC='__asm__(".rept 400\\n eor %%0,%%0,%%1\\n.endr":"+r"(a):"r"(b));'
else N=-march=native
cat >good.s <<'E'
.intel_syntax noprefix
.globl sum8
.p2align 4
sum8:
  xor eax, eax
  pxor xmm0, xmm0
  pxor xmm2, xmm2
  sub rsi, 16
  jb 2f
1:
  movdqu xmm1, [rdi]
  psadbw xmm1, xmm2
  paddq xmm0, xmm1
  add rdi, 16
  sub rsi, 16
  jae 1b
  movhlps xmm1, xmm0
  paddq xmm0, xmm1
  movq rax, xmm0
2:
  add rsi, 16
  jz 4f
3:
  movzx ecx, byte ptr [rdi]
  add rax, rcx
  inc rdi
  dec rsi
  jnz 3b
4:
  ret
E
m x19.s   "s/^  movhlps xmm1, xmm0/  mov ebx, 7${NL}  movhlps xmm1, xmm0/"
m over.s  "s/movzx ecx, byte ptr \[rdi\]/movzx ecx, word ptr [rdi]${NL}  and ecx, 255/"
m under.s "s/^  xor eax, eax/  mov al, [rdi-1]${NL}  xor eax, eax/"
m wrong.s "s/^  movhlps xmm1, xmm0/  pxor xmm1, xmm1/"
m frame.s "s/^  ret/  mov [rsp+8], rax${NL}  ret/"
m inw.s   "s/^  xor eax, eax/  xor eax, eax${NL}  test rsi, rsi${NL}  jz 4f${NL}  xor byte ptr [rdi], 1/"
m hang.s  "s/^  ret/5:${NL}  jmp 5b/"
m df.s    "s/^  ret/  std${NL}  ret/"
cat >w32.s <<'E'
.intel_syntax noprefix
.globl low
low:
  mov eax, edi
  mov edx, 2863311531
  imul rax, rdx
  shr rax, 33
  movzx esi, sil
  add eax, esi
  ret
E
sed 's/mov eax, edi/mov rax, rdi/' w32.s >w64.s
cat >rev.s <<'E'
.intel_syntax noprefix
.globl rev
rev:
  lea rsi, [rdi+rsi*4]
1:
  sub rsi, 4
  cmp rdi, rsi
  jae 2f
  mov eax, [rdi]
  mov ecx, [rsi]
  mov [rdi], ecx
  mov [rsi], eax
  add rdi, 4
  jmp 1b
2:
  ret
E
cat >find.s <<'E'
.intel_syntax noprefix
.globl find
find:
  mov rax, rdi
  test rdx, rdx
  jz 2f
1:
  cmp [rax], sil
  je 3f
  inc rax
  dec rdx
  jnz 1b
2:
  xor eax, eax
3:
  ret
E
cat >chain.sh <<'E'
echo ".intel_syntax noprefix"; echo ".globl chain"; echo "chain:"; echo "  mov rax, rdi"; i=0; while [ $i -lt $1 ]; do echo "  xor rax, rsi"; i=$((i+1)); done; echo "  ret"
E
ASMC='__asm__(".rept 400\\n xor %%1,%%0\\n.endr":"+r"(a):"r"(b));'
fi
R() { "$mc" race --sym sum8 --ref sum.c --sig "$S" "$@"; }
t "race: correct code passes"        0 'PASS' R --asm good.s --no-time
t "race: clobbered callee-saved reg" 1 '(x19|rbx) clobbered' R --asm x19.s
t "race: over-read by one byte"      1 'read past the end \(first bad byte is \+0\)' R --asm over.s
t "race: under-read by one byte"     1 '(read|access) 1 bytes before the start' R --asm under.s
t "race: wrong result"               1 'return got' R --asm wrong.s
t "race: write into the caller frame" 1 "caller's frame" R --asm frame.s
t "race: writes to an in buffer"     1 '.in. buffer and was modified' R --asm inw.s
t "race: hang is reported"           1 'hang' R --asm hang.s
if [ "$arch" = arm64 ]; then
  t "race: d9 clobbered"             1 'd9 \(low 64' R --asm v9.s
  t "race: high half of v9 is free"  0 'PASS' R --asm v9hi.s --no-time
  t "race: sp not restored"          1 'sp off by -16' R --asm sp.s
  [ "$os" = Darwin ] && t "race: x18 written" 1 'x18' R --asm x18.s
  t "race: NaN rule differs (fmax)"  1 'return got' "$mc" race --asm fmax.s --ref lib.c --sym fmax1 --sig "f32 (f32 a, f32 b)" --specials --no-time
  t "race: float reduction needs --tol" 1 'pass --tol' "$mc" race --asm dot.s --ref lib.c --sym dot --sig "f32 (in f32 a[n]=0..1, in f32 b[n]=0..1, size n)" --no-time
  t "race: float with --tol, -Ofast rival" 0 'vs (clang|gcc) -Ofast' "$mc" race --asm dot.s --ref lib.c --sym dot --sig "f32 (in f32 a[n]=0..1, in f32 b[n]=0..1, size n)" --tol 1e-4 --n 1024
  if [ "$os" = Darwin ] && [ "$(sysctl -n hw.optional.arm.FEAT_SME 2>/dev/null)" = 1 ]; then
    m sm.s "s/^  ret/  smstart${NL}  ret/"; t "race: missing smstop" 1 'missing smstop' R --asm sm.s
  fi
else
  t "race: direction flag left set"  1 'direction flag' R --asm df.s
fi
# every check below passed wrong code, or took a nonsense option, before it was added
cat >lanes.c <<'E'
#include <stdint.h>
#include <stddef.h>
uint64_t sum8(const uint8_t *p, size_t n) { uint16_t s[4] = {0}; for (size_t i = 0; i < n; i++) s[i & 3] += p[i]; return (uint64_t)s[0] + s[1] + s[2] + s[3]; }
E
t "race: 16-bit lanes pass up to n=1024" 0 'PASS' "$mc" race --asm lanes.c --ref sum.c --sym sum8 --sig "u64 (in u8 p[n], size n=0..1024)" --no-time
t "race: 16-bit lanes overflow at a timed size" 1 'return got' R --asm lanes.c --n 4096
t "race: the default sizes catch it too" 1 'return got' R --asm lanes.c
if [ "$arch" = arm64 ]; then
  printf '.globl low\nlow:\n  mov w9, #3\n  udiv w0, w0, w9\n  uxtb w1, w1\n  adc w0, w0, w1\n  sub w0, w0, #1\n  ret\n' >flags.s
else
  sed "s/^  mov eax, edi/  setc r8b${NL}  movzx r8d, r8b${NL}  mov eax, edi/; s/^  ret/  add eax, r8d${NL}  ret/" w32.s >flags.s
fi
t "race: use of flags on entry"      1 'return got' "$mc" race --asm flags.s --ref lib.c --sym low --sig "u32 (u32 a, u8 b)" --no-time
if [ "$os$arch" = Darwinarm64 ]; then
  echo 'unsigned char n8(unsigned char a, unsigned char b) { return a + b; }' >n8.c
  printf '.globl n8\nn8:\n  add w0, w0, w1\n  ret\n' >n8.s
  t "race: u8 result not extended"   1 'not extended' "$mc" race --asm n8.s --ref n8.c --sym n8 --sig "u8 (u8 a, u8 b)" --no-time
  printf '.globl n8\nn8:\n  add w0, w0, w1\n  uxtb w0, w0\n  ret\n' >n8.s
  t "race: u8 result extended"       0 'PASS' "$mc" race --asm n8.s --ref n8.c --sym n8 --sig "u8 (u8 a, u8 b)" --no-time
fi
echo 'void no(const unsigned char *p, unsigned long n) {}' >no.c
t "race: a sig with nothing to compare" 2 'nothing to compare' "$mc" race --asm no.c --ref no.c --sym no --sig "void (in u8 p[n], size n)"
t "race: reference lacks the symbol" 2 'does not define a global C function' "$mc" race --asm good.s --ref no.c --sym sum8 --sig "$S"
t "race: --n off the size step"      2 'not a size' "$mc" race --asm good.s --ref sum.c --sym sum8 --sig "u64 (in u8 p[n], size n=8..64/8)" --n 20
t "race: negative --cases"           2 'cases must be' R --asm good.s --cases -1
cat >mm.c <<'E'
#include <stddef.h>
void mm(float *restrict c, const float *a, const float *b, size_t n) { for (size_t i = 0; i < n; i++) for (size_t j = 0; j < n; j++) { float s = 0; for (size_t k = 0; k < n; k++) s += a[i*n+k] * b[k*n+j]; c[i*n+j] = s; } }
E
t "race: n*n buffers are bounded by themselves" 0 'ran over 0..64' "$mc" race --asm mm.c --ref mm.c --sym mm --sig "void (out f32 c[n*n], in f32 a[n*n], in f32 b[n*n], size n)" --no-time
mkdir "sp ace"; cp good.s sum.c "sp ace"
t "race: spaces in paths"            0 'PASS' "$mc" race --asm "sp ace/good.s" --ref "sp ace/sum.c" --sym sum8 --sig "$S" --no-time
rm -f "sp ace"/*; rmdir "sp ace"
t "race: 32-bit code ignores junk upper half" 0 'PASS' "$mc" race --asm w32.s --ref lib.c --sym low --sig "u32 (u32 a, u8 b)" --no-time
t "race: 64-bit use of a 32-bit arg is caught" 1 'return got' "$mc" race --asm w64.s --ref lib.c --sym low --sig "u32 (u32 a, u8 b)" --no-time
t "race: inout buffer"               0 'PASS' "$mc" race --asm rev.s --ref lib.c --sym rev --sig "void (inout i32 a[n], size n)" --n 256
t "race: wrong direction in the sig" 2 'declare it inout' "$mc" race --asm rev.s --ref lib.c --sym rev --sig "void (in i32 a[n], size n)" --no-time
t "race: pointer result"             0 'PASS' "$mc" race --asm find.s --ref lib.c --sym find --sig "ptr (in u8 s[n], i32 c, size n)" --no-time
$CC $AF -O1 -S lib.c -o many.s
t "race: 13 args, stack and fp mixed" 0 'PASS' "$mc" race --asm many.s --ref lib.c --sym many --sig "i64 (i32 a, f64 x, i64 b, i32 c, i32 d, i32 e, i32 f, i32 g, i32 h, u8 i, i32 j, f32 y, i64 k)" --no-time
t "race: too short a length blames the sig" 2 'the sig or the reference is wrong' "$mc" race --asm good.s --ref sum.c --sym sum8 --sig "u64 (in u8 p[n-n/2], size n)" --no-time
sed '/globl/d' good.s >local.s
t "race: missing .globl is named"    2 'add .\.globl' R --asm local.s
t "race: bad sig"                    2 'cannot read argument' "$mc" race --asm good.s --ref sum.c --sym sum8 --sig "u64 (u8 *p, size n)"
t "race: missing symbol"             2 'does not define' "$mc" race --asm good.s --ref sum.c --sym nope --sig "$S"
py "t=open('$T/good.s').read()
open('$T/good.bin','wb').write(assemble(t))"
t "race: raw .bin input"             0 'PASS' R --asm good.bin --no-time

# timing: known ratios. 400 chained xors in the reference, 400 / 432 / 368 in the hand code (an even count gives back a)
printf "#include <stdint.h>\nuint64_t chain(uint64_t a, uint64_t b) { $ASMC return a; }\n" >chain.c
for n in 400 432 368; do sh chain.sh $n >chain$n.s; done
C() { "$mc" race --ref chain.c --sym chain --sig "u64 (u64 a, u64 b)" --serial "$@"; }
tie() { "$mc" race --asm tie.s --ref sum.c --sym sum8 --sig "$S" --seed "$1" >o 2>&1; cat o; ! grep -Eq 'WIN|LOSS' o; }
if [ -z "${MC_ARCH:-}" ]; then
  $CC $AF -O3 $N -S sum.c -o tie.s
  for s in 1 2 3; do t "race: the compiler's own output is a TIE (seed $s)" 0 'TIE' tie $s; done
  t "race: equal chains are a TIE"   0 'TIE ' C --asm chain400.s
  t "race: 8% more work is a LOSS"   0 'time ratio 1.0(7|8).*LOSS 1.08x' C --asm chain432.s
  t "race: 8% less work is a WIN"   0 'time ratio 0.9[23].*WIN  1.0[89]x' C --asm chain368.s
  t "race: --must-win fails on a tie" 1 'TIE' C --asm chain400.s --must-win
  MC_NO_PMC=1; export MC_NO_PMC
  t "race: clock path, equal is a TIE" 0 'TIE ' C --asm chain400.s
  t "race: clock path, 8% is a LOSS" 0 'LOSS 1.0[789]x' C --asm chain432.s
  unset MC_NO_PMC
fi
echo
if [ $fails -eq 0 ]; then echo "all passed"; else echo "$fails failed"; exit 1; fi
