#!/bin/sh
# mc floor against random code: no loop may run faster than its floor. Measured below it, the model is wrong and tells you to stop too soon.
# SEED=n BLOCKS=n tests/test_floor_random.sh: other blocks. Slower than the floor is normal (the schedule), the share within 15% is printed.
here=$(cd "$(dirname "$0")/.." && pwd)
case "$(sysctl -n machdep.cpu.brand_string 2>/dev/null)" in *"Apple M4"*) ;; *) echo "SKIP needs an Apple M4: the model is measured there"; exit 0;; esac
exec python3 -B - "$here/scripts/mc" <<'P'
import json, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
mc, seed, N = sys.argv[1], int(os.environ.get("SEED", 1)), int(os.environ.get("BLOCKS", 60))
R = random.Random(seed)
X=lambda:"x%d"%R.randrange(2,10); V=lambda:"v%d"%R.randrange(0,16); D=lambda:"d%d"%R.randrange(0,16)
W=lambda:"w%d"%R.randrange(2,10)
I=[("alu",lambda:"%s %s, %s, %s"%(R.choice(["add","sub","eor","and","orr","bic"]),X(),X(),X())),
("imm",lambda:"add %s, %s, #%d"%(X(),X(),R.randrange(1,99))),
("shf",lambda:"add %s, %s, %s, lsr #7"%(X(),X(),X())),
("sh",lambda:"%s %s, %s, %s"%(R.choice(["lsl","lsr","ror"]),X(),X(),X())),
("bf",lambda:"ubfx %s, %s, #3, #9"%(X(),X())),
("mul",lambda:"mul %s, %s, %s"%(X(),X(),X())),("madd",lambda:"madd %s, %s, %s, %s"%(X(),X(),X(),X())),
("umulh",lambda:"umulh %s, %s, %s"%(X(),X(),X())),
("cmp",lambda:"cmp %s, %s"%(X(),X())),("csel",lambda:"csel %s, %s, %s, lo"%(X(),X(),X())),("adds",lambda:"adds %s, %s, %s"%(X(),X(),X())),
("clz",lambda:"clz %s, %s"%(X(),X())),("rbit",lambda:"rbit %s, %s"%(X(),X())),("crc",lambda:"crc32cx %s, %s, %s"%(W(),W(),X())),
("ld",lambda:"ldr %s, [x21, #%d]"%(X(),8*R.randrange(64))),("ldq",lambda:"ldr q%d, [x21, #%d]"%(R.randrange(16),16*R.randrange(64))),
("ldp",lambda:"ldp q%d, q%d, [x21, #%d]"%(*R.sample(range(16),2),32*R.randrange(16))),
("st",lambda:"str %s, [x21, #%d]"%(X(),1024+8*R.randrange(64))),("stq",lambda:"str q%d, [x21, #%d]"%(R.randrange(16),1536+16*R.randrange(32))),
("vadd",lambda:"add %s.4s, %s.4s, %s.4s"%(V(),V(),V())),("veor",lambda:"eor %s.16b, %s.16b, %s.16b"%(V(),V(),V())),
("eor3",lambda:"eor3 %s.16b, %s.16b, %s.16b, %s.16b"%(V(),V(),V(),V())),
("cnt",lambda:"cnt %s.16b, %s.16b"%(V(),V())),("addv",lambda:"addv s%d, %s.4s"%(R.randrange(16),V())),("uaddlv",lambda:"uaddlv h%d, %s.16b"%(R.randrange(16),V())),
("udot",lambda:"udot %s.4s, %s.16b, %s.16b"%(V(),V(),V())),("vmul",lambda:"mul %s.4s, %s.4s, %s.4s"%(V(),V(),V())),
("tbl",lambda:"tbl %s.16b, {%s.16b}, %s.16b"%(V(),V(),V())),("ushr",lambda:"ushr %s.4s, %s.4s, #5"%(V(),V())),("zip",lambda:"zip1 %s.16b, %s.16b, %s.16b"%(V(),V(),V())),
("fadd",lambda:"fadd %s, %s, %s"%(D(),D(),D())),("fmul",lambda:"fmul %s, %s, %s"%(D(),D(),D())),("fma",lambda:"fmla %s.4s, %s.4s, %s.4s"%(V(),V(),V())),
("cmeq",lambda:"cmeq %s.16b, %s.16b, %s.16b"%(V(),V(),V())),("umov",lambda:"umov %s, %s.b[3]"%(W(),V())),("fmovx",lambda:"fmov %s, %s"%(X(),D())),
("dup",lambda:"dup %s.16b, %s"%(V(),W())),("sshl",lambda:"sshl %s.4s, %s.4s, %s.4s"%(V(),V(),V())),("pmull",lambda:"pmull %s.1q, %s.1d, %s.1d"%(V(),V(),V())),
("aes",lambda:"aese %s.16b, %s.16b"%(V(),V())),("sadd",lambda:"uadalp %s.4s, %s.8h"%(V(),V()))]
# the rest as templates: {X} {W} = x2..x9, {V} = v0..v15 by number, {N} = 1..15, {L} {S} = load and store offsets that do not meet
def fill(t):
    for k, f in (("{X}", X), ("{W}", W), ("{V}", lambda: str(R.randrange(16))), ("{N}", lambda: str(R.randrange(1, 16))),
                 ("{L}", lambda: str(16 * R.randrange(31))), ("{S}", lambda: str(512 + 16 * R.randrange(16)))):
        while k in t: t = t.replace(k, f(), 1)
    return t
