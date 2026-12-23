#!/bin/bash
# Lane D: platform claims from references/{macos-arm64,linux,windows-x64}.md, proven by small programs in proofs/.
# No args. MC_GUI=1 also opens the 320x200 Metal window for half a second. V=1 shows each proof's output.
cd "$(dirname "$0")/proofs" || exit 2
T=$(mktemp -d "${TMPDIR:-/tmp}/mcd.XXXXXX") || exit 2
trap 'rm -rf "$T"' EXIT
pass=0; fail=0; skip=0
ok()   { echo "PASS $1"; pass=$((pass+1)); }
bad()  { echo "FAIL $1"; fail=$((fail+1)); [ -s "$T/out" ] && sed 's/^/     /' "$T/out" | head -20; }
skp()  { echo "SKIP $1"; skip=$((skip+1)); }
# exec {...}: plain exec of one argument would split a path that has spaces
limit() { perl -e 'alarm shift; exec {$ARGV[0]} @ARGV or exit 127' 60 "$@"; }
# want NAME RC CMD...   RC may be a number or "nonzero"
want() {
    local n=$1 rc=$2 got; shift 2
    { limit "$@"; } >"$T/out" 2>&1; got=$?
    [ -n "$V" ] && sed 's/^/     /' "$T/out"
    if [ "$got" = "$rc" ] || { [ "$rc" = nonzero ] && [ "$got" -ne 0 ]; }; then ok "$n"; else echo "rc=$got wanted $rc" >>"$T/out"; bad "$n"; fi
}
# has NAME PATTERN   the last want's output must contain PATTERN (a nonzero exit alone proves nothing)
has() { if grep -qE "$2" "$T/out"; then ok "$1"; else bad "$1"; fi; }
build() { local o=$1; shift; clang -o "$T/$o" "$@" >"$T/out" 2>&1 || { bad "build $o"; return 1; }; }

if [ "$(uname -s)/$(uname -m)" = Darwin/arm64 ]; then
    for n in m01_variadic m03_x18 m04_redzone m05_page m06_syscall m09_pac m10_jit m16_timer; do
        build $n $n.s && want $n 0 "$T/$n"
    done
    build m02 -O2 m02_pack.s m02_pack.c && want m02_pack 0 "$T/m02"
    sed 's/strb w8, \[sp, #8\]/strb w8, [sp, #24]/' m02_pack.s >"$T/m02x.s"
    build m02x -O2 -I. "$T/m02x.s" m02_pack.c && want "MUST FAIL: 8-byte slots for a narrow stack arg" 1 "$T/m02x"
    clang -c m07_static.s -o "$T/7.o" && ld -static -arch arm64 -e _start -o "$T/m07" "$T/7.o" && codesign -s - -f "$T/m07" 2>/dev/null && codesign -v "$T/m07" && want "m07_static is SIGKILLed although validly signed" 137 bash -c "\"$T/m07\""
    build m08 -Wl,-e,_entry m08_entry.s && want m08_entry 42 "$T/m08" a b
    build m11 -framework Foundation -lobjc m11_objc.s && want m11_objc 0 "$T/m11"
    sed '/__objc_imageinfo/,/^\.text/d' objc.inc >"$T/objc.inc"; cp mac.inc m11_objc.s "$T/"
    (cd "$T" && clang -framework Foundation -lobjc -o m11x m11_objc.s) && want "MUST FAIL: selrefs without __objc_imageinfo" 134 bash -c "\"$T/m11x\""
    build m12 -framework Foundation -framework Metal -lobjc m12_metal.s && want m12_metal 0 "$T/m12"
    if build m13 -framework AppKit -framework Metal -framework QuartzCore -lobjc m13_window.s; then
        if ioreg -n Root -d1 | grep -q '"CGSSessionScreenIsLocked"=Yes'; then ok "m13_window builds"; skp "m13_window run (screen is locked: no display ticks)"
        elif [ "${MC_GUI:-0}" = 1 ]; then want m13_window 0 "$T/m13"; else ok "m13_window builds"; skp "m13_window run (set MC_GUI=1)"; fi
    fi
    build m14 m14_qos.s && want m14_qos 0 "$T/m14"
    if [ "$(sysctl -n hw.optional.arm.FEAT_SME2 2>/dev/null)" = 1 ]; then
        build m15 m15_sme.s && want m15_sme 0 "$T/m15"
    else skp "m15_sme (no SME2)"; fi
    build m17 -framework Foundation -lobjc m17_cost.s && want m17_cost 0 "$T/m17"

    # Signatures. Work on copies of a proof that passed.
    cp "$T/m16_timer" "$T/s1"; codesign --remove-signature "$T/s1"
    want "MUST FAIL: unsigned binary is SIGKILLed" 137 bash -c "\"$T/s1\""
    cp "$T/m16_timer" "$T/s2"
    python3 - "$T/s2" <<'P'
