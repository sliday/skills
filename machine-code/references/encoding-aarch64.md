# AArch64 words by hand

Read this when you write AArch64 instruction words yourself (an `mc words` listing, a JIT, a patch, a size-coded binary) or must read a word without a disassembler.

FP and NEON arithmetic is in `encoding-aarch64-simd.md`. `tests/test_c.sh` checks every word, field split, opcode list, alias, drill and the number tables in the prose of both files against clang's assembler. Not covered: SVE and SME data instructions (use `mc enc`), v8.3 pointer-auth loads, half-precision arithmetic.

## Method

1. Pick the class. Take its base word (all fixed bits, every field zero).
2. `word = base + sum(value << lsb)`. A field `imm12[21:10]` has lsb 10 and width 12. Mask negatives: `value & ((1<<width)-1)`.
3. Write 8 hex digits. In memory the word is little-endian: `d65f03c0` is bytes `c0 03 5f d6`.
4. Run `mc words`. Your intent text is the check on your arithmetic, so write the intent first and the hex second.

Register shortcuts in hex: Rd is bits 4:0, Rn is 9:5, so `Rn<<5 | Rd` = `Rn*0x20 + Rd` (x1,x0 -> `020`; x2,x1 -> `041`). Rm<<16 is two clean hex digits (x7 -> `07 0000`). imm12<<10 = `imm*0x400`.

Notation in the blocks:
- `@ name BASE field[hi:lo] ...` is a layout.
- `WORD ; asm ; field=value ...` is a full example of the layout above it. Fields left out are 0.
- `~ asm with {op} ; fixed fields ; f1.f2: name=v1.v2 ...` is an opcode list: put the values in those fields. `0x` marks hex, the rest is decimal.

## Fields that repeat

- `sf`: 1 = X (64-bit), 0 = W (32-bit, upper half of Xd is zeroed). Bit 31, so X forms start with hex digit 8 or higher. Bitfield and logical immediate also need `N` right.
- `shift`: lsl=0 lsr=1 asr=2 ror=3 (ror only in logical). `hw`: shift/16.
- `option`: uxtb=0 uxth=1 uxtw=2 uxtx=3 sxtb=4 sxth=5 sxtw=6 sxtx=7. `lsl` (or no extend) is 3, but 2 in a W add/sub with wsp. Register-offset loads and stores take only 2, 3, 6, 7.
- `cond`: eq=0 ne=1 hs/cs=2 lo/cc=3 mi=4 pl=5 vs=6 vc=7 hi=8 ls=9 ge=10 lt=11 gt=12 le=13 al=14. Invert = flip bit 0 (not for al: 15 also means always).
- Load/store `size`: b=0 h=1 w/s=2 x/d=3 (q uses size=0 with opc bit 1 set). Scale = `1<<size`, q = 16.
- NEON `size`: .b=0 .h=1 .s=2 .d=3. `Q`: 1 = 128-bit. FP vector: size = `a:sz`, sz 0 = .s, 1 = .d, `a` is part of the opcode.
- Scalar FP `ftype`: s=0 d=1 h=3.
- Register 31 is SP or ZR depending on the class and the slot. See the table under Drills.