I += [(t.split()[0], lambda t=t: fill(t)) for t in """bfi {X}, {X}, #{N}, #7|extr {X}, {X}, {X}, #{N}|ror {X}, {X}, #{N}|csinc {X}, {X}, {X}, ne|cset {X}, hi|ccmp {X}, {X}, #0, eq|adc {X}, {X}, {X}
tst {X}, {X}|subs {X}, {X}, #{N}|udiv {X}, {X}, {X}|smull {X}, {W}, {W}|msub {X}, {X}, {X}, {X}|movk {X}, #77, lsl #16|sxtw {X}, {W}|rev {X}, {X}|mvn {X}, {X}|eor {X}, {X}, {X}, ror #9|add {X}, {X}, {W}, uxtb
mov {X}, {X}|mov {W}, {W}|mov {X}, #{N}|ldrb {W}, [x21, #{L}]|ldp {X}, x10, [x21, #{L}]|ldr d{V}, [x21, #{L}]|stp {X}, {X}, [x22, #{L}]|stp q{V}, q{V}, [x22, #{L}]|strb {W}, [x22, #{L}]|ld1 {v{V}.16b}, [x21]
ld1r {v{V}.4s}, [x21]|ld1 {v{V}.s}[1], [x21]|st1 {v{V}.16b}, [x22]|ld2 {v16.16b, v17.16b}, [x21]|st2 {v0.16b, v1.16b}, [x22]|fcmp d{V}, d{V}|fcsel d{V}, d{V}, d{V}, mi|scvtf d{V}, {X}|fcvtzs {X}, d{V}|ins v{V}.d[1], {X}
fmov d{V}, {X}|smov {X}, v{V}.h[2]|ext v{V}.16b, v{V}.16b, v{V}.16b, #5|bsl v{V}.16b, v{V}.16b, v{V}.16b|shrn v{V}.8b, v{V}.8h, #4|uqadd v{V}.16b, v{V}.16b, v{V}.16b|xtn v{V}.8b, v{V}.8h|uxtl v{V}.8h, v{V}.8b
smlal v{V}.4s, v{V}.4h, v{V}.4h|smull v{V}.4s, v{V}.4h, v{V}.4h|sqrdmulh v{V}.8h, v{V}.8h, v{V}.8h|uabdl v{V}.8h, v{V}.8b, v{V}.8b|uabal v{V}.8h, v{V}.8b, v{V}.8b|addp v{V}.4s, v{V}.4s, v{V}.4s|umaxv b{V}, v{V}.16b
dup v{V}.4s, v{V}.s[2]|mov v{V}.s[1], v{V}.s[3]|movi v{V}.16b, #7|movi v{V}.2d, #0|mov v{V}.16b, v{V}.16b|fmla v{V}.4s, v{V}.4s, v{V}.s[1]|fmadd d{V}, d{V}, d{V}, d{V}|fadd v{V}.2d, v{V}.2d, v{V}.2d|faddp v{V}.4s, v{V}.4s, v{V}.4s
fmax v{V}.4s, v{V}.4s, v{V}.4s|fdiv d{V}, d{V}, d{V}|fdiv v{V}.4s, v{V}.4s, v{V}.4s|fsqrt s{V}, s{V}|frecpe v{V}.4s, v{V}.4s|frecps v{V}.4s, v{V}.4s, v{V}.4s|fcvtzs v{V}.4s, v{V}.4s|scvtf v{V}.4s, v{V}.4s|frintn d{V}, d{V}
tbl v{V}.16b, {v16.16b, v17.16b}, v{V}.16b|tbl v{V}.16b, {v16.16b-v18.16b}, v{V}.16b|tbx v{V}.16b, {v16.16b}, v{V}.16b|cmhi v{V}.4s, v{V}.4s, v{V}.4s|abs v{V}.8h, v{V}.8h|rev64 v{V}.16b, v{V}.16b|srshr v{V}.4s, v{V}.4s, #3
sli v{V}.4s, v{V}.4s, #5|usra v{V}.4s, v{V}.4s, #5|sha256h q{V}, q{V}, v{V}.4s|sha256su0 v{V}.4s, v{V}.4s|bcax v{V}.16b, v{V}.16b, v{V}.16b, v{V}.16b|xar v{V}.2d, v{V}.2d, v{V}.2d, #9|smmla v{V}.4s, v{V}.16b, v{V}.16b|fcvtl v{V}.2d, v{V}.2s|fcvtn v{V}.2s, v{V}.2d
aesmc v{V}.16b, v{V}.16b|sqxtn v{V}.4h, v{V}.4s|mul v{V}.8h, v{V}.8h, v{V}.h[1]|umull2 v{V}.8h, v{V}.16b, v{V}.16b|shl d{V}, d{V}, #3""".replace("\n", "|").split("|")]

