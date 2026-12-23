#!/bin/sh
# mc imm, mc rival, mc new, the window template, the dispatcher.
here=$(cd "$(dirname "$0")/.." && pwd); mc="$here/scripts/mc"
t=$(mktemp -d); p=0; f=0
ok() { if [ "$1" = 0 ]; then p=$((p+1)); else f=$((f+1)); echo "FAIL $2"; fi; }
has() { printf '%s' "$1" | grep -qF -- "$2"; ok $? "$3"; }
python3 - "$here/scripts" <<'P'; ok $? "imm: every sequence rebuilds its constant"
import random, re, sys
sys.path.insert(0, sys.argv[1]); sys.dont_write_bytecode = True
from mclib.cmd_imm import options, logical
M = (1 << 64) - 1
def run(seq):
    r = 0
    for s in seq:
        m = re.fullmatch(r"(movz|movn|movk|orr) (x|w)0, (?:[wx]zr, )?#(0x[0-9a-f]+)(?:, lsl #(\d+))?", s)
        if not m: return None
        op, w, v, sh = m[1], m[2], int(m[3], 16), int(m[4] or 0)
        full = M if w == "x" else M >> 32
        if op in ("movz", "movn") and v > 0xffff: return -1
        if op == "orr" and not logical(v, 64 if w == "x" else 32): return -1
        r = {"movz": v << sh, "orr": v, "movn": ~(v << sh) & full, "movk": r & ~(0xffff << sh) | v << sh}[op]
    return r
random.seed(1); bad = n = 0
for i in range(40000):
    v = random.choice([random.getrandbits(64), random.getrandbits(32), random.getrandbits(16) << 16 * random.randrange(4),
        M ^ random.getrandbits(16) << 16 * random.randrange(4), (random.getrandbits(16) * 0x0001000100010001) ^ random.getrandbits(16) << 16 * random.randrange(4)])
    for c, s in options(v, 64, "int", None):
        if c == "gpr":
            n += 1
            if run(s) != v: bad += 1; print(hex(v), s)
print("imm: %d sequences" % n); sys.exit(bad > 0)
P
python3 - "$here/scripts" <<'P'; ok $? "imm: logical() agrees with the assembler"
import random, sys
sys.path.insert(0, sys.argv[1]); sys.dont_write_bytecode = True
from mclib.cmd_imm import logical
from mclib.oracle import asm_each
random.seed(2); vs = []
for _ in range(400):
    e = 1 << random.randrange(1, 7); k = random.randrange(1, e); r = random.randrange(e)
    x = (1 << k) - 1; x = (x >> r | x << e - r) & (1 << e) - 1; v = sum(x << i for i in range(0, 64, e))
    vs += [v, v ^ 1 << random.randrange(64)]