## Integer, immediate
```enc
@ addsub-imm 11000000 sf[31] op[30] S[29] sh[22] imm12[21:10] Rn[9:5] Rd[4:0]
91003c41 ; add x1, x2, #15 ; sf=1 imm12=15 Rn=2 Rd=1 | d10083ff ; sub sp, sp, #32 ; sf=1 op=1 imm12=32 Rn=31 Rd=31
71400483 ; subs w3, w4, #1, lsl #12 ; op=1 S=1 sh=1 imm12=1 Rn=4 Rd=3
~ {op} x1, x2, #15 ; sf=1 imm12=15 Rn=2 Rd=1 ; op.S: add=0.0 adds=0.1 sub=1.0 subs=1.1
@ logical-imm 12000000 sf[31] opc[30:29] N[22] immr[21:16] imms[15:10] Rn[9:5] Rd[4:0]
92401ca3 ; and x3, x5, #0xff ; sf=1 N=1 imms=7 Rn=5 Rd=3 | 32181ca3 ; orr w3, w5, #0xff00 ; opc=1 immr=24 imms=7 Rn=5 Rd=3
~ {op} x3, x5, #0xff ; sf=1 N=1 imms=7 Rn=5 Rd=3 ; opc: and=0 orr=1 eor=2 ands=3
@ movewide 12800000 sf[31] opc[30:29] hw[22:21] imm16[20:5] Rd[4:0]
d2800540 ; movz x0, #42 ; sf=1 opc=2 imm16=42 | f2b7dde9 ; movk x9, #0xbeef, lsl #16 ; sf=1 opc=3 hw=1 imm16=0xbeef Rd=9
~ {op} x9, #7 ; sf=1 imm16=7 Rd=9 ; opc: movn=0 movz=2 movk=3
@ bitfield 13000000 sf[31] opc[30:29] N[22] immr[21:16] imms[15:10] Rn[9:5] Rd[4:0]
d37df020 ; lsl x0, x1, #3 ; sf=1 opc=2 N=1 immr=61 imms=60 Rn=1 | 53082ca3 ; ubfx w3, w5, #8, #4 ; opc=2 immr=8 imms=11 Rn=5 Rd=3
b3780ca3 ; bfi x3, x5, #8, #4 ; sf=1 opc=1 N=1 immr=56 imms=3 Rn=5 Rd=3
~ {op} x3, x5, #7, #9 ; sf=1 N=1 immr=7 imms=9 Rn=5 Rd=3 ; opc: sbfm=0 bfm=1 ubfm=2
@ extr 13800000 sf[31] N[22] Rm[20:16] imms[15:10] Rn[9:5] Rd[4:0]
93c720a3 ; extr x3, x5, x7, #8 ; sf=1 N=1 Rm=7 imms=8 Rn=5 Rd=3
@ adr 10000000 op[31] immlo[30:29] immhi[23:5] Rd[4:0]
500000a3 ; adr x3, .+22 ; immlo=2 immhi=5 Rd=3 | b0000023 ; adrp x3, .+20480 ; op=1 immlo=1 immhi=1 Rd=3
```

Bitfield aliases, regsize R = 64 or 32, N = sf:
`lsl #s`: ubfm immr=(R-s)%R imms=R-1-s. `lsr/asr #s`: ubfm/sbfm immr=s imms=R-1. `ubfx/sbfx/bfxil #lsb,#w`: immr=lsb imms=lsb+w-1. `ubfiz/sbfiz/bfi #lsb,#w`: immr=(R-lsb)%R imms=w-1.

### Logical immediate: N:immr:imms

Encodable = one rotated run of ones, 1 to e-1 long, in an element of e = 2,4,8,16,32,64 bits, replicated across the register. 0 and all-ones never encode. e=64 needs sf=1.

Recipe: e = smallest period. k = ones in one element. r = right-rotation that turns the low run `(1<<k)-1` into your element. Then:

| e | N | imms |
|---|---|---|
| 64 | 1 | k-1 |
| 32 | 0 | k-1 |
| 16 | 0 | 0x20 + k-1 |
| 8 | 0 | 0x30 + k-1 |
| 4 | 0 | 0x38 + k-1 |
| 2 | 0 | 0x3c |

immr = r. If the run starts at bit p inside the element (no wrap), r = (e-p)%e. If it wraps, count the ones at the top of the element: r = that count.

```python
def bitmask(v, reg=64):            # -> (N, immr, imms) or None
    v &= (1 << reg) - 1
    if v == 0 or v == (1 << reg) - 1: return None
    e = reg
    while e > 2 and v & ((1 << e//2) - 1) == (v >> e//2) & ((1 << e//2) - 1): e //= 2
    v &= (1 << e) - 1
    k = bin(v).count("1"); run = (1 << k) - 1
    for r in range(e):
        if ((run >> r) | (run << (e - r))) & ((1 << e) - 1) == v:
            return (1 if e == 64 else 0, r, (0x3f & ~(2*e - 1)) | (k - 1))
    return None
```