def block():
    kinds = R.sample(I, R.randrange(1, 5))
    return [R.choice(kinds)[1]() for _ in range(R.randrange(6, 28))]

def run(job):
    core, b = job
    with tempfile.NamedTemporaryFile("w", suffix=".s") as f:
        f.write(".text\n_f:\nLtop:\n" + "\n".join(b) + "\nsubs x25, x25, #1\nb.ne Ltop\nret\n")
        f.flush()
        l = json.loads(subprocess.run([mc, "floor", f.name, "--chip", "m4" if core == "P" else "m4-e", "--json"], capture_output=True, text=True).stdout)["loops"][0]
    asm = ";".join(["mov x25, #500", "7:"] + b + ["subs x25, x25, #1", "b.ne 7b"] + ["nop"] * 118)      # the nops keep the harness from unrolling it
    got = []
    for _ in range(4):
        r = subprocess.run([mc, "insn", "--raw", asm, "--rounds", "30", "--json"] + ["--ecore"] * (core == "E"), capture_output=True, text=True)
        j = json.loads(r.stdout) if r.stdout.startswith("{") else {}
        if j.get("cycles_per_block") and j.get("unit", 9) < 1.01:
            got.append((j["cycles_per_block"] - (12 if core == "P" else 24)) / 500)
            if len(got) == 2:
                break
    return (min(got) / l["floor"], l["floor"], min(got), l["bottleneck"], b) if got else None

bad = 0
for core in "PE":
    jobs = [(core, block()) for _ in range(N)]
    with ThreadPoolExecutor(4) as ex:
        rows = sorted((r for r in ex.map(run, jobs) if r), key=lambda r: r[0])
    for r in rows:
        if r[0] < .95:
            bad += 1
            print("FAIL %s: floor %.2f (%s), runs at %.2f: %s" % (core, r[1], r[3], r[2], "; ".join(r[4])))
    if len(rows) < N * .8:
        bad += 1
        print("FAIL %s: only %d of %d blocks measured" % (core, len(rows), N))
    if rows:
        print("%s core, %d random loops: least %.2f of the floor, %d%% within 15%%, worst %.2f" % (core, len(rows), rows[0][0], 100 * sum(r[0] <= 1.15 for r in rows) // len(rows), rows[-1][0]))
print("test_floor_random: %d below the floor" % bad)
sys.exit(bad > 0)
P
