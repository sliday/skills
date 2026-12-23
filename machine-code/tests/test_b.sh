#!/bin/bash
# Lane B: words, emit, build, audit. No args. Exit non-zero on any FAIL.
# Cases that need a tool this host lacks print SKIP. Scratch is left in $T.
cd "$(dirname "$0")/.." || exit 2
ROOT=$PWD; MC="$ROOT/scripts/mc"
if [ -n "$CLAUDE_JOB_DIR" ]; then B="$CLAUDE_JOB_DIR/tmp/b"; else B="${TMPDIR:-/tmp}"; fi
mkdir -p "$B"
T=$(mktemp -d "$B/mc-test-b.XXXXXX") || exit 2
export MC_CACHE="$T/cache" PYTHONDONTWRITEBYTECODE=1
cd "$T" || exit 2
P=0; F=0
ok()   { P=$((P+1)); echo "PASS $1"; }
no()   { F=$((F+1)); echo "FAIL $1"; [ -n "$2" ] && echo "$2" | head -12 | sed 's/^/     /'; }
skip() { echo "SKIP $1"; }
# want NAME RC PATTERN CMD...   exit code and output must both match
want() { local n=$1 rc=$2 pat=$3 out r; shift 3; out=$("$@" 2>&1); r=$?
  if [ $r = "$rc" ] && grep -qE -- "$pat" <<<"$out"; then ok "$n"; else no "$n" "rc=$r want $rc, want /$pat/, got: $out"; fi; }
# w1 ARCH 'WORD ; intent' [org]
w1() { printf '.arch %s\n.org %s\n%s\n' "$1" "${3:-0x1000}" "$2" > one.words; "$MC" words one.words; }
OS=$(uname -s); CPU=$(uname -m)
ARMMAC=; [ "$OS $CPU" = "Darwin arm64" ] && ARMMAC=1

echo "== words: right words pass"
want "arm64 immediate"       0 "0 wrong" w1 arm64 'd2800540 ; mov x0, #42'
want "arm64 hex radix, case" 0 "0 wrong" w1 arm64 'D2800540 ; MOV  X0 , #0x2A'
want "arm64 label branch"    0 "0 wrong" w1 arm64 $'loop:\nd1000400 ; sub x0, x0, #1\nb5ffffe0 ; cbnz x0, loop'
want "arm64 +offset branch"  0 "0 wrong" w1 arm64 '14000004 ; b +16'
want "arm64 address branch"  0 "0 wrong" w1 arm64 '14000004 ; b 0x1010'
want "arm64 adrp + pageoff"  0 "0 wrong" w1 arm64 $'.equ s 0x101000008\nf0007ff0 ; adrp x16, s\nf9400610 ; ldr x16, [x16, s@PAGEOFF]' 0x100001000
want "arm64 apple neon form" 0 "0 wrong" w1 arm64 '4ea28420 ; add.4s v0, v1, v2'
want "arm64 sme"             0 "0 wrong" w1 arm64 '80812000 ; fmopa za0.s, p0/m, p1/m, z0.s, z1.s'
want "arm64 other encoding is a note" 0 "note.*other encoding" w1 arm64 'b2400be0 ; mov x0, #7'
want "x86 intel syntax"      0 "0 wrong" w1 x86_64 'b8 01 00 00 00 ; mov eax, 1'
want "x86 at&t syntax"       0 "0 wrong" w1 x86_64 'b8 01 00 00 00 ; movl $1, %eax'
want "x86 rip label"         0 "0 wrong" w1 x86_64 $'48 8d 35 01 00 00 00 ; lea rsi, [rip + m]\nc3 ; ret\nm: .byte 7'
want "x86 short jump back"   0 "0 wrong" w1 x86_64 $'l: ff c8 ; dec eax\n75 fc ; jne l'
want "x86 long jump is a note" 0 "note.*2 bytes, yours is 5" w1 x86_64 $'e9 00 00 00 00 ; jmp l\nl: c3 ; ret'
want "data directives"       0 "25 bytes" w1 arm64 $'.byte 1, 0x2, \'a\'\n.align 4\n.word -1\n.quad 5\n.ascii "a;,\\n"\n.float 1.5\n.byte e - s\ns:\ne:'