```enc
@ logical-imm 12000000 sf[31] opc[30:29] N[22] immr[21:16] imms[15:10] Rn[9:5] Rd[4:0]
9200f020 ; and x0, x1, #0x5555555555555555 ; sf=1 imms=0x3c Rn=1 | 927cec20 ; and x0, x1, #0xfffffffffffffff0 ; sf=1 N=1 immr=60 imms=59 Rn=1
92009c20 ; and x0, x1, #0x00ff00ff00ff00ff ; sf=1 imms=0x27 Rn=1 | 9201c020 ; and x0, x1, #0x8080808080808080 ; sf=1 immr=1 imms=0x30 Rn=1
92410420 ; and x0, x1, #0x8000000000000001 ; sf=1 N=1 immr=1 imms=1 Rn=1 | 12007820 ; and w0, w1, #0x7fffffff ; imms=30 Rn=1
```

Constants, cheapest first: `movz`/`movn` one halfword; `orr xd, xzr, #bitmask`; movz+movk per extra nonzero halfword; literal pool. Start from `movn` when more halfwords are ffff than 0.

## Integer, register
```enc
@ addsub-shifted 0b000000 sf[31] op[30] S[29] shift[23:22] Rm[20:16] imm6[15:10] Rn[9:5] Rd[4:0]
8b0708a3 ; add x3, x5, x7, lsl #2 ; sf=1 Rm=7 imm6=2 Rn=5 Rd=3 | 6b4710a3 ; subs w3, w5, w7, lsr #4 ; op=1 S=1 shift=1 Rm=7 imm6=4 Rn=5 Rd=3
@ addsub-ext 0b200000 sf[31] op[30] S[29] Rm[20:16] option[15:13] imm3[12:10] Rn[9:5] Rd[4:0]
8b2748a3 ; add x3, x5, w7, uxtw #2 ; sf=1 Rm=7 option=2 imm3=2 Rn=5 Rd=3 | cb2763ff ; sub sp, sp, x7 ; sf=1 op=1 Rm=7 option=3 Rn=31 Rd=31
eb27c0bf ; cmp x5, w7, sxtw ; sf=1 op=1 S=1 Rm=7 option=6 Rn=5 Rd=31 | 0b2143e0 ; add w0, wsp, w1 ; Rm=1 option=2 Rn=31
@ adc-sbc 1a000000 sf[31] op[30] S[29] Rm[20:16] Rn[9:5] Rd[4:0]
~ {op} x3, x5, x7 ; sf=1 Rm=7 Rn=5 Rd=3 ; op.S: adc=0.0 adcs=0.1 sbc=1.0 sbcs=1.1
@ logical-shifted 0a000000 sf[31] opc[30:29] shift[23:22] N[21] Rm[20:16] imm6[15:10] Rn[9:5] Rd[4:0]
aa0703e3 ; orr x3, xzr, x7 ; sf=1 opc=1 Rm=7 Rn=31 Rd=3 | 4ac734a3 ; eor w3, w5, w7, ror #13 ; opc=2 shift=3 Rm=7 imm6=13 Rn=5 Rd=3
~ {op} x3, x5, x7 ; sf=1 Rm=7 Rn=5 Rd=3 ; opc.N: and=0.0 bic=0.1 orr=1.0 orn=1.1 eor=2.0 eon=2.1 ands=3.0 bics=3.1
@ madd 1b000000 sf[31] op31[23:21] Rm[20:16] o0[15] Ra[14:10] Rn[9:5] Rd[4:0]
9b0724a3 ; madd x3, x5, x7, x9 ; sf=1 Rm=7 Ra=9 Rn=5 Rd=3 | 1b077ca3 ; mul w3, w5, w7 ; Rm=7 Ra=31 Rn=5 Rd=3
~ {op} x3, x5, x7, x9 ; sf=1 Rm=7 Ra=9 Rn=5 Rd=3 ; op31.o0: madd=0.0 msub=0.1
~ {op} x3, w5, w7, x9 ; sf=1 Rm=7 Ra=9 Rn=5 Rd=3 ; op31.o0: smaddl=1.0 smsubl=1.1 umaddl=5.0 umsubl=5.1
~ {op} x3, x5, x7 ; sf=1 Rm=7 Ra=31 Rn=5 Rd=3 ; op31: smulh=2 umulh=6
@ two-source 1ac00000 sf[31] Rm[20:16] opcode[15:10] Rn[9:5] Rd[4:0]
9ac708a3 ; udiv x3, x5, x7 ; sf=1 Rm=7 opcode=2 Rn=5 Rd=3
~ {op} x3, x5, x7 ; sf=1 Rm=7 Rn=5 Rd=3 ; opcode: udiv=2 sdiv=3 lsl=8 lsr=9 asr=10 ror=11
~ {op} w3, w5, x7 ; sf=1 Rm=7 Rn=5 Rd=3 ; opcode: crc32x=19 crc32cx=23
@ one-source 5ac00000 sf[31] opcode[15:10] Rn[9:5] Rd[4:0]
dac010a3 ; clz x3, x5 ; sf=1 opcode=4 Rn=5 Rd=3
~ {op} x3, x5 ; sf=1 Rn=5 Rd=3 ; opcode: rbit=0 rev16=1 rev32=2 rev=3 clz=4 cls=5
~ {op} w3, w5 ; Rn=5 Rd=3 ; opcode: rbit=0 rev16=1 rev=2 clz=4 cls=5
@ csel 1a800000 sf[31] op[30] Rm[20:16] cond[15:12] o2[10] Rn[9:5] Rd[4:0]
9a87b0a3 ; csel x3, x5, x7, lt ; sf=1 Rm=7 cond=11 Rn=5 Rd=3 | 9a9f17e0 ; cset x0, eq ; sf=1 Rm=31 cond=1 o2=1 Rn=31
~ {op} x3, x5, x7, ge ; sf=1 Rm=7 cond=10 Rn=5 Rd=3 ; op.o2: csel=0.0 csinc=0.1 csinv=1.0 csneg=1.1
~ csel x3, x5, x7, {op} ; sf=1 Rm=7 Rn=5 Rd=3 ; cond: eq=0 ne=1 hs=2 lo=3 mi=4 pl=5 vs=6 vc=7 hi=8 ls=9 ge=10 lt=11 gt=12 le=13 al=14
@ ccmp-reg 3a400000 sf[31] op[30] Rm[20:16] cond[15:12] Rn[9:5] nzcv[3:0]
fa4710a4 ; ccmp x5, x7, #4, ne ; sf=1 op=1 Rm=7 cond=1 Rn=5 nzcv=4
@ ccmp-imm 3a400800 sf[31] op[30] imm5[20:16] cond[15:12] Rn[9:5] nzcv[3:0]
7a4a28a0 ; ccmp w5, #10, #0, hs ; op=1 imm5=10 cond=2 Rn=5 | ba4108a8 ; ccmn x5, #1, #8, eq ; sf=1 imm5=1 Rn=5 nzcv=8
```