got = asm_each(["and x0, x1, #0x%x" % v for v in vs], "arm64")
bad = [hex(v) for v, g in zip(vs, got) if logical(v, 64) != isinstance(g, bytes)]
print("logical: %d values, %d differ" % (len(vs), len(bad)), bad[:3]); sys.exit(bool(bad))
P
has "$("$mc" imm 860.0)" "d2dc0000 ; movz x0, #0xe000, lsl #32" "imm double"
has "$("$mc" imm -510)" "movn x0, #0x1fd" "imm negative"
"$mc" imm zork 2>/dev/null; [ $? = 2 ]; ok $? "imm rejects junk"
printf 'int f(int*a,int n){int s=0;for(int i=0;i<n;i++)s^=a[i]*3;return s;}\nint g(int x){return x+1;}\n' > "$t/r.c"
r=$("$mc" rival "$t/r.c"); has "$r" "loop at" "rival finds the loop"; has "$r" "floor " "rival prints the floor"; has "$r" "g: " "rival shows g"; has "$r" "no loop" "rival: g has none"
"$mc" rival "$t/r.c" --sym zork 2>/dev/null; [ $? = 2 ]; ok $? "rival rejects an unknown function"
cat >"$t/r.words" <<'W'
_r:
b4000061 ; cbz x1, out
8b010008 ; add x8, x0, x1
4ea11c20 ; mov v0.16b, v1.16b
out:
d65f03c0 ; ret
W
"$mc" enc --ren x1=x8,x8=x1,v1=v31 "$t/r.words" >"$t/r2.words" && "$mc" words "$t/r2.words" >/dev/null; ok $? "enc --ren swaps registers and the listing still verifies"
has "$(cat "$t/r2.words")" "b4000068 ; cbz x8, out" "enc --ren keeps the branch offset"
"$mc" enc --ren x1=x8 "$t/r.words" >/dev/null 2>&1; [ $? = 2 ]; ok $? "enc --ren refuses a collision"
"$mc" probe --json | sed '/FEAT_PMULL/d' >"$t/o.json"; has "$("$mc" probe --diff "$t/o.json")" "only here (do not ship without a run-time test): FEAT_PMULL" "probe --diff names the lost feature"
"$here/examples/copy/race.sh" --no-time >/dev/null; ok $? "copy example equals memcpy"
(cd "$t" && "$mc" new cli lc >/dev/null && lc/build.sh >/dev/null 2>&1; seq 1 70000 >s1; printf 'x\ny' >s2; : >s3
"$mc" lint lc/lc.s >/dev/null || echo lint; for i in 1 2 3 4 5 6 7 8 9; do cat s1 s1 s1; done >s4
for i in s1 s2 s3 s4; do set -- $(wc -lc <$i); [ "$(lc/lc $i)" = "$1 $2 $i" ] && [ "$(cat $i | lc/lc)" = "$1 $2" ] || echo "bad $i"; done
lc/lc nofile s2 >out 2>err; [ $? = 1 ] && grep -q nofile err && grep -q "^1 3 s2" out || echo "bad error path"
lc/lc s2 >&- 2>/dev/null; [ $? = 1 ] || echo "lost output not seen") >"$t/cli"; [ ! -s "$t/cli" ]; ok $? "cli template: $(cat "$t/cli")"
printf '_f:\nd2800541 ; mov x0, #42\n54000020 ; b.eq out\nd503201f ; nop\nout:\nd65f03c0 ; ret\n' >"$t/w.words"
has "$("$mc" words "$t/w.words" --fix "$t/w2.words" 2>&1)" "one instruction off" "words names an off-by-one branch"; "$mc" words "$t/w2.words" >/dev/null; ok $? "words --fix output verifies"
"$mc" dis "$t/w.words" >/dev/null 2>&1; [ $? = 2 ]; ok $? "dis refuses a text listing"
has "$("$mc" audit --diff "$t/lc/lc" "$t/lc/lc")" "imports   +none  -none" "audit --diff of equal files"
has "$("$mc" dis d503201f 17ffffff)" "<- loop from 0x4" "dis marks a loop"
printf '#include <stdint.h>\n#include <stddef.h>\nvoid gen(uint8_t *p, size_t n, uint64_t s) { for (size_t i = 0; i < n; i++) p[i] = i + 2 <= n && i %% 3 == 0 ? 0xc3 : i %% 3 == 1 ? 0xa9 : 97; }\n' >"$t/g.c"
r=$("$mc" race --asm "$here/examples/utf8/utf8.s" --vs "$here/examples/utf8/utf8.s" --ref "$here/examples/utf8/utf8_ref.c" --sym utf8 --sig "u64 (in u8 s[n], size n)" --gen "$t/g.c" --n 4096 --rounds 5 --layouts 3)
has "$r" "PASS" "race --gen passes"; has "$r" "vs utf8.s" "race --vs times a second hand version"
has "$("$mc" insn --raw "ldr q0,[x1]; str q0,[x2]")" "hold one address" "insn --raw warns about one shared address"
has "$("$mc" race --asm "$here/examples/utf8/utf8.s" --ref "$here/examples/utf8/utf8_ref.c" --sym utf8 --sig "u64 (in u8 s[n], size n)" --n 16,4096 --rounds 5 --layouts 3)" "TIME DOES NOT GROW" "race says when random data ends the loop early"
"$here/examples/utf8/run.sh" fuzz >"$t/u8" 2>&1; ok $? "utf8 example equals its reference"
r=$("$mc" race --asm "$here/examples/countge/countge.s" --ref "$here/examples/countge/countge_ref.c" --sym countge --sig "u64 (in u8 s[n], size n, u32 k=0..255)" --dist 16:9,4096:1 --rounds 5 --layouts 3 --cases 50)
has "$r" "size mix: " "race gives one speed for a size mix"; has "$r" "x the limit" "race gives the distance to the floor"
"$mc" new kernel kk "u64 (in u8 s[n], size n)" -d "$t/k" >/dev/null; ok $? "new kernel"
sed -i.bak 's/return 0;/uint64_t r = 0; for (size_t i = 0; i < n; i++) r += s[i]; return r;/' "$t/k/kk_ref.c"
sh "$t/k/race.sh" --no-time >/dev/null 2>&1; [ $? = 1 ]; ok $? "the stub must lose the race until it is written"
"$mc" new kernel kw "u64 (u64 a)" --words -d "$t/kw" >/dev/null; sed -i.bak 's/return 0;/return a;/' "$t/kw/kw_ref.c"
sh "$t/kw/race.sh" --no-time >/dev/null; ok $? "a hex stub races (identity)"
"$mc" new kernel kk "u64 (in u8 s[n], size n)" -d "$t/k" >/dev/null 2>&1; [ $? = 2 ]; ok $? "new never overwrites"
python3 - "$here/scripts" <<'P'; ok $? "every script parses as python 3.9"
import ast, glob, sys
for f in glob.glob(sys.argv[1] + "/mclib/*.py") + [sys.argv[1] + "/mc"]:
    ast.parse(open(f, encoding="utf-8").read(), f, feature_version=(3, 9))
P
cg() { "$mc" race --asm "$here/examples/countge/countge.s" --ref "$here/examples/countge/countge_ref.c" --sym countge --sig "u64 (in u8 s[n], size n, u32 k=0..255)" --cases 50 "$@"; }
r=$(MC_CACHE="$t/c1" cg --dist 0-63:9,4096:1 --rounds 5 --layouts 3); has "$r" "  mix  " "race times a random size mix"; has "$r" "a new order each round" "race names the mix"
cat >"$t/slow65.s" <<'A'
.globl _cn
_cn: mov x3, #0
 cbz x1, 2f
 cmp x1, #40
 b.ls 2f
 mov x4, #200
1: subs x4, x4, #1
 b.ne 1b
2: mov x0, x1
 ret