import sys
d = bytearray(open(sys.argv[1], 'rb').read()); d[d.find(b'cntfrq %lld')] ^= 1
open(sys.argv[1], 'r+b').write(d)
P
    want "MUST FAIL: one flipped byte is SIGKILLed" 137 bash -c "\"$T/s2\""
    codesign -s - -f "$T/s2" 2>/dev/null; want "ad-hoc re-sign revives it" 0 "$T/s2"
    cp "$T/m10_jit" "$T/hj"; codesign -s - -f -o runtime "$T/hj" 2>/dev/null
    want "MUST FAIL: hardened runtime without allow-jit" 2 "$T/hj"
    printf '.globl _main\n_main: sub sp,sp,#8\n str x0,[sp]\n add sp,sp,#8\n mov w0,#0\n ret\n' >"$T/sp.s"
    build sp "$T/sp.s" && want "MUST FAIL: sp not 16-aligned is SIGBUS" 138 bash -c "\"$T/sp\""
    printf '.text\n.p2align 3\n_p: .quad _main\n.globl _main\n_main: mov w0,#0\n ret\n' >"$T/abs.s"
    want "MUST FAIL: absolute pointer in __TEXT" nonzero clang "$T/abs.s" -o "$T/abs"; has "  for that reason" "text-relocation"
    printf '.globl _main\n_main: bl _objc_msgSend_stret\n' >"$T/st.s"
    want "MUST FAIL: no objc_msgSend_stret on arm64" nonzero clang -lobjc "$T/st.s" -o "$T/st"; has "  for that reason" '"_objc_msgSend_stret", referenced'

    # Replacing an executable: always through a new inode. In-place rewrites die at random right after a run.
    printf '.globl _main\n_main: mov w0,#1\n ret\n' >"$T/v1.s"; printf '.globl _main\n_main: mov w0,#2\n ret\n' >"$T/v2.s"
    if build v1 "$T/v1.s" && build v2 "$T/v2.s"; then
        swap() { # HOW
            local i dead=0
            for i in $(seq 30); do
                rm -f "$T/sw"; cp "$T/v1" "$T/sw"; "$T/sw"
                if [ "$1" = mv ]; then cp "$T/v2" "$T/sw.n"; mv "$T/sw.n" "$T/sw"; else cat "$T/v2" >"$T/sw"; fi
                "$T/sw"; [ $? = 2 ] || dead=$((dead+1))
            done; echo $dead
        }
        dead=$(swap mv 2>/dev/null); : >"$T/out"
        if [ "$dead" = 0 ]; then ok "mv over a binary that just ran: 0 of 30 killed"; else bad "mv over a binary that just ran: $dead of 30 killed"; fi
        echo "     info: in-place rewrite right after a run: $(swap cat 2>/dev/null) of 30 killed (varies with load)"
    fi
    printf '#include <mach-o/getsect.h>\n#include <mach-o/ldsyms.h>\n#include <stdio.h>\nint main(){unsigned long n,*p=(void*)getsectiondata(&_mh_execute_header,"__DATA_CONST","__got",&n);if(!p||!*p)return 3;*(volatile unsigned long*)p=*p;return 0;}\n' >"$T/got.c"
    build got "$T/got.c" && want "MUST FAIL: store to a GOT slot is SIGBUS" 138 bash -c "\"$T/got\""
    printf '.include "mac.inc"\n.include "objc.inc"\n.globl _main\n_main: enter\n class x0, NSObject\n msg "new"\n mov x2,x0\n bl "_objc_msgSend$isEqual:"\n cmp w0,#1\n cset w0,ne\n leave\n' >"$T/stub.s"
    build stub -I. -framework Foundation -lobjc "$T/stub.s" && want "quoted objc_msgSend\$sel: stub" 0 "$T/stub"
    if [ "$(sysctl -n hw.optional.arm.FEAT_SME2 2>/dev/null)" = 1 ]; then
        stream() { printf '.arch_extension sme2\n.globl _main\n_main: sub sp,sp,#64\n smstart sm\n %s\n smstop sm\n add sp,sp,#64\n mov w0,#0\n ret\n' "$1" >"$T/sm.s"; build sm "$T/sm.s" && want "streaming mode: $1 -> $2" "$2" bash -c "\"$T/sm\""; }
        for x in "movi d0, #0" "fadd v0.4s, v1.4s, v2.4s" "dup v0.4s, w0"; do stream "$x" 132; done
        for x in "fmov d0, xzr" "fsqrt s0, s1" "ldr q0, [sp]"; do stream "$x" 0; done
    fi