`ccmp a, b, #nzcv, cond`: if cond holds, flags = compare(a, b), else flags = the literal. N=8 Z=4 C=2 V=1. `A && B`: cond = A, nzcv makes the final test false. `A || B`: cond = NOT A, nzcv makes it true. Example, x5==1 || x7==2: `cmp x5, #1`, `ccmp x7, #2, #4, ne`, `b.eq`. With `eq` there it is true whenever x5 != 1.

## Branches and system

Offsets count from the branch itself (not the next instruction) and are stored in words: `imm = (target - here) / 4`.

```enc
@ b 14000000 op[31] imm26[25:0]
14000002 ; b .+8 ; imm26=2 | 97fffffc ; bl .-16 ; op=1 imm26=-4
@ b.cond 54000000 imm19[23:5] cond[3:0]
54ffffa1 ; b.ne .-12 ; imm19=-3 cond=1
@ cbz 34000000 sf[31] op[24] imm19[23:5] Rt[4:0]
b40000a1 ; cbz x1, .+20 ; sf=1 imm19=5 Rt=1 | 35ffffe9 ; cbnz w9, .-4 ; op=1 imm19=-1 Rt=9
@ tbz 36000000 b5[31] op[24] b40[23:19] imm14[18:5] Rt[4:0]
b6080043 ; tbz x3, #33, .+8 ; b5=1 b40=1 imm14=2 Rt=3 | 373fffc3 ; tbnz w3, #7, .-8 ; op=1 b40=7 imm14=-2 Rt=3
@ br d61f0000 opc[22:21] Rn[9:5]
d65f03c0 ; ret ; opc=2 Rn=30
~ {op} x9 ; Rn=9 ; opc: br=0 blr=1 ret=2
@ exception d4000000 opc[23:21] imm16[20:5] LL[1:0]
d4001001 ; svc #0x80 ; imm16=0x80 LL=1 | d4200020 ; brk #1 ; opc=1 imm16=1
@ hint d503201f imm7[11:5]
~ {op} ; ; imm7: nop=0 yield=1 wfe=2 wfi=3 paciasp=25 autiasp=29
d503245f ; bti c ; imm7=34
@ barrier d503301f CRm[11:8] op2[7:5]
d5033bbf ; dmb ish ; CRm=11 op2=5 | d5033fdf ; isb ; CRm=15 op2=6
~ {op} sy ; CRm=15 ; op2: dsb=4 dmb=5 isb=6
@ mrs d5100000 L[21] o0[19] op1[18:16] CRn[15:12] CRm[11:8] op2[7:5] Rt[4:0]
d53be043 ; mrs x3, cntvct_el0 ; L=1 o0=1 op1=3 CRn=14 op2=2 Rt=3 | d51b4203 ; msr nzcv, x3 ; o0=1 op1=3 CRn=4 CRm=2 Rt=3
```