A
printf '#include <stdint.h>\n#include <stddef.h>\nuint64_t cn(const uint8_t *s, size_t n) { return n; }\n' >"$t/cn.c"
r=$(MC_CACHE="$t/c1" "$mc" race --asm "$t/slow65.s" --ref "$t/cn.c" --sym cn --sig "u64 (in u8 s[n], size n)" --steps)
printf '%s\n' "$r" | grep -q '^ *41 .*STEP'; ok $? "race --steps finds a planted slow path at 41"
[ "$(printf '%s\n' "$r" | grep -c STEP:)" = 1 ]; ok $? "race --steps marks only that size"
sed 's/#200/#400/' "$t/slow65.s" >"$t/s2" && mv "$t/s2" "$t/slow65.s"
for i in 1 2; do r=$(MC_CACHE="$t/c1" "$mc" race --asm "$t/slow65.s" --ref "$t/cn.c" --sym cn --sig "u64 (in u8 s[n], size n)" --n 100 --rounds 5 --layouts 3); sed 's/#400/#100/' "$t/slow65.s" >"$t/s2"; mv "$t/s2" "$t/slow65.s"; done
has "$r" "faster" "race remembers the last run"; has "$r" "last run " "race prints the last run"
printf '.arch x86_64\nf:\n74 01 ; je c1\n90 ; nop\nc1: c3 ; ret\n' >"$t/hx.words"; "$mc" words "$t/hx.words" >/dev/null; ok $? "words takes a label that looks like a hex byte"
"$here/examples/tiny-elf/build.sh" "$t/wcl" >/dev/null && [ "$(wc -c <"$t/wcl" | tr -d ' ')" = 253 ]; ok $? "tiny-elf is 253 bytes"
SRC=wcl191.words "$here/examples/tiny-elf/build.sh" "$t/wcl191" >/dev/null && [ "$(wc -c <"$t/wcl191" | tr -d ' ')" = 191 ]; ok $? "tiny-elf, second layout: 191 bytes"
r=$("$mc" audit "$t/wcl191"); has "$r" "no problems" "audit: a hand-made ELF without sections is not scolded for RWX"
r=$("$mc" audit "$t/wcl"); has "$r" "66 instructions" "audit reads a file with overlapped headers"
if [ "$(uname -s) $(uname -m)" = "Darwin arm64" ]; then
  "$mc" lint "$here/assets/templates/jit.s" >/dev/null; ok $? "jit template lints"
  "$mc" new jit jj -d "$t/j" >/dev/null && "$t/j/build.sh" && [ "$("$t/j/jj" 3 2 0 -70000 | tail -1)" = -69982 ]; ok $? "jit template computes"
  has "$("$mc" dis $("$t/j/jj" 3 2 0 5 | sed -n 's/.*words://p'))" "madd x1, x1, x0, x2" "jit template prints words that mc dis reads"
  r=$("$mc" insn --lat "udiv x0, x1, x2"); [ "$(printf '%s' "$r" | grep -c destination)" = 0 ]; ok $? "insn --lat: udiv does not read its destination"
  has "$("$mc" insn --lat "fmla v0.4s, v1.4s, v2.4s")" "destination" "insn --lat: fmla does"
  MC_CACHE="$t/c2" "$mc" floor "$here/examples/countge/countge.s" --chip here >/dev/null 2>&1; [ $? = 2 ]; ok $? "floor --chip here wants a table first"
  MC_CACHE="$t/c2" "$mc" insn --table >/dev/null && has "$(MC_CACHE="$t/c2" "$mc" floor "$here/examples/countge/countge.s" --chip here)" "measured here" "insn --table feeds floor"
  has "$("$mc" insn --pair "fmov d0, x1" "ldr x0, [x1]")" "they share a unit" "insn --pair: fmov from x takes a load slot"
  has "$("$mc" insn --pair "add x0, x1, x2" "add v0.4s, v1.4s, v2.4s")" "no shared limit" "insn --pair: int and vector adds are apart"
  has "$("$mc" insn --pair "fcsel d0, d1, d2, lo" "fcmp d0, d1" --json)" '"share": 1.0' "insn --pair: operands do not meet, so no fusion"
  printf '1:\n%s\nsubs x0, x0, #1\nb.ne 1b\nret\n' "lsl x5, x3, #3; add x6, x3, x4; lsl x7, x3, #5; add x8, x3, x4; add x9, x3, x4; add x10, x3, x4" | tr ';' '\n' > "$t/sd.s"
  has "$("$mc" floor "$t/sd.s" --chip m4)" "Swap: add x6, x3, x4 -> add x6, x4, x3" "floor names the operand swap"
  r=$("$mc" floor "$t/sd.s" --chip m4-e); case "$r" in *Swap*) false;; *) true;; esac; ok $? "floor: no such note for an E core"
  printf 'mov x3, #5\nmov x4, #7\n' | cat - "$t/sd.s" > "$t/se.s"; r=$("$mc" floor "$t/se.s" --chip m4); case "$r" in *Swap*) false;; *) true;; esac; ok $? "floor: nor for small constants"
  printf '1:\nfcmp s0, s1\nadd x3, x3, #1\nfcsel s0, s0, s1, mi\nsubs x0, x0, #1\nb.ne 1b\nret\n' > "$t/ap.s"
  r=$("$mc" floor "$t/ap.s" --chip m4); has "$r" "right behind" "floor: fcsel should stand behind its fcmp"; has "$r" "floor 4.00" "floor: apart costs 4"
  printf '1:\nadd x3, x3, #1\nfcmp s0, s1\nfcsel s0, s0, s1, mi\nsubs x0, x0, #1\nb.ne 1b\nret\n' > "$t/ad.s"
  r=$("$mc" floor "$t/ad.s" --chip m4); has "$r" "floor 2.00" "floor: side by side costs 2"; case "$r" in *"right behind"*) false;; *) true;; esac; ok $? "floor: no note when they touch"
  printf '1:\nfmul d0, d0, d1\nfneg d0, d0\nsubs x0, x0, #1\nb.ne 1b\nret\n' > "$t/ng.s"; has "$("$mc" floor "$t/ng.s" --chip m4)" "fold the sign" "floor: fneg in a chain"
  mkdir -p "$t/c2/build/0123456789" && touch -t 202001010000 "$t/c2/build/0123456789"; MC_CACHE="$t/c2" "$mc" build "$t/j/jj.s" -o "$t/jb" >/dev/null 2>&1; [ ! -e "$t/c2/build/0123456789" ]; ok $? "build drops week-old objects"