echo "== words: wrong words MUST fail"
want "wrong immediate"       1 'imm16 .*wrote 43 .*need 42' w1 arm64 'd2800560 ; mov x0, #42'
want "wrong register"        1 'Rd .*wrote 1, need 0' w1 arm64 'd2800541 ; mov x0, #42'
want "wrong width"           1 'sf .*bit 31' w1 arm64 '52800540 ; mov x0, #42'
want "branch off by one"     1 'imm19 .*need -1 .*loop' w1 arm64 $'loop:\nd1000400 ; sub x0, x0, #1\nb5ffffc0 ; cbnz x0, loop'
want "wrong class"           1 'encoding class: wrote add/sub immediate, need add/sub shifted' w1 arm64 '91000820 ; add x0, x1, x2'
want "not an instruction"    1 'not an instruction' w1 arm64 '00010000 ; nop'
want "wrong adrp page"       1 'imm' w1 arm64 $'.equ s 0x101000008\n90008010 ; adrp x16, s' 0x100001000
want "should-be-one bits"    1 'reserved bits' w1 arm64 'c84ffc08 ; ldaxr x8, [x0]'
want "byte order swapped"    1 'BAD' w1 arm64 '400580d2 ; mov x0, #42'
want "no intent"             1 'no intent' w1 arm64 'd2800540'
want "unknown label"         1 "nowhere" w1 arm64 '14000004 ; b nowhere'
want "nonsense intent"       1 'does not assemble' w1 arm64 'd2800540 ; frobnicate x0'
want "x86 wrong ModRM"       1 'ModRM: wrote c0 .*need c7' w1 x86_64 '89 c0 ; mov edi, eax'
want "x86 missing REX.W"     1 'REX: wrote none, need 48' w1 x86_64 '89 c7 ; mov rdi, rax'
want "x86 wrong rip disp"    1 'disp32: wrote 02 .*need 01' w1 x86_64 $'48 8d 35 02 00 00 00 ; lea rsi, [rip + m]\nc3 ; ret\nm: .byte 7'
want "x86 trailing byte"     1 'BAD' w1 x86_64 '89 c7 90 ; mov edi, eax'
want "x86 truncated"         1 'BAD' w1 x86_64 'b8 01 00 00 ; mov eax, 1'
want "x86 reserved EVEX bits" 1 'reserved bits' w1 x86_64 '62 f1 59 48 fe c0 ; vpaddd zmm0, zmm4, zmm0'
want "misaligned after data" 1 'align' w1 arm64 $'.byte 1\nd2800540 ; mov x0, #42'
printf 'd2800541 ; mov x0, #42\n' > bad.words
"$MC" words bad.words --arch arm64 -o bad.bin >/dev/null 2>&1
if [ ! -e bad.bin ]; then ok "no output file on failure"; else no "no output file on failure"; fi
want "missing file is usage" 2 'cannot read' "$MC" words nope.words