Reach: imm26 (b, bl) +-128 MB. imm19 (b.cond, cbz, ldr literal) +-1 MB. imm14 (tbz) +-32 KB. adr +-1 MB (bytes). adrp +-4 GB (4096-byte pages).

Hex check for imm19: the field starts at bit 5, so one word forward adds 0x20. `-1` word is `ffffe0` in the low 24 bits. Going backward by n words, `b` ends in `0x4000000 - n`.

adrp works in 4 KB pages on every OS, 16 KB-page Macs included. It clears the low 12 bits of PC first, so use addresses, not a byte offset:

```python
def adrp(pc, target, rd):          # then add/ldr takes target & 0xfff
    d = (target >> 12) - (pc >> 12); assert -1 << 20 <= d < 1 << 20, "out of reach"
    return 0x90000000 | (d & 3) << 29 | (d >> 2 & 0x7ffff) << 5 | rd
```

Example: pc `0x100003f9c`, target `0x100008010`. Pages `0x100003` and `0x100008`, d=5, immlo=1, immhi=1, word `b0000020` for x0. Then add the low part: `add x0, x0, #0x10`, or `ldr x1, [x0, #0x10]` whose imm12 is 0x10/8 = 2. The low part must be a multiple of the access size for a scaled load.

## Load and store
```enc
@ ldst-uimm 39000000 size[31:30] V[26] opc[23:22] imm12[21:10] Rn[9:5] Rt[4:0]
f9400420 ; ldr x0, [x1, #8] ; size=3 opc=1 imm12=1 Rn=1 | b9000fe3 ; str w3, [sp, #12] ; size=2 imm12=3 Rn=31 Rt=3
3dc008a3 ; ldr q3, [x5, #32] ; V=1 opc=3 imm12=2 Rn=5 Rt=3
~ {op} w3, [x5] ; Rn=5 Rt=3 ; size.opc: strb=0.0 ldrb=0.1 ldrsb=0.3 strh=1.0 ldrh=1.1 ldrsh=1.3 str=2.0 ldr=2.1
~ {op} x3, [x5] ; Rn=5 Rt=3 ; size.opc: ldrsb=0.2 ldrsh=1.2 ldrsw=2.2 str=3.0 ldr=3.1
~ ldr {op}3, [x5] ; V=1 Rn=5 Rt=3 ; size.opc: b=0.1 h=1.1 s=2.1 d=3.1 q=0.3
~ str {op}3, [x5] ; V=1 Rn=5 Rt=3 ; size.opc: b=0.0 h=1.0 s=2.0 d=3.0 q=0.2
@ ldst-imm9 38000000 size[31:30] V[26] opc[23:22] imm9[20:12] mode[11:10] Rn[9:5] Rt[4:0]
f84084a3 ; ldr x3, [x5], #8 ; size=3 opc=1 imm9=8 mode=1 Rn=5 Rt=3 | f81f0ffe ; str x30, [sp, #-16]! ; size=3 imm9=-16 mode=3 Rn=31 Rt=30
f85f80a3 ; ldur x3, [x5, #-8] ; size=3 opc=1 imm9=-8 Rn=5 Rt=3 | 3cc104a3 ; ldr q3, [x5], #16 ; V=1 opc=3 imm9=16 mode=1 Rn=5 Rt=3
@ ldst-reg 38200800 size[31:30] V[26] opc[23:22] Rm[20:16] option[15:13] S[12] Rn[9:5] Rt[4:0]
f86778a3 ; ldr x3, [x5, x7, lsl #3] ; size=3 opc=1 Rm=7 option=3 S=1 Rn=5 Rt=3 | 386768a3 ; ldrb w3, [x5, x7] ; opc=1 Rm=7 option=3 Rn=5 Rt=3
fc27d8a3 ; str d3, [x5, w7, sxtw #3] ; size=3 V=1 Rm=7 option=6 S=1 Rn=5 Rt=3
@ ldr-literal 18000000 opc[31:30] V[26] imm19[23:5] Rt[4:0]
58000083 ; ldr x3, .+16 ; opc=1 imm19=4 Rt=3 | 9c000103 ; ldr q3, .+32 ; opc=2 V=1 imm19=8 Rt=3
@ ldp-stp 28000000 opc[31:30] V[26] mode[24:23] L[22] imm7[21:15] Rt2[14:10] Rn[9:5] Rt[4:0]
a9bf7bfd ; stp x29, x30, [sp, #-16]! ; opc=2 mode=3 imm7=-2 Rt2=30 Rn=31 Rt=29 | a8c17bfd ; ldp x29, x30, [sp], #16 ; opc=2 mode=1 L=1 imm7=2 Rt2=30 Rn=31 Rt=29
294110a3 ; ldp w3, w4, [x5, #8] ; mode=2 L=1 imm7=2 Rt2=4 Rn=5 Rt=3 | ad0110a3 ; stp q3, q4, [x5, #32] ; opc=2 V=1 mode=2 imm7=2 Rt2=4 Rn=5 Rt=3
6d4127e8 ; ldp d8, d9, [sp, #16] ; opc=1 V=1 mode=2 L=1 imm7=2 Rt2=9 Rn=31 Rt=8
@ exclusive 08007c00 size[31:30] L[22] Rs[20:16] o0[15] Rn[9:5] Rt[4:0]
c85ffca3 ; ldaxr x3, [x5] ; size=3 L=1 Rs=31 o0=1 Rn=5 Rt=3 | c8097ca3 ; stxr w9, x3, [x5] ; size=3 Rs=9 Rn=5 Rt=3
@ acqrel 089ffc00 size[31:30] L[22] Rn[9:5] Rt[4:0]
c8dffca3 ; ldar x3, [x5] ; size=3 L=1 Rn=5 Rt=3 | 889ffca3 ; stlr w3, [x5] ; size=2 Rn=5 Rt=3
@ lse 38200000 size[31:30] A[23] R[22] Rs[20:16] o3[15] opc[14:12] Rn[9:5] Rt[4:0]
f8e900a3 ; ldaddal x9, x3, [x5] ; size=3 A=1 R=1 Rs=9 Rn=5 Rt=3
~ {op} x9, x3, [x5] ; size=3 Rs=9 Rn=5 Rt=3 ; o3.opc: ldadd=0.0 ldclr=0.1 ldeor=0.2 ldset=0.3 ldsmax=0.4 ldsmin=0.5 ldumax=0.6 ldumin=0.7 swp=1.0
@ cas 08a07c00 size[31:30] L[22] Rs[20:16] o0[15] Rn[9:5] Rt[4:0]
c8e9fca3 ; casal x9, x3, [x5] ; size=3 L=1 Rs=9 o0=1 Rn=5 Rt=3
```