else skp "macOS arm64 proofs"; fi

mkdir "$T/lin"
if clang --target=aarch64-linux-gnu -c l1_arm64.s -o "$T/l1.o" 2>"$T/out" && clang --target=x86_64-linux-gnu -c l2_x86_64.s -o "$T/l2.o" 2>>"$T/out"; then
    python3 -I elf_text.py "$T/l1.o" "$T/lin/l1"; python3 -I elf_text.py "$T/l2.o" "$T/lin/l2"
    python3 - "$T/lin" <<'P'
import os, sys
p = sys.argv[1]; d = bytearray(open(p + '/l1', 'rb').read()); d[18] = 62      # e_machine: x86-64
open(p + '/bad', 'wb').write(d); os.chmod(p + '/bad', 0o755)
d[18] = 183; d[112:120] = bytes(8)                            # p_align 0
open(p + '/pa0', 'wb').write(d); os.chmod(p + '/pa0', 0o755)
P
    run() {  # ARCH FILE
        if [ "$(uname -s)" = Linux ]; then "$T/lin/$2"
        else container run --rm --platform "linux/$1" -v "$T/lin:/w" alpine:3.22 "/w/$2" 2>&1; fi
    }
    export -f run limit; export T
    if [ "$(uname -s)" = Linux ] || container ls >/dev/null 2>&1; then
        m=$(uname -m)
        if [ "$(uname -s)" = Darwin ] || [ "$m" = aarch64 ]; then
            want l1_arm64 0 bash -c 'run arm64 l1'; has "  0 bytes survive below sp" "below_sp_after_signal=0x0$"
            want "MUST FAIL: wrong e_machine" nonzero bash -c 'run arm64 bad'; has "  for that reason" "[Ee]xec format error"
            want "p_align 0 still runs (4K kernel)" 0 bash -c 'run arm64 pa0'
        else skp l1_arm64; fi
        if [ "$(uname -s)" = Darwin ] || [ "$m" = x86_64 ]; then want l2_x86_64 0 bash -c 'run amd64 l2'; else skp l2_x86_64; fi
    else skp "linux proofs (needs Linux or a running 'container' service)"; fi
else bad "assemble linux proofs"; fi

dll=$(ls /opt/homebrew/opt/llvm*/bin/llvm-dlltool /usr/lib/llvm-*/bin/llvm-dlltool 2>/dev/null | head -1)
lnk=$(ls /opt/homebrew/opt/lld*/bin/lld-link /usr/lib/llvm-*/bin/lld-link 2>/dev/null | head -1)
if [ -n "$dll" ] && [ -n "$lnk" ]; then
    "$dll" -m i386:x86-64 -d w1_kernel32.def -l "$T/k32.lib" && clang --target=x86_64-windows-msvc -c w1_hello.s -o "$T/w1.obj" &&
    want "w1_hello links as PE (not run)" 0 "$lnk" /entry:start /subsystem:console /nodefaultlib "/out:$T/w1.exe" "$T/w1.obj" "$T/k32.lib"
else skp "w1_hello (needs llvm-dlltool and lld-link)"; fi

if command -v zig >/dev/null; then
    want "w2_headers: Windows constants match mingw-w64" 0 zig cc -target x86_64-windows-gnu -c w2_headers.c -o "$T/w2.obj"
    want "MUST FAIL: planted wrong MSG size" nonzero zig cc -DBAD -target x86_64-windows-gnu -c w2_headers.c -o "$T/w2.obj"; has "  for that reason" "static assertion failed"
else skp "w2_headers (needs zig)"; fi

echo "$pass passed, $fail failed, $skip skipped"
[ "$fail" = 0 ]