fi
r=$("$mc" dis -f 8b030408); has "$r" "imm6[15:10]=1" "dis -f names the fields"
HOME="$t/h" "$here/install.sh" "$t/h/s/machine-code" >/dev/null 2>&1 && HOME="$t/h" "$here/install.sh" "$t/h/s/machine-code" >/dev/null 2>&1; ok $? "install twice"
[ "$(ls "$t/h/s")" = machine-code ]; ok $? "install leaves one skill in the folder"
sh "$here/examples/countge/race.sh" --no-time >/dev/null; ok $? "example countge is right"
sh "$here/examples/argmin/race.sh" --no-time --specials >/dev/null; ok $? "example argmin is right, NaN and infinities too"
sh "$here/examples/prefix/race.sh" --no-time >/dev/null; ok $? "example prefix is right"
if [ "$(uname -m)" = arm64 ] || [ "$(uname -m)" = aarch64 ]; then
  sh "$here/examples/histogram/race.sh" --no-time >/dev/null; ok $? "example histogram is right"
  sh "$here/examples/histogram/race.sh" --no-time --n 3071,3073,3085,4099,20011 >/dev/null; ok $? "example histogram is right at odd lengths of the 8-table path"
  RUN=1 sh "$here/examples/histogram/race.sh" --no-time >/dev/null; ok $? "example histogram is right on runs"
  K=0..1100 sh "$here/examples/filter/race.sh" --no-time >/dev/null; ok $? "example filter is right"
  K=0..1100 sh "$here/examples/filter/race.sh" --alias dst=src >/dev/null; ok $? "example filter in place"
  for d in 1024 1048; do
    printf 'add x3, x2, #%s\nadd x4, x3, #%s\nadd x5, x4, #%s\n1: ldrb w9, [x0], #1\nldr w10, [x2, x9, lsl #2]\nldr w11, [x3, x9, lsl #2]\nldr w12, [x4, x9, lsl #2]\nldr w13, [x5, x9, lsl #2]\nsubs x1, x1, #1\nb.ne 1b\nret\n' $d $d $d > "$t/cl.s"
    r=$("$mc" floor "$t/cl.s" --chip m4); case "$d $r" in 1024*"4 loads sit 1024 bytes apart"*) true;; 1048*"bytes apart"*) false;; 1048*) true;; *) false;; esac; ok $? "floor: load clash, tables $d bytes apart"
  done
  for g in 0..4 1..1; do
    GAIN=$g sh "$here/examples/premul/race.sh" --no-time >/dev/null; ok $? "example premul is right, gain $g"
    GAIN=$g SS=ds sh "$here/examples/premul/race.sh" --alias dst=src >/dev/null; ok $? "example premul in place, gain $g"
  done
  cc -O2 -ffp-contract=off "$here/examples/premul/prove.c" -lm -o "$t/prove" && "$t/prove" >/dev/null; ok $? "premul: rounding holds for all products"