Which immediate is scaled: imm12 (unsigned offset) and imm7 (pairs) are divided by the access size. imm9 (post, pre, ldur) is raw signed bytes, -256..255. imm7 spans -64..63 units: x pair -512..504, q pair -1024..1008. imm9 mode: ldur/stur=0 post=1 pre=3. Pair mode: post=1 offset=2 pre=3. Pair opc: w=0 x=2, s=0 d=1 q=2.

## Whole words worth knowing
```words
d65f03c0 ; ret | d503201f ; nop | aa0103e0 ; mov x0, x1 | 2a0103e0 ; mov w0, w1 | 910003fd ; mov x29, sp
d2800000 ; mov x0, #0 | 92800000 ; mov x0, #-1 | a9bf7bfd ; stp x29, x30, [sp, #-16]!
a8c17bfd ; ldp x29, x30, [sp], #16 | f100001f ; cmp x0, #0 | eb01001f ; cmp x0, x1 | 9a9f17e0 ; cset x0, eq
8b010000 ; add x0, x0, x1 | 4ea11c20 ; mov v0.16b, v1.16b | 9e660000 ; fmov x0, d0 | 9e670000 ; fmov d0, x0
d4001001 ; svc #0x80 | d4000001 ; svc #0 | d503477f ; smstart | d503467f ; smstop
```

