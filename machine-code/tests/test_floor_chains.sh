#!/bin/sh
# Latency of every operand path the floor model claims: each op feeds itself through one operand, measured against the model, P and E core.
# An op 3% faster than the model fails (the floor would say stop too soon). More than 12% slower fails too, except the known ones.
here=$(cd "$(dirname "$0")/.." && pwd)
case "$(sysctl -n machdep.cpu.brand_string 2>/dev/null)" in *"Apple M4"*) ;; *) echo "SKIP needs an Apple M4: the model is measured there"; exit 0;; esac
exec python3 -B - "$here/scripts" <<'P'
import json, subprocess, sys
sys.path.insert(0, sys.argv[1])
from mclib import cmd_floor as F
KNOWN = ("E fmul v0.4s, v0.4s, v1.4s; fneg v0.4s, v0.4s", "E aese v0.16b, v1.16b", "E urecpe v0.4s, v0.4s", "P aese v0.16b, v1.16b; aesmc v0.16b, v0.16b", "E aese v0.16b, v1.16b; aesmc v0.16b, v0.16b")        # 4.6 for 4: pairs split over two decode groups; 2.2 to 2.5 on a 2-cycle path, 4 for 3
OPS = """fmla v0.4s, v1.4s, v2.s[1]|fmla v0.4s, v1.4s, v2.4s|fmla v0.2d, v1.2d, v2.d[1]|fmla v0.8h, v1.8h, v2.h[1]|fmls v0.4s, v1.4s, v2.s[1]|fmadd d0, d1, d2, d0|fmlal v0.4s, v1.4h, v2.4h
fcmla v0.4s, v1.4s, v2.4s, #90|mla v0.4s, v1.4s, v2.4s|mla v0.4s, v1.4s, v2.s[1]|smlal v0.4s, v1.4h, v2.4h|udot v0.4s, v1.16b, v2.16b|udot v0.4s, v1.16b, v2.4b[1]|smmla v0.4s, v1.16b, v2.16b
sqrdmlah v0.4s, v1.4s, v2.4s|uabal v0.8h, v1.8b, v2.8b|saba v0.4s, v1.4s, v2.4s|uadalp v0.4s, v1.8h|usra v0.4s, v1.4s, #3|ursra v0.4s, v1.4s, #3|sli v0.4s, v1.4s, #3
bsl v0.16b, v1.16b, v2.16b|bit v0.16b, v1.16b, v2.16b|tbx v0.16b, {v1.16b}, v2.16b|xtn2 v0.4s, v1.2d|shrn2 v0.16b, v1.8h, #4|sqxtn2 v0.8h, v1.4s|fcvtn2 v0.4s, v1.2d|ins v0.s[1], v1.s[2]
ld1 {v0.s}[1], [x1]|aese v0.16b, v1.16b|sha256h q0, q1, v2.4s|sha256su0 v0.4s, v1.4s|sha256su1 v0.4s, v1.4s, v2.4s|suqadd v0.16b, v1.16b|madd x0, x1, x2, x0|msub x0, x1, x2, x0
bfi x0, x1, #3, #7|movk x0, #7, lsl #16|fcmp d0, d1; fcsel d0, d1, d2, lo|fadd d0, d0, d1|fmul d0, d0, d1|fmin d0, d0, d1|fdiv d0, d0, d1|fsqrt s0, s0|fcvt d0, s0; fcvt s0, d0|frintn d0, d0
scvtf s0, s0|frecps s0, s0, s1|eor3 v0.16b, v0.16b, v1.16b, v2.16b|xar v0.2d, v0.2d, v1.2d, #3|tbl v0.16b, {v0.16b, v1.16b}, v2.16b|tbl v0.16b, {v1.16b, v2.16b}, v0.16b
pmull v0.1q, v0.1d, v1.1d|umull v0.8h, v0.8b, v1.8b|uaddlv h0, v0.16b|umaxv b0, v0.16b|addv b0, v0.16b|uabd v0.16b, v0.16b, v1.16b|cnt v0.16b, v0.16b|sqrdmulh v0.8h, v0.8h, v1.8h
fmul v0.4s, v0.4s, v1.s[1]|mul v0.4s, v0.4s, v1.s[1]|fcadd v0.4s, v0.4s, v1.4s, #90|faddp v0.4s, v0.4s, v1.4s|srshr v0.4s, v0.4s, #3|uqadd v0.16b, v0.16b, v1.16b|shrn v0.8b, v0.8h, #4
uxtl v0.8h, v0.8b|abs v0.4s, v0.4s|fcvtzs v0.4s, v0.4s|csel x0, x0, x1, lo|adds x0, x0, x1|adc x0, x0, x1|clz x0, x0|add x0, x0, x1, lsl #3|add x0, x1, x0, lsl #3|extr x0, x0, x1, #7
extr x0, x1, x0, #7|crc32cx w0, w0, x1|umulh x0, x0, x1|udiv x0, x0, x1|fmadd d0, d0, d1, d2|fmadd s0, s1, s2, s0|fmsub d0, d1, d0, d2|fmla v0.4s, v0.4s, v1.4s|fmla v0.4s, v0.4s, v1.s[1]
fmla v0.4s, v1.4s, v0.s[1]|fmlal v0.4s, v0.4h, v1.4h|fcmla v0.4s, v0.4s, v1.4s, #90|frecps v0.4s, v0.4s, v1.4s|frsqrts v0.4s, v0.4s, v1.4s|frsqrts d0, d1, d0|fmulx d0, d0, d1
fnmul d0, d0, d1|sha256su1 v0.4s, v0.4s, v1.4s|sha256su1 v0.4s, v1.4s, v0.4s|sha256su0 v0.4s, v0.4s|sha256h q0, q0, v1.4s|sha256h q0, q1, v0.4s|eor x0, x0, x1, ror #9|eor x0, x1, x0, ror #9
adds x0, x0, x1, lsl #3|sub x0, x0, x1, lsl #7|add x0, x0, w1, uxtb|add x0, x1, w0, uxtb|neg x0, x0, lsl #3|fmul v0.4s, v1.4s, v0.s[1]|sqrdmlah v0.4s, v0.4s, v1.4s|smlal v0.4s, v0.4h, v1.4h
udot v0.4s, v0.16b, v1.16b|smmla v0.4s, v0.16b, v1.16b|uabal v0.8h, v0.8b, v1.8b|bsl v0.16b, v0.16b, v1.16b|tbx v0.16b, {v0.16b}, v1.16b|tbl v0.16b, {v0.16b}, v1.16b|madd x0, x0, x1, x2
bfi x0, x0, #3, #7|bfi x1, x0, #3, #7; bfi x0, x1, #1, #3|csel x0, x1, x0, lo|ins v0.d[1], v0.d[0]|fcvtl v0.2d, v0.2s|fcvtn v0.2s, v0.2d|aese v0.16b, v1.16b; aesmc v0.16b, v0.16b
sha512h q0, q1, v2.2d|fabd d0, d0, d1|fminnm v0.4s, v0.4s, v1.4s|urecpe v0.4s, v0.4s|frecpe d0, d0|fmaxv s0, v0.4s|sadalp v0.4s, v0.8h|rev64 v0.16b, v0.16b|smull v0.4s, v0.4h, v1.4h
mvn x0, x0, lsl #3|bic x0, x0, x1, lsr #5|sdiv w0, w0, w1|fcmp d0, d1; fcsel d0, d0, d1, lo|fcmp s1, s0; fcsel s0, s0, s1, gt|fcmp d0, d1; nop; fcsel d0, d0, d1, lo
fsub d0, d0, d1; fabs d0, d0|fmul v0.4s, v0.4s, v1.4s; fneg v0.4s, v0.4s|fadd d0, d0, d1; nop; fneg d0, d0
fadd v0.4s, v0.4s, v1.4s; fmul v0.4s, v0.4s, v2.4s|fadd v0.4s, v0.4s, v1.4s; fmla v0.4s, v1.4s, v2.4s|fmul v0.4s, v0.4s, v1.4s; fmla v0.4s, v1.4s, v2.4s|fmla v0.4s, v0.4s, v1.4s; fadd v0.4s, v0.4s, v2.4s
fmul v0.4s, v0.4s, v1.4s; eor v0.16b, v0.16b, v2.16b|fmla v0.4s, v1.4s, v2.4s; fmax v0.4s, v0.4s, v3.4s|fadd v0.4s, v0.4s, v1.4s; fcvtzs v0.4s, v0.4s|fmul v0.4s, v0.4s, v1.s[1]; fadd v0.4s, v0.4s, v2.4s
fmla v0.4s, v1.4s, v2.s[1]; fmul v0.4s, v0.4s, v1.4s|fadd d0, d0, d1; fdiv d0, d0, d2|fadd d0, d0, d1; fcsel d0, d0, d2, lo|faddp v0.4s, v0.4s, v1.4s; fadd v0.4s, v0.4s, v2.4s|fmadd d0, d1, d2, d0; fsub d0, d0, d3
frecps v0.4s, v0.4s, v1.4s; fmul v0.4s, v0.4s, v2.4s|fcmla v0.4s, v1.4s, v2.4s, #90; fadd v0.4s, v0.4s, v3.4s|fadd s0, s0, s1; fabs s0, s0; fmul s0, s0, s2|fmul d2, d0, d1; fmov d0, d2""".replace("\n", "|").split("|")
bad = 0
for core in "PE":
    was = bad
    chip = F.CHIPS["m4" if core == "P" else "m4-e"]
    for o in OPS:
        body = [F.decode(4 * k, t.strip(), chip["lat"]) for k, t in enumerate(o.split(";"))]
        F.fuse(body, chip["lat"])
        want = F.chain(body, chip["lat"])[0]
        for _ in range(3):
            r = subprocess.run([sys.argv[1] + "/mc", "insn", "--raw", o, "--rounds", "60", "--json"] + ["--ecore"] * (core == "E"), capture_output=True, text=True)
            got = json.loads(r.stdout)["cycles_per_block"] if r.stdout.startswith("{") else 0
            ok = want * .97 <= got and (got <= want * 1.12 or core + " " + o in KNOWN)
            if ok:
                break
        if not ok:
            bad += 1
            print("FAIL %s %s: %.2f, the model says %.2f" % (core, o, got, want), flush=True)
    print("%s core: %d paths, %d wrong" % (core, len(OPS), bad - was), flush=True)
print("test_floor_chains: %d paths on 2 cores, %d wrong" % (len(OPS), bad))
sys.exit(bad > 0)
P