fi
if [ "$(uname -sm)" = "Darwin arm64" ]; then
  # programs from listings
  "$mc" new cli shout --words -d "$t/cw" >/dev/null && "$t/cw/build.sh" >/dev/null && [ "$(echo 'Hello {z}, 70' | "$t/cw/shout")" = 'HELLO {Z}, 70' ]; ok $? "cli listing runs"
  cat "$t/cw/shout" "$t/cw/shout" "$t/cw/shout" > "$t/s4"; "$t/cw/shout" < "$t/s4" > "$t/s5"; LC_ALL=C tr a-z A-Z < "$t/s4" | cmp -s - "$t/s5"; ok $? "cli listing: more than one read"
  E="$mc"; F="--format macho-arm64 --import libSystem:_read"
  r=$("$E" emit "$t/cw/shout.words" -o "$t/cx" $F --bss 65536 2>&1); has "$r" "add --import libSystem:_write" "emit names the missing import"
  r=$("$E" emit "$t/cw/shout.words" -o "$t/cx" $F --import libSystem:_write 2>&1); has "$r" "add --bss" "emit names the missing bss"
  r=$("$E" emit "$t/cw/shout.words" -o "$t/cx" --format macho-arm64 --import libSystem:_write --import libSystem:_read --bss 65536 2>&1); has "$r" "in the listing's order" "emit sees swapped imports"; [ ! -e "$t/cx" ]; ok $? "emit writes nothing that would crash"
  "$E" words "$t/cw/shout.words" -o "$t/cx.bin" >/dev/null; r=$("$E" emit "$t/cx.bin" -o "$t/cx" --format macho-arm64 2>&1); has "$r" "there is no --import" "emit: raw bytes that load an import slot"
  sed 's/^52800020 ; mov w0, #1 /52800040 ; mov w0, #1 /' "$t/cw/shout.words" > "$t/cy.words"; r=$("$E" emit "$t/cy.words" -o "$t/cx" $F --import libSystem:_write --bss 65536 2>&1); has "$r" "does not verify" "emit checks the words"
  printf '#include <stdint.h>\n#include <stddef.h>\nvoid work(uint8_t *p, size_t n) { for (size_t i = 0; i < n; i++) if (p[i] >= 97 && p[i] < 123) p[i] -= 32; }\n' > "$t/work.c"
  r=$("$E" race --asm "$t/cw/shout.words" --ref "$t/work.c" --sym work --no-time --sig "void (inout u8 p[n], size n=16..4096/16)"); has "$r" "PASS" "race starts at the label, not at the first word"; has "$r" "hand 48 bytes" "race: size of that function only"
  r=$("$E" race --asm "$t/cw/shout.words" --ref "$t/work.c" --sym main --no-time --sig "void (inout u8 p[n], size n=16..4096/16)" 2>&1); has "$r" "cannot run at another address" "race refuses adrp code"
  r=$("$E" race --asm "$t/cw/shout.words" --ref "$t/work.c" --sym work --n 16 --cases 10 --sig "void (inout u8 p[70000], size n=16..4096/16)"); has "$r" "no time: one call costs under 2%" "race: the restore drowns the call"
  r=$("$E" floor "$here/examples/histogram/histogram.words"); has "$r" "cycles per pass: loop" "floor: costliest loop first"
  # sizes by name, ranges from sizes, in place
  r=$(sh "$here/examples/premul/race.sh" --n h=3,ds=700,ss=700,9 --layouts 2 --rounds 5); has "$r" "w=9 h=3 ds=700 ss=700" "race --n: sizes by name"
  r=$(sh "$here/examples/premul/race.sh" --n zz=3 2>&1); has "$r" "sizes are w h ds ss" "race --n: unknown size"
  r=$("$E" race --asm "$t/work.c" --ref "$t/work.c" --sym work --sig "void (inout u8 p[n], size n=k..9, size k=m..9, size m=1..1)" 2>&1); has "$r" "must come first" "race: order of ranges that use ranges"
  printf '.globl _ov\n_ov: ldr q0, [x1]\nmvn v1.16b, v0.16b\nmov v1.d[0], v0.d[0]\nstr q1, [x0]\nldr q0, [x1, #8]\nmvn v0.16b, v0.16b\nstr q0, [x0, #8]\nret\n' > "$t/ov.s"
  printf '#include <stdint.h>\nvoid ov(uint8_t *d, const uint8_t *s) { uint8_t t[24]; for (int i = 0; i < 24; i++) t[i] = s[i]; for (int i = 0; i < 24; i++) d[i] = i < 8 ? t[i] : ~t[i]; }\n' > "$t/ov.c"
  r=$("$E" race --asm "$t/ov.s" --ref "$t/ov.c" --sym ov --sig "void (out u8 d[24], in u8 s[24])" --no-time); has "$r" "PASS" "race: right when the buffers are apart"
  r=$("$E" race --asm "$t/ov.s" --ref "$t/ov.c" --sym ov --sig "void (out u8 d[24], in u8 s[24])" --alias d=s); has "$r" "FAIL  result  d[8]" "race --alias finds the overlap"
  printf 'void cr(int *p, unsigned long n) { *(volatile int *)16 = 1; }\n' > "$t/cr.c"
  r=$("$E" race --asm "$t/cr.c" --ref "$t/cr.c" --sym cr --sig "void (inout i32 p[n], size n)" --no-time 2>&1); has "$r" "the reference crashed" "race: a crash in clang -O3 is told"
  has "$("$E" insn --lat "ld1 {v0.d}[1], [x0]")" "roundtrip" "insn: lane load"; has "$("$E" insn --lat "ld1r {v0.4s}, [x0]")" "roundtrip" "insn: ld1r"
  r=$("$E" insn --each "foo x1" "add x0, x1, x2" 2>/dev/null); rc=$?; has "$r" "add x0, x1, x2  " "insn --each goes on after a bad line"; [ $rc = 1 ]; ok $? "insn --each: and still says 1"
  r=$("$E" call "$t/ov.s" 2>&1); has "$r" "mc step" "call points .s files elsewhere"
  has "$("$E" audit "$t/cw/shout")" "(page padding)" "audit: no advice on a file of mc emit"
  sh "$here/examples/hexdec/race.sh" --no-time >/dev/null; ok $? "example hexdec is right, dst past ret is free"
  sed '/^L_longbad:/,$s/add     x0, x5, x0, lsr #1/add     x0, x5, x0, lsr #2/' "$here/examples/hexdec/hexdec.s" > "$t/hx.s"
  r=$(MC_CACHE="$t/c3" "$mc" race --asm "$t/hx.s" --ref "$here/examples/hexdec/hexdec_ref.c" --sym hexdec --no-time --gen "$here/examples/hexdec/valid.c" --sig "u64 (out u8 dst[n] valid ret, in u8 src[2*n], size n=100..120)"); has "$r" "--buf src=file:" "race: a long failing input goes to a file"
  cmd=$(printf '%s' "$r" | sed -n 's/.*watch it fail: mc //p'); eval "\"$mc\" $cmd" | grep -q "returned after"; ok $? "the replay line with a file runs"
  r=$(sh "$here/examples/hexdec/race.sh" --n 4096); has "$r" "floor: n=4096 runs at 1.0" "race: floor per byte of the right buffer"
  sed 's/strb    w12, \[x0, x11\]/strb    wzr, [x0, x11]/' "$here/examples/hexdec/hexdec.s" > "$t/hy.s"
  r=$("$mc" race --asm "$t/hy.s" --ref "$here/examples/hexdec/hexdec_ref.c" --sym hexdec --no-time --gen "$here/examples/hexdec/valid.c" --gen-exact --sig "u64 (out u8 dst[n] valid ret, in u8 src[2*n], size n)"); has "$r" "FAIL  result  dst[" "race: valid still checks the bytes before ret"
  r=$("$mc" race --asm "$t/hx.s" --ref "$t/hx.s" --sym hexdec --sig "u64 hexdec(uint8_t *dst, const uint8_t *src, size_t n)" 2>&1); has "$r" 'out u8 dst[n], in u8 src[n], size n' "race: a C prototype gets its translation"
  mkdir -p "$t/inc" && cp "$here/examples/hexdec/hexdec.s" "$t/inc/body.inc" && printf '.include "body.inc"\n' > "$t/inc/w.s" && "$mc" race --asm "$t/inc/w.s" --ref "$here/examples/hexdec/hexdec_ref.c" --sym hexdec --no-time --cases 10 --sig "u64 (out u8 dst[n] valid ret, in u8 src[2*n], size n)" >/dev/null; ok $? "race: .include finds a file beside the source"
  r=$(sh "$here/examples/prefix/race.sh" --json | python3 -c 'import json,sys; r=json.load(sys.stdin); print([t["n"] for t in r["tiny"]], r["timing"][-1]["mix"], r["won"])'); has "$r" "[1, 2, 4, 8] 0-63:1 True" "race: tiny sizes are timed by default, apart from the verdict"
  printf '.text\n.globl _p\n_p: mov w9, #40\n9: subs w9, w9, #1\nb.ne 9b\nmov w8, #0\ncbz x1, 2f\n1: ldr w3, [x0], #4\nadd w8, w8, w3\nsubs x1, x1, #1\nb.ne 1b\n2: mov w0, w8\nret\n' > "$t/tiny.s"
  printf '#include <stdint.h>\n#include <stddef.h>\nuint32_t p(const uint32_t *a, size_t n) { uint32_t t = 0; for (size_t i = 0; i < n; i++) t += a[i]; return t; }\n' > "$t/tiny.c"
  r=$("$mc" race --asm "$t/tiny.s" --ref "$t/tiny.c" --sym p --sig "u32 (in u32 a[n], size n)" --report); has "$r" "tiny: LOSS n=1 " "race names a loss at tiny sizes"; r2=$(sh "$here/examples/argmin/race.sh"); has "$r2" "or better from n=" "race: where the loss ends"; has "$r" "x SLOWER" "the report line carries it"