## Aliases

The right side is what you encode. Each pair assembles to the same word.

```alias
mov x3, x7 = orr x3, xzr, x7 | mov x3, sp = add x3, sp, #0 | mov w3, #-2 = movn w3, #1
mov x3, #0xff00ff00ff00ff = orr x3, xzr, #0xff00ff00ff00ff | mvn x3, x7 = orn x3, xzr, x7 | neg x3, x7 = sub x3, xzr, x7
cmp x5, x7 = subs xzr, x5, x7 | cmp x5, #9 = subs xzr, x5, #9 | cmn x5, #9 = adds xzr, x5, #9
tst x5, #0xff = ands xzr, x5, #0xff | mul x3, x5, x7 = madd x3, x5, x7, xzr | mneg x3, x5, x7 = msub x3, x5, x7, xzr
umull x3, w5, w7 = umaddl x3, w5, w7, xzr | lsl x3, x5, x7 = lslv x3, x5, x7 | lsl w3, w5, #5 = ubfm w3, w5, #27, #26
lsr x3, x5, #5 = ubfm x3, x5, #5, #63 | asr x3, x5, #5 = sbfm x3, x5, #5, #63 | ror x3, x5, #5 = extr x3, x5, x5, #5
sxtw x3, w5 = sbfm x3, x5, #0, #31 | uxtb w3, w5 = ubfm w3, w5, #0, #7 | cset w3, lt = csinc w3, wzr, wzr, ge
csetm x3, lt = csinv x3, xzr, xzr, ge | cinc x3, x5, lt = csinc x3, x5, x5, ge | cneg x3, x5, lt = csneg x3, x5, x5, ge
mov v3.16b, v5.16b = orr v3.16b, v5.16b, v5.16b | mov w3, v5.s[1] = umov w3, v5.s[1]
sxtl v3.8h, v5.8b = sshll v3.8h, v5.8b, #0 | stadd x9, [x5] = ldadd x9, xzr, [x5]
```

## Drills: the words you will get wrong

Format: what you want ; right word ; the word you are about to write ; what that word is.