echo "== words: agrees with the compiler on real code, and catches single bit flips"
cat > c.c <<'C'
void a(float*a,float*b,float*c,int n){for(int i=0;i<n;i++)a[i]=b[i]*c[i]+a[i];}
int d(unsigned char*a,signed char*b,int n){int s=0;for(int i=0;i<n;i++)s+=a[i]*b[i];return s;}
long e(long*a,long k,int n){for(int i=0;i<n;i++)if(a[i]==k)return i;return -1;}
void f(_Atomic long*a,long b){*a+=b;}
C
cat > flip.py <<'PY'
import random, struct, sys
sys.path.insert(0, sys.argv[1])
from mclib import cmd_audit as A, cmd_words as W, oracle
arch = sys.argv[3]
r, _ = A.parse(sys.argv[2])
ins, _ = A.split_code(r["sections"], arch, oracle.objdump_opts(arch), r["roots"])
random.seed(7)
def run(flip):
    out = []
    for a, raw, t in ins:
        b = bytearray(bytes.fromhex(raw) if arch == "x86_64" or " " in raw else struct.pack("<I", int(raw, 16)))
        if flip:
            k = random.randrange(8 * len(b)); b[k // 8] ^= 1 << k % 8
        it = W.Item(0, "insn", a, len(b)); it.raw = bytes(b); it.intent = t; out.append(it)
    W.check(out, {}, arch)
    return out
clean = [i for i in run(False) if i.status == "bad"]
silent = [i for i in run(True) if i.status == "ok"]
for i in clean[:5] + silent[:5]:
    print(hex(i.addr), i.raw.hex(), i.intent, i.msg)
print("%d words, %d false alarms, %d silent flips" % (len(ins), len(clean), len(silent)))
sys.exit(1 if clean or silent or len(ins) < 50 else 0)
PY
for a in aarch64 x86_64; do
  n=$([ $a = aarch64 ] && echo arm64 || echo x86_64)
  if clang -target $a-linux-gnu -O3 -c c.c -o c_$a.o 2>/dev/null; then
    want "compiler output, $n" 0 ", 0 false alarms, 0 silent flips" python3 flip.py "$ROOT/scripts" c_$a.o $n
  else skip "compiler output, $n (no clang cross target)"; fi
done

echo "== assets"
for f in macho-arm64 elf-x86_64; do
  want "assets/hello-$f.words" 0 "0 wrong" "$MC" words "$ROOT/assets/hello-$f.words" -o hello-$f.bin
done

echo "== emit: Mach-O arm64"
cat > objc.words <<'W'
# [[NSString stringWithUTF8String:txt] UTF8String] -> puts
.arch arm64
.org 0x100001000
.equ slots 0x101000000
a9be7bfd ; stp x29, x30, [sp, #-32]!
910003fd ; mov x29, sp
a90153f3 ; stp x19, x20, [sp, #16]
f0007ff3 ; adrp x19, slots
10000340 ; adr x0, cls
f9400268 ; ldr x8, [x19]             ; objc_getClass
d63f0100 ; blr x8
aa0003f4 ; mov x20, x0
30000300 ; adr x0, sel1
f9400668 ; ldr x8, [x19, #8]         ; sel_registerName
d63f0100 ; blr x8
aa0003e1 ; mov x1, x0
aa1403e0 ; mov x0, x20
50000362 ; adr x2, txt
f9400a68 ; ldr x8, [x19, #16]        ; objc_msgSend
d63f0100 ; blr x8
aa0003f4 ; mov x20, x0
70000280 ; adr x0, sel2
f9400668 ; ldr x8, [x19, #8]
d63f0100 ; blr x8
aa0003e1 ; mov x1, x0
aa1403e0 ; mov x0, x20
f9400a68 ; ldr x8, [x19, #16]
d63f0100 ; blr x8
f9400e68 ; ldr x8, [x19, #24]        ; puts
d63f0100 ; blr x8
52800000 ; mov w0, #0
a94153f3 ; ldp x19, x20, [sp, #16]
a8c27bfd ; ldp x29, x30, [sp], #32
d65f03c0 ; ret
cls:  .asciz "NSString"
sel1: .asciz "stringWithUTF8String:"
sel2: .asciz "UTF8String"
txt:  .asciz "hello from objc_msgSend"
W
# data word 40 + 2, through bss, returned as the exit code
cat > data.words <<'W'
.arch arm64
.org 0x100001000
.equ data 0x102000000
f000ffe9 ; adrp x9, data
b9400120 ; ldr w0, [x9]
11000800 ; add w0, w0, #2
b9001120 ; str w0, [x9, #16]
b9401120 ; ldr w0, [x9, #16]
d65f03c0 ; ret
W
printf '\050\0\0\0' > d.bin
HI=libSystem:_write
want "emit hello"  0 "slot_write 0x101000000" "$MC" emit hello-macho-arm64.bin -o hello --format macho-arm64 --import $HI
want "words objc"  0 "0 wrong" "$MC" words objc.words -o objc.bin
OBJC=(--import libobjc:_objc_getClass --import libobjc:_sel_registerName --import libobjc:_objc_msgSend --import libSystem:_puts --import Foundation:_NSLog)
want "emit objc"   0 "slot_objc_msgSend 0x101000010" "$MC" emit objc.bin -o objc --format macho-arm64 "${OBJC[@]}"
want "words data"  0 "0 wrong" "$MC" words data.words -o data.bin
want "emit data+bss" 0 "bss 0x102000010" "$MC" emit data.bin -o data --format macho-arm64 --data d.bin --bss 100000
# emit must not need a toolchain: nothing on PATH, interpreter by full path
want "emit with nothing on PATH" 0 "wrote" env PATH=/nonexistent "$(command -v python3)" "$MC" emit hello-macho-arm64.bin -o hello_np --format macho-arm64 --import $HI
want "emit refuses elf import" 2 "static" "$MC" emit data.bin -o x --format elf-aarch64 --import libc:write
want "emit refuses bad entry"  2 "outside" "$MC" emit data.bin -o x --format macho-arm64 --entry 0x1000
want "emit refuses bad import" 2 "LIB:SYMBOL" "$MC" emit data.bin -o x --format macho-arm64 --import _write
if [ $ARMMAC ]; then
  want "run hello (_write)"         0 "^hello from hand-written words$" ./hello
  want "run hello_np"               0 "^hello from hand-written words$" ./hello_np
  want "run objc (_objc_msgSend)"   0 "^hello from objc_msgSend$" ./objc
  want "run data+bss"               42 "" ./data
  for b in hello objc data; do want "codesign -v $b" 0 "" codesign -v --strict $b; done
  want "misspelled symbol is caught" 1 "no symbol _wriet" "$MC" emit data.bin -o x --format macho-arm64 --import libSystem:_wriet
  # 3000 slots span two fixup pages (16 KiB = 2048 slots); call through the last one
  cat > many.py <<'PY'
import struct, subprocess, sys
off = 2999 * 8
pages = 0xfff + (off >> 12)
w = [0x90000000 | (pages & 3) << 29 | pages >> 2 << 5 | 9,          # adrp x9, slots + off
     0xF9400000 | (off & 0xfff) // 8 << 10 | 9 << 5 | 9,            # ldr x9, [x9, off]
     0x528000E0, 0xD61F0120]                                        # mov w0, #7 ; br x9
with open("many.bin", "wb") as f:
    f.write(struct.pack("<4I", *w))
a = ["--import", "libSystem:_write"] * 2999 + ["--import", "libSystem:_exit"]
sys.exit(subprocess.run([sys.argv[1], "emit", "many.bin", "-o", "many", "--format", "macho-arm64"] + a,
                        stdout=subprocess.DEVNULL).returncode)
PY
  want "emit 3000 imports" 0 "" python3 many.py "$MC"
  want "run through slot 2999" 7 "" ./many
  # code over 16 KiB: slots must not move
  python3 -c "open('big.bin','wb').write(open('hello-macho-arm64.bin','rb').read().ljust(300000, bytes(1)))"
  "$MC" emit big.bin -o big --format macho-arm64 --import $HI >/dev/null
  want "300 KB of code, same slots" 0 "hand-written" ./big
  "$MC" emit data.bin -o again --format macho-arm64 --data d.bin --bss 64 >/dev/null; ./again
  "$MC" emit hello-macho-arm64.bin -o again --format macho-arm64 --import $HI >/dev/null
  want "emit over a binary that already ran" 0 "hand-written" ./again
else skip "run Mach-O (not an arm64 Mac)"; fi

echo "== emit: Mach-O x86-64"
cat > mx.words <<'W'
.arch x86_64
.org 0x100001000
.equ slot_write 0x101000000
55                   ; push rbp
48 89 e5             ; mov rbp, rsp
bf 01 00 00 00       ; mov edi, 1
48 8d 35 0f 00 00 00 ; lea rsi, [rip + msg]
ba 0d 00 00 00       ; mov edx, 13
ff 15 e5 ef ff 00    ; call [rip + slot_write]
31 c0                ; xor eax, eax
5d                   ; pop rbp
c3                   ; ret
msg: .ascii "x86 macho ok\n"
W
want "words" 0 "0 wrong" "$MC" words mx.words -o mx.bin
want "emit"  0 "wrote" "$MC" emit mx.bin -o mx --format macho-x86_64 --import $HI
if [ "$OS" = Darwin ] && { [ "$CPU" = x86_64 ] || arch -x86_64 /usr/bin/true 2>/dev/null; }; then
  want "run (Rosetta on Apple Silicon)" 0 "x86 macho ok" ./mx
else skip "run macho-x86_64"; fi

echo "== emit: ELF"
cat > ea.words <<'W'
.arch arm64
.org 0x401000
.equ data 0x2400000
d2800020 ; mov x0, #1
100001a1 ; adr x1, msg
d28001a2 ; mov x2, #13
d2800808 ; mov x8, #64          ; write
d4000001 ; svc #0
f000ffe9 ; adrp x9, data
b9400120 ; ldr w0, [x9]
11000800 ; add w0, w0, #2
b9001120 ; str w0, [x9, #16]    ; bss
b9401120 ; ldr w0, [x9, #16]
d2800ba8 ; mov x8, #93          ; exit
d4000001 ; svc #0
d503201f ; nop
d503201f ; nop
msg: .ascii "arm64 elf ok\n"
W
want "words aarch64" 0 "0 wrong" "$MC" words ea.words -o ea.bin
want "emit aarch64"  0 "wrote" "$MC" emit ea.bin -o ea --format elf-aarch64 --data d.bin --bss 4096
want "emit x86-64"   0 "wrote" "$MC" emit hello-elf-x86_64.bin -o ex --format elf-x86_64
lx() { # PLATFORM CMD
  if [ "$OS" = Linux ]; then "$2"
  else container run --rm --platform "$1" -v "$T:/w" -w /w alpine:3.22 "$2" 2>/dev/null; fi; }
if [ "$OS" = Linux ] || container system status >/dev/null 2>&1; then
  if [ "$OS" = Darwin ] || [ "$CPU" = aarch64 ]; then want "run elf-aarch64 (data, bss)" 42 "arm64 elf ok" lx linux/arm64 ./ea; fi
  if [ "$OS" = Darwin ] || [ "$CPU" = x86_64 ]; then want "run elf-x86_64" 0 "hand-written words" lx linux/amd64 ./ex; fi
else skip "run ELF (no Linux, no container service)"; fi

echo "== emit: PE (parsed, not run: no Windows here)"
cat > pe.words <<'W'
.arch x86_64
.org 0x140001000
.equ slot_GetStdHandle 0x141000000
.equ slot_WriteFile 0x141000008
.equ slot_ExitProcess 0x141000010
48 83 ec 38                ; sub rsp, 56             ; 32 shadow + args, realigns to 16
b9 f5 ff ff ff             ; mov ecx, -11            ; STD_OUTPUT_HANDLE
ff 15 f1 ef ff 00          ; call [rip + slot_GetStdHandle]
48 89 c1                   ; mov rcx, rax
48 8d 15 22 00 00 00       ; lea rdx, [rip + msg]
41 b8 0d 00 00 00          ; mov r8d, 13
4c 8d 4c 24 30             ; lea r9, [rsp + 48]
48 c7 44 24 20 00 00 00 00 ; mov qword ptr [rsp + 32], 0
ff 15 d5 ef ff 00          ; call [rip + slot_WriteFile]
31 c9                      ; xor ecx, ecx
ff 15 d5 ef ff 00          ; call [rip + slot_ExitProcess]
msg: .ascii "hello pe x64\n"
W
want "words" 0 "0 wrong" "$MC" words pe.words -o pe.bin
want "emit"  0 "slot_ExitProcess 0x141000010" "$MC" emit pe.bin -o pe.exe --format pe-x86_64 --data d.bin --bss 64 \
  --import KERNEL32.dll:GetStdHandle --import KERNEL32.dll:WriteFile --import KERNEL32.dll:ExitProcess
find_llvm() { command -v "$1" || ls /opt/homebrew/opt/llvm/bin/"$1" /usr/lib/llvm-*/bin/"$1" 2>/dev/null | tail -1; }
OD=$(find_llvm llvm-objdump); RO=$(find_llvm llvm-readobj)
if [ -n "$OD" ]; then want "llvm-objdump reads imports" 0 "ExitProcess" "$OD" -p pe.exe; else skip "llvm-objdump"; fi
if [ -n "$RO" ]; then
  want "llvm-readobj: entry" 0 "AddressOfEntryPoint: 0x1000" "$RO" --file-headers pe.exe
  want "llvm-readobj: imports" 0 "Symbol: WriteFile" "$RO" --coff-imports pe.exe
else skip "llvm-readobj"; fi
want "audit pe" 0 "imports \(3\): GetStdHandle WriteFile ExitProcess" "$MC" audit pe.exe --baseline x86-64

echo "== build"
if [ "$OS" = Darwin ]; then U=_; else U=; fi
echo 'extern int triple(int); int main(void){ return triple(14); }' > m.c
if [ "$CPU" = arm64 ] || [ "$CPU" = aarch64 ]; then
  printf '.arch arm64\n%striple:\n0b000408 ; add w8, w0, w0, lsl #1\n2a0803e0 ; mov w0, w8\nd65f03c0 ; ret\n' $U > tri.words
else
  printf '.arch x86_64\n%striple:\n8d 04 7f ; lea eax, [rdi + rdi*2]\nc3 ; ret\n' $U > tri.words
fi
want "words + C" 0 "^\+ " "$MC" build m.c tri.words -o tri
want "run"       42 "" ./tri
sed 's/; mov w0, w8/; mov w0, w9/; s/rdi\*2/rdi*4/' tri.words > tri_bad.words
want "a wrong word stops the build" 1 "BAD" "$MC" build m.c tri_bad.words -o tri_bad
if [ ! -e tri_bad ]; then ok "and leaves no binary"; else no "and leaves no binary"; fi

echo "== audit"
if [ $ARMMAC ]; then
  want "macho clean" 0 "code: 44 bytes, 11 instructions" "$MC" audit hello
  want "signature seen" 0 "signature: ad-hoc.* valid" "$MC" audit hello
  want "imports listed" 0 "_objc_msgSend" "$MC" audit objc
fi
want "elf: text after exit is data" 0 "8 instructions, plus 30 bytes" "$MC" audit ex --baseline x86-64
cat > damage.py <<'PY'
b = bytearray(open("hello", "rb").read()); b[0x1008] ^= 0x20; open("tamper", "wb").write(b)
b = bytearray(open("ex", "rb").read()); b[64 + 4] |= 2; open("wx", "wb").write(b)
open("cut", "wb").write(open("hello", "rb").read()[:3000])
PY
python3 damage.py
want "flipped bit breaks the signature" 1 "signature broken: 1 of 9 page hashes" "$MC" audit tamper
want "W+X segment" 1 "writable and executable" "$MC" audit wx --baseline x86-64
mk() { # OUT FORMAT ARCH ORG WORDS
  printf '.arch %s\n.org %s\n%s\n' "$3" "$4" "$5" > "$1.words"
  "$MC" words "$1.words" -o "$1.bin" >/dev/null && "$MC" emit "$1.bin" -o "$1" --format "$2" >/dev/null; }
mk x18 macho-arm64 arm64 0x100001000 $'d2800032 ; mov x18, #1\nd65f03c0 ; ret'
want "x18 on Darwin" 1 "x18 is reserved" "$MC" audit x18 --baseline apple-m1
mk sme macho-arm64 arm64 0x100001000 $'80812000 ; fmopa za0.s, p0/m, p1/m, z0.s, z1.s\nd65f03c0 ; ret'
want "SME against apple-m1" 1 "apple-m1 lacks: fmopa" "$MC" audit sme --baseline apple-m1
want "SME against apple-m4" 0 "FEAT_SME" "$MC" audit sme --baseline apple-m4
mk avx elf-x86_64 x86_64 0x401000 $'c5 f4 58 c2 ; vaddps ymm0, ymm1, ymm2\nc3 ; ret'
want "AVX against x86-64-v2" 1 "does not include avx" "$MC" audit avx --baseline x86-64-v2
want "AVX against x86-64-v3" 0 "no problems" "$MC" audit avx --baseline x86-64-v3
want "not a binary" 2 "not a 64-bit" "$MC" audit data.words
want "truncated binary" 2 "truncated|malformed" "$MC" audit cut

echo "== regressions from the hostile review"
want "directive as intent proves nothing" 1 'directive' w1 arm64 'd2800541 ; .inst 0xd2800541'
want "an .if intent cannot hide the next line" 1 ' 2 wrong' w1 arm64 $'d2800541 ; .if 0\nd2800541 ; mov x0, #42'
want "ldr = is refused, no traceback" 1 'literal pool' w1 arm64 '58000040 ; ldr x0, =0x1234567812345678'
want "leading zero is ambiguous" 1 'octal' w1 arm64 'd2800100 ; mov x0, #010'
want "label named like a mnemonic" 0 '0 wrong' w1 arm64 'ret: d65f03c0 ; ret'
want "UTF-8 BOM and CRLF" 0 '0 wrong' "$MC" words - < <(printf '\xef\xbb\xbf.arch arm64\r\nd2800540 ; mov x0, #42\r\n')
want "empty .byte operand" 1 'one is empty' w1 arm64 '.byte 1,,2'
want "negative .zero" 1 'size must be' w1 arm64 '.zero -8'
want "cb<cond> takes a label" 0 '0 wrong' w1 arm64 $'l: f4010000 ; cbgt x0, x1, l'
want "reserved bits, unprivileged exclusive" 1 'reserved bits' w1 arm64 '8951d454 ; ldatxr w20, [x2]'
want "movprfx pair" 0 '0 wrong' w1 arm64 $'0420bc20 ; movprfx z0, z1\n65a20020 ; fmla z0.s, p0/m, z1.s, z2.s'
want "movprfx error stays on its line" 1 ' 1 wrong' w1 arm64 $'0420bc20 ; movprfx z0, z1\nd2800540 ; mov x0, #42\nd2800540 ; mov x0, #42\nd2800540 ; mov x0, #42'
printf 'd2800540 ; mov x0, #42\n' > s.words; "$MC" words s.words --arch arm64 -o s.bin >/dev/null; ls s.bin >/dev/null
printf 'd2800541 ; mov x0, #42\n' > s.words
want "failed words removes the stale output" 1 'removed stale' "$MC" words s.words --arch arm64 -o s.bin
if [ ! -e s.bin ]; then ok "stale output is gone"; else no "stale output is gone"; fi
want "words -o onto its listing" 2 'overwrite the input' "$MC" words s.words --arch arm64 -o s.words
want "words -o into a missing folder" 2 'no directory' "$MC" words s.words --arch arm64 -o nodir/x
want "emit: listing without its data" 1 'add --data FILE' "$MC" emit data.words -o x --format macho-arm64
printf 'abcd' > listing.dat; want "emit takes a listing" 0 'wrote x' "$MC" emit data.words -o x --format macho-arm64 --data listing.dat
cp data.words plain; want "emit takes a listing without suffix" 0 'wrote x' "$MC" emit plain -o x --format macho-arm64 --data listing.dat
want "emit -o onto its input" 2 'overwrite the input' "$MC" emit data.bin -o data.bin --format macho-arm64
want "emit -o a directory" 2 'is a directory' "$MC" emit data.bin -o . --format macho-arm64
want "_exit and __exit get two names" 0 'slot__exit 0x101000008' "$MC" emit --layout --format macho-arm64 --import libSystem:_exit --import libSystem:__exit
want "pe ordinal import" 2 'ordinal' "$MC" emit data.bin -o x.exe --format pe-x86_64 --import 'WS2_32.dll:#3'
if [ $ARMMAC ]; then
  want "symbol that only a dependency exports" 1 'Symbol not found: _write' "$MC" emit data.bin -o x --format macho-arm64 --import Foundation:_write
  want "re-exported symbol is fine" 0 'wrote' "$MC" emit data.bin -o x --format macho-arm64 --import libSystem:_malloc --import AppKit:_NSApplicationLoad
fi
cp m.c keep.c; want "build -o onto a source" 2 'overwrite the input' "$MC" build keep.c tri.words -o keep.c
cmp -s m.c keep.c && ok "source survives" || no "source survives"
cp tri.words w2.words; "$MC" build m.c w2.words -o stale >/dev/null 2>&1; cp tri_bad.words w2.words
want "failed build" 1 'BAD' "$MC" build m.c w2.words -o stale
if [ ! -e stale ]; then ok "no stale binary after a failed build"; else no "no stale binary after a failed build"; fi
if [ "$CPU" = arm64 ] || [ "$CPU" = aarch64 ]; then
  # linked code moves: page arithmetic done at address 0 would read the wrong bytes
  printf '.arch arm64\n%striple:\n90000000 ; adrp x0, tbl\n91004000 ; add x0, x0, tbl@PAGEOFF\nb9400000 ; ldr w0, [x0]\nd65f03c0 ; ret\ntbl: .word 77\n' $U > pg.words
  want "listing with adrp checks alone" 0 '0 wrong' "$MC" words pg.words
  want "build refuses adrp and PAGEOFF" 1 'adrp depends' "$MC" build m.c pg.words -o pg
  want "words --s refuses them too" 1 'absolute address' "$MC" words pg.words --s pg.s
  printf '.arch arm64\n%striple:\n58000040 ; ldr x0, p\nd65f03c0 ; ret\np: .quad p\n' $U > ab.words
  want "build refuses .quad label" 1 'absolute address' "$MC" build m.c ab.words -o ab
  for s in triple other; do printf '.arch arm64\n.globl %s%s\n%s%s:\nloop: 52800540 ; mov w0, #42\nd65f03c0 ; ret\n' $U $s $U $s > $s.words; done
  want ".globl keeps two loop: labels apart" 0 '' "$MC" build m.c triple.words other.words -o gl
  printf '.arch arm64\n%striple:\n100001e0 ; adr x0, t\n92401400 ; and x0, x0, #63\nd65f03c0 ; ret\n.align 64\nt: .word 1\n' $U > al.words
  want "words .align 64" 1 'immlo|immhi' "$MC" words al.words
  sed -i.bak 's/^100001e0/10000200/' al.words
  want "build .align 64" 0 '' "$MC" build m.c al.words -o al; want ".align 64 holds after linking" 0 '' ./al
fi
mk cx elf-x86_64 x86_64 0x401000 $'f0 48 0f c7 0f ; lock cmpxchg16b [rdi]\nc3 ; ret'
want "lock prefix does not hide cx16" 1 'does not include cx16' "$MC" audit cx --baseline x86-64
mk vb elf-x86_64 x86_64 0x401000 $'62 f2 75 48 8d c2 ; vpermb zmm0, zmm1, zmm2\nc3 ; ret'
want "VBMI is not in x86-64-v4" 1 'does not include avx512-vbmi' "$MC" audit vb --baseline x86-64-v4
cat > damage2.py <<'PY'
import struct
b = bytearray(open("ex", "rb").read()); b[64 + 48:64 + 56] = b"\xff" * 8; open("bad1", "wb").write(b)
b = bytearray(open("cx", "rb").read()); b[40:48] = b"\xff" * 8; open("bad2", "wb").write(b)
if __import__("os").path.exists("hello"):
    b = bytearray(open("hello", "rb").read()); b[32 + 8] = 0xff; open("bad3", "wb").write(b)
    b = bytearray(open("hello", "rb").read()); b[16:20] = b[36:40] = b"\xff\xff\xff\x7f"; b[36:40] = bytes(4); open("bad4", "wb").write(b)
PY
python3 damage2.py
for b in bad1 bad2 bad3 bad4; do [ -e $b ] || continue; "$MC" audit $b --baseline x86-64 > o.txt 2>&1; r=$?
  if [ $r -le 2 ] && ! grep -q Traceback o.txt; then ok "audit $b: no traceback"; else no "audit $b: no traceback" "$(tail -3 o.txt)"; fi; done

echo "== $P passed, $F failed"
[ $F = 0 ]