fi
sed 's/cmhs/cmhi/' "$here/examples/countge/countge.s" > "$t/bad.s"
r=$("$mc" race --asm "$t/bad.s" --ref "$here/examples/countge/countge_ref.c" --sym countge --sig "u64 (in u8 s[n], size n, u32 k=0..255)")
has "$r" "watch it fail: mc step" "race prints the replay line for a planted bug"
cmd=$(printf '%s' "$r" | sed -n 's/.*watch it fail: mc //p'); eval "\"$mc\" $cmd" | grep -q "returned after"; ok $? "the replay line runs"
r=$("$mc" prob 2>&1); has "$r" "probe" "dispatcher suggests the near name"
if [ "$(uname -s) $(uname -m)" = "Darwin arm64" ]; then
  "$mc" new window ww -d "$t/w" >/dev/null && "$t/w/build.sh" >/dev/null 2>&1; ok $? "window builds"
  "$t/w/ww" --shot "$t/w/o.bmp" 801 33 3; ok $? "window draws headless"
  if [ "${MC_GUI:-0}" = 1 ]; then   # opens a window for 6 s; works on a locked screen too
    clang -dynamiclib -fno-objc-arc -mmacosx-version-min=14.0 "$here/tests/fakelink.m" -framework AppKit -framework QuartzCore -o "$t/fake.dylib"
    r=$(DYLD_INSERT_LIBRARIES="$t/fake.dylib" "$t/w/ww" --live 2>&1); has "$r" "117.65 ticks/s, 6 of 600 refreshes late, longest interval 25.0 ms" "window --live counts planted late refreshes"
  fi
  [ "$(python3 -c 'import struct,sys; d=open(sys.argv[1],"rb").read(); print(struct.unpack_from("<I",d,2)[0]==len(d))' "$t/w/o.bmp")" = True ]; ok $? "window: the BMP header holds the file size"
  [ "$(wc -c < "$t/w/o.bmp" | tr -d ' ')" = $((54 + 801*33*4)) ]; ok $? "bmp size"
fi
if [ "$(uname -s) $(uname -m)" = "Darwin arm64" ]; then
  "$mc" new threads thr -d "$t/thr" >/dev/null && "$t/thr/build.sh" >/dev/null 2>&1; r=$("$t/thr/thr"); ok $? "threads: all P-cores give the total of one"
  has "$r" "total 259831048" "threads: the total of the scalar C loop"
  "$mc" new kernel sme5 "void (out u8 d[n], size n)" --sme -d "$t/sme" >/dev/null
  r=$("$mc" lint "$t/thr/thr.s" "$t/sme/sme5.s"); has "$r" "0 errors, 0 warnings" "threads and sme stubs: lint clean"
  r=$("$mc" insn --each "add x0, x1, x2" "fmov x0, d1"); has "$r" "there and back" "insn --each: a line per choice"
  printf '3\n5\n9\n9\n40\n63\n' > "$t/sizes"
  r=$("$here/examples/countge/race.sh" --dist "@$t/sizes"); has "$r" "mix       hand" "race --dist @FILE"
  r=$("$here/examples/countge/race.sh" --md --n 64); has "$r" "| 64 | " "race --md"
fi
cat > "$t/c.words" <<'W'
_above:
4e010c40 ; dup v0.16b, w2
3dc00001 ; ldr q1, [x0]
6e203421 ; cmhi v1.16b, v1.16b, v0.16b
4e31b821 ; addv b1, v1.16b
1e260020 ; fmov w0, s1
4b0003e0 ; neg w0, w0
92401c00 ; and x0, x0, #0xff
d65f03c0 ; ret
_addf:
1e212800 ; fadd s0, s0, s1
d65f03c0 ; ret
_st:
b9000001 ; str w1, [x0]
d65f03c0 ; ret
_bad:
00000000 ; udf #0
W
if [ "$(uname -m)" = arm64 ] || [ "$(uname -m)" = aarch64 ]; then
  r=$(PATH=/usr/bin:/bin "$mc" call "$t/c.words" u8:1,2,3,200,5,6,7,8,9,10,11,12,13,14,15,16 16 9); has "$r" "u64 = 8 " "call: integer result"
  r=$("$mc" call "$t/c.words" --sym _addf --ret f32 1.5f -2.25f); has "$r" "f32 = -0.75" "call: floats, one negative"
  r=$("$mc" call "$t/c.words" --sym _st --ret void u32:1,2 -7); has "$r" "argument 1 now u32:4294967289,2" "call: shows a changed buffer"
  "$mc" call "$t/c.words" u8:1,2,3 3 9 >/dev/null 2>"$t/e"; [ $? = 1 ]; ok $? "call: an over-read faults"
  r=$("$mc" call "$t/c.words" --sym _bad 2>&1); has "$r" "SIGILL" "call: a bad word is named"
fi
if [ "$(uname -s) $(uname -m)" = "Darwin arm64" ]; then
  printf '.globl _cb\n.p2align 6\n_cb: mov x2, #0\ncbz x1, 2f\n1: ldrb w3, [x0], #1\nadd x2, x2, x3\nsubs x1, x1, #1\nb.ne 1b\n2: mov x0, x2\nret\n' > "$t/cb.s"
  printf '#include <stdint.h>\n#include <stddef.h>\nuint64_t cb(const uint8_t*s,size_t n){uint64_t t=0;for(size_t i=0;i<n;i++)t+=s[i];return t;}\n' > "$t/cb.c"
  r=$("$mc" race --asm "$t/cb.s" --ref "$t/cb.c" --sym cb --sig "u64 (in u8 s[n], size n)"); has "$r" "0-63:1, a new order" "race: a size mix by default"
  has "$r" "branch misses per call" "race: says why the mix is slow"
  r=$("$here/examples/sme-sum/race.sh" --n 65536); has "$r" "vs sum8_neon.s" "sme-sum example races"
  cat > "$t/cpy.s" <<'S'