```drill
ldr x0, [x1, #8] ; f9400420 ; f9402020 ; ldr x0, [x1, #64]
ldr w0, [x1, #8] ; b9400820 ; b9402020 ; ldr w0, [x1, #32]
ldr x3, [x5], #8 ; f84084a3 ; f84014a3 ; ldr x3, [x5], #1
stp x29, x30, [sp, #-16]! ; a9bf7bfd ; a9b87bfd ; stp x29, x30, [sp, #-128]!
ldr q0, [x1] ; 3dc00020 ; 3d400020 ; ldr b0, [x1]
cset x0, eq ; 9a9f17e0 ; 9a9f07e0 ; cset x0, ne
cinc x3, x5, lt ; 9a85a4a3 ; 9a85b4a3 ; cinc x3, x5, ge
add x0, sp, x1 ; 8b2163e0 ; 8b0103e0 ; add x0, xzr, x1
mov x0, sp ; 910003e0 ; aa1f03e0 ; mov x0, xzr
sub sp, sp, x1 ; cb2163ff ; cb0103ff ; neg xzr, x1
add x0, x0, #1 ; 91000400 ; 11000400 ; add w0, w0, #1
and x0, x1, #0xff ; 92401c20 ; 92001c20 ; and x0, x1, #0x000000ff000000ff
lsl x0, x1, #3 ; d37df020 ; d3437c20 ; ubfx x0, x1, #3, #29
lsr x0, x1, #3 ; d343fc20 ; 53037c20 ; lsr w0, w1, #3
b.ne .-12 ; 54ffffa1 ; 54ffff81 ; b.ne .-16
b .+8 ; 14000002 ; 14000008 ; b .+32
tbz x3, #33, .+8 ; b6080043 ; 36080043 ; tbz w3, #1, .+8
sub x0, x1, x2 ; cb020020 ; cb010040 ; sub x0, x2, x1
```

Why, one line each:
- Scaling: imm12 and imm7 hold bytes/size. Writing bytes multiplies your offset by the access size. imm9 does not scale.
- cset/cinc/cneg/csetm store the inverted condition (they are csinc and friends that keep the value when cond is true). The same flip applies when you read a disassembled raw csinc.
- sf: for a 64-bit logical or bitfield op with a full-width pattern you set sf and N together. sf=1 N=0 on a logical immediate is legal and replicates the mask in both halves, so no error appears.
- Logical imms is the count of ones minus one: `and #1` has imms=0.
- lsl immediates are encoded as a right rotation: immr = 64-s, imms = 63-s.
- Backward branches: count from the branch word. Loop of n instructions including the branch = -(n-1).
- Subtraction: Rn is the minuend (bits 9:5), Rm (20:16) is subtracted.

Register 31 by slot:

| class | Rd=31 | Rn=31 |
|---|---|---|
| add/sub immediate | sp (adds/subs: zr) | sp |
| add/sub extended | sp (adds/subs: zr) | sp |
| add/sub shifted | zr | zr |
| logical immediate | sp (ands: zr) | zr |
| logical shifted, move wide, csel, madd, bitfield | zr | zr |
| load/store | data register: zr | base: sp |
| Rm, any class | - | zr |

So `add x0, sp, x1` needs the extended class with option=3 (`add w0, wsp, w1`: option=2), and `mov x0, sp` is `add x0, sp, #0`. The shifted class turns your sp into zero with no warning.

## Worked function: u64 sum(const u32 *p, u64 n)

Lay out addresses first, then fill branches. The test links these words and runs them.

```run-sum
00 aa0003e2 ; mov x2, x0
04 d2800000 ; mov x0, #0
08 b40000a1 ; cbz x1, .+20
0c b8404443 ; ldr w3, [x2], #4
10 8b030000 ; add x0, x0, x3
14 f1000421 ; subs x1, x1, #1
18 54ffffa1 ; b.ne .-12
1c d65f03c0 ; ret
```

cbz at 08 to 1c: 0x14/4 = 5, 5<<5 = 0xa0, plus Rt=1 -> `b40000a1`. b.ne at 18 to 0c: -3 words, `(-3 & 0x7ffff)<<5` = 0xffffa0, plus cond 1 -> `54ffffa1`. The ldr into w3 already zero-extends, so the add can take x3.