.arch_extension sme2
.text
.globl _cpy
.p2align 6
_cpy:
  stp d8, d9, [sp, #-64]!
  stp d10, d11, [sp, #16]
  stp d12, d13, [sp, #32]
  stp d14, d15, [sp, #48]
  smstart sm
  cntb x9, all, mul #4
  mov x10, #0
  whilelo pn8.b, x10, x2, vlx4
  b.none 2f
1: ld1b {z0.b-z3.b}, pn8/z, [x1, x10]
  st1b {z0.b-z3.b}, pn8, [x0, x10]
  add x10, x10, x9
  whilelo pn8.b, x10, x2, vlx4
  b.any 1b
2: smstop sm
  ldp d10, d11, [sp, #16]
  ldp d12, d13, [sp, #32]
  ldp d14, d15, [sp, #48]
  ldp d8, d9, [sp], #64
  ret
S
  printf '#include <stdint.h>\n#include <string.h>\nvoid cpy(uint8_t*restrict d,const uint8_t*a,size_t n){memcpy(d,a,n);}\n' > "$t/cpy.c"
  if [ "$(sysctl -n hw.optional.arm.FEAT_SME2 2>/dev/null)" = 1 ]; then
    r=$("$mc" race --asm "$t/cpy.s" --ref "$t/cpy.c" --sym cpy --sig "void (out u8 d[n], in u8 a[n], size n)" --n 4096); has "$r" "LOSS" "race: an SME copy that the core reads back is no win"
    has "$r" "one read of the result" "race: --use comes on by itself for SME"
  fi
  r=$("$mc" race --asm "$t/cpy.c" --ref "$t/cpy.c" --sym cpy --sig "void (out u8 d[n], in u8 a[n], size n)" --serial 2>&1); has "$r" "add --use" "race: --serial on a void function names --use"
  r=$("$mc" race --asm "$t/cpy.c" --ref "$t/cpy.c" --sym cpy --sig "void (out u8 d[n], in u8 a[n], size n)" --serial --use --n 256); has "$r" "n=256" "race: --serial --use times a void function"
  printf '#include <stdint.h>\n#include <stddef.h>\nuint64_t use(const void *p, size_t n) { uint64_t h = 1; for (size_t i = 0; i < n; i++) h = h * 31 + ((const uint8_t *)p)[i]; return h; }\n' > "$t/use.c"
  r=$("$mc" race --asm "$t/cpy.c" --ref "$t/cpy.c" --sym cpy --sig "void (out u8 d[n], in u8 a[n], size n)" --no-time --cflags -ffp-contract=off 2>&1); has "$r" "PASS" "mc: --cflags -x works without ="
  x=$("$mc" race --asm "$t/cpy.c" --ref "$t/cpy.c" --sym cpy --sig "void (out u8 d[n], in u8 a[n], size n)" --use "$t/use.c" --n 256 --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["timing"][0]["impl"]["hand"]["min"] > 200)'); has "$x" "True" "race: --use FILE.c times the real reader"
  "$mc" new kernel rr "void (out u8 d[n], in u8 a[n], size n)" -d "$t/rr" >/dev/null; grep -q "restrict d" "$t/rr/rr_ref.c"; ok $? "new kernel: the oracle keeps restrict"
fi
if [ "$(uname -m)" = arm64 ] || [ "$(uname -m)" = aarch64 ]; then
  r=$("$mc" super "x & -x"); has "$r" "2 instructions, 2 cycles" "super: lowest set bit"; has "$r" "no shorter one exists" "super: says the shorter ones were searched"
  r=$("$mc" super "c<='9' ? c-'0' : (c|32)-'a'+10" --args "u8 c" --pre "isxdigit(c)" --top 1); has "$r" "  4 instructions" "super: hex digit in 4"; has "$r" "PROVEN" "super: small ranges run on every input"
  r=$("$mc" super "x*0x123457+9" --max 1); has "$r" "nothing up to 1" "super: says when it finds nothing"
  r=$("$mc" super --neon --mask "c < 0x20 || c == '\"' || c == 92" --top 1); has "$r" "3 vector ops" "super --neon: JSON escape class in 3 ops"; has "$r" "all 256 inputs" "super --neon: proven"
  r=$("$mc" super --neon --mask "isalpha(c)" --top 4 --json | python3 -c 'import json,sys; s=[tuple(w[1] for w in x["words"]) for x in json.load(sys.stdin)["solutions"]]; print(len(s), len(set(s)))'); has "$r" "4 4" "super --neon: four answers are four ideas"
  r=$("$mc" super --neon --mask "isalpha(c)" --top 1); has "$r" "2 vector ops" "super --neon: isalpha in 2 ops"
  r=$("$mc" super --neon "x" --args "u16 x" 2>&1); has "$r" "one or two u8" "super --neon: refuses wide lanes"
  r=$("$mc" super "x" --args "u8 x=0..300" 2>&1); has "$r" "does not fit" "super: refuses a range outside the type"
  clang -O2 -w "$here/tests/byte_classes.c" -o "$t/bc" && r=$("$t/bc" && echo all-right); has "$r" "all-right" "idioms: the byte-class table is right on all inputs"
  mkdir "$t/mut" && cp -R "$here/scripts" "$t/mut/"
  python3 - "$t/mut/scripts/mclib/super_c.py" <<'P'
import sys
p = sys.argv[1]; s = open(p).read(); a = "case SUB: r = a - shf(b, o->t, o->k); break;"; assert a in s
open(p, "w").write(s.replace(a, a.replace("; break", " + 1; break")))
P
  r=$("$t/mut/scripts/mc" super "x-y+1" --max 1 2>&1); has "$r" "failed on the real words" "super: a wrong model is caught by the real words"
  r=$("$here/examples/json-escape/race.sh" --n 63 --cold); has "$r" "first call after 1024 KB of other code and data: hand" "race: --cold prints the first-call cost"
  cp -R "$here/examples/plasma" "$t/plasma" && "$t/plasma/build.sh" >/dev/null && "$t/plasma/plasma" --shot "$t/p.bmp" 37 23 5; ok $? "plasma: builds and draws an odd size"
  r=$(MC="$mc" "$t/plasma/test/kernels.sh" --no-time); [ "$(printf '%s\n' "$r" | grep -c PASS)" = 3 ]; ok $? "plasma: three kernels equal to C"
  r=$("$mc" build "$here/examples/bitboard/core.words" "$here/examples/bitboard/core_test.c" -o "$t/board" 2>&1 && "$t/board"); ok $? "bitboard: builds, five kernels equal to C"; has "$r" "ok: 3200000 poses" "bitboard: random grids and shapes"
  printf '.text\n.globl _f\n_f: fmov s0, #0.3\nldp w0, w1, [x2, #256]\nadd x0, x0, #5000\nret\n' > "$t/hi.s"; r=$("$mc" build "$t/hi.s" -o "$t/hi" 2>&1); [ "$(printf '%s\n' "$r" | grep -c 'hint: ')" = 3 ]; ok $? "build: a hint for each refused line"
  r=$("$here/examples/json-escape/race.sh" --n 64 --dist 0-63:1 --vs "$here/examples/json-escape/first_escape.s"); has "$r" "n=64" "race: --n and --dist together"; has "$r" "mix  " "race: the mix row is there too"
  has "$r" "vs first_escape.s" "race: --vs rival"; cp "$here/examples/json-escape/first_escape.s" "$t/v1.s"; for i in 2 3 4 5 6 7; do cp "$t/v1.s" "$t/v$i.s"; done
  x=$("$here/examples/json-escape/race.sh" --n 64 --vs "$t/v1.s" --vs "$t/v2.s" --vs "$t/v3.s" --vs "$t/v4.s" --vs "$t/v5.s" --vs "$t/v6.s" --vs "$t/v7.s"); has "$x" "vs v1.s" "race: --vs repeats, the first one counts"; has "$x" "vs v7.s" "race: nine sides in one race"
  has "$r" "time ratio 1.00" "race: code against itself is 1.00"
fi
# mc bind: every installed language must print the same bits
printf '#include <stdint.h>\n#include <stddef.h>\ndouble mix(float *restrict a, const int8_t *b, const uint16_t *c, size_t n, int32_t k, float g) { double s = 0; for (size_t i = 0; i < n; i++) { a[i] = a[i] * g + b[i] * k; s += a[i] - c[i / 2]; } return s / 3; }\nconst void *fnd(const uint8_t *s, int32_t c, size_t n) { for (size_t i = 0; i < n; i++) if (s[i] == c) return s + i; return 0; }\nint8_t neg(int16_t *v, size_t n) { for (size_t i = 0; i < n; i++) v[i] = -v[i]; return -5; }\n' > "$t/mix.c"
r=$("$mc" bind "$t/mix.c" "f64 (inout f32 in[n], in i8 b[n], in u16 c[n/2], size n=8..64/8, i32 k=-3..-3, f32 g=0.5..0.5)" -d "$t/b1" --run 2>&1); has "$r" "PASS" "bind: six types, a reserved word, a float return"
if command -v rustc >/dev/null; then
  grep -q "assert!(c.len() as i128 >= (n as i128)/2)" "$t/b1/main.rs"; ok $? "bind: the Rust wrapper checks the second length"
  sed 's/mix_checked(&mut in_, &b_, &c,/mix_checked(\&mut in_, \&b_, \&c[..3],/' "$t/b1/main.rs" > "$t/b1/short.rs"
  (cd "$t/b1" && rustc -O -C link-arg=mix.o short.rs -o short.out) 2>/dev/null; x=$("$t/b1/short.out" 2>&1); has "$x" "c.len() as i128 >=" "bind: a short slice panics before the kernel runs"
fi
r=$("$mc" bind "$t/mix.c" "ptr (in u8 s[n], i32 c=48..48, size n)" --sym fnd -d "$t/b2" --run 2>&1); has "$r" "PASS" "bind: a pointer return"
r=$("$mc" bind "$t/mix.c" "i8 (inout i16 v[n], size n)" --sym neg --lang c,python -d "$t/b3" --run 2>&1); has "$r" "fb fff5 ffd0" "bind: negative values keep their width"
printf '#include <stdint.h>\nvoid nm(uint8_t *a, uint8_t *b, const uint8_t *c, int8_t k) { *a = *c + k; *b = 7; }\n' > "$t/nm.c"
r=$("$mc" bind "$t/nm.c" "void (out u8 int[1], out u8 int_[1], in u8 printf[1]=0.5..300, i8 u=-2..-2)" -d "$t/b4" --run 2>&1); has "$r" "PASS" "bind: keywords, colliding names, odd bounds"
printf '#include <stdint.h>\n#include <stddef.h>\nvoid ln(const uint8_t *s, uint8_t *d, size_t n, int64_t k) { for (size_t i = 0; i + 1 < n; i++) d[i] = s[i + 1] - s[i] + k; }\n' > "$t/ln.c"
r=$("$mc" bind "$t/ln.c" "void (in u8 s[n], out u8 d[n + -1 + k/4], size n=1..64, i64 k)" -d "$t/b5" --run 2>&1); has "$r" "PASS" "bind: a length with signed terms"
r=$("$mc" bind "$t/mix.c" "i8 (inout i16 v[n], size n)" --sym neg --lang cobol -d "$t/b3" 2>&1); has "$r" "Known: c swift" "bind: an unknown language lists the known ones"
if [ "$(uname -m)" = arm64 ] || [ "$(uname -m)" = aarch64 ]; then
  r=$("$here/examples/popcount/race.sh" --no-time); has "$r" "PASS" "popcount: equal to C"
  "$mc" bind "$here/examples/popcount/popcount.s" "u64 (in u64 p[n], size n)" --lang python -d "$t/pc" >/dev/null
  x=$(python3 - "$t"/pc/libpopcount.* <<'P'
import sys
from ctypes import *
f = CDLL(sys.argv[1]).popcount; f.argtypes = [c_void_p, c_size_t]; f.restype = c_uint64
n = 2 * (1 << 27) + 13                                  # 2 GB of ones: two full blocks of 32-bit lanes and a tail
b = create_string_buffer(n * 8); memset(b, 255, n * 8)
print(f(b, n) == n * 64, f(None, 0) == 0)
P
)
  has "$x" "True True" "popcount: no lane overflows past 1 GB of ones, NULL with n = 0"
fi
python3 -c 'import shutil,sys; shutil.rmtree(sys.argv[1])' "$t"
echo "test_f: $p passed, $f failed"; [ $f = 0 ]
