# AArch64 scalar FP and NEON words by hand

Read this when you write FP or NEON instruction words yourself. Read `encoding-aarch64.md` first: it holds the method, the notation, the repeated fields and the loads and stores of b/h/s/d/q registers.

`tests/test_c.sh` checks every word, opcode list and number rule here against clang's assembler.

## Scalar FP

```enc
@ fp-2src 1e200800 ftype[23:22] Rm[20:16] opcode[15:12] Rn[9:5] Rd[4:0]
1e6728a3 ; fadd d3, d5, d7 ; ftype=1 Rm=7 opcode=2 Rn=5 Rd=3
~ {op} s3, s5, s7 ; Rm=7 Rn=5 Rd=3 ; opcode: fmul=0 fdiv=1 fadd=2 fsub=3 fmax=4 fmin=5 fmaxnm=6 fminnm=7 fnmul=8
@ fp-1src 1e204000 ftype[23:22] opcode[20:15] Rn[9:5] Rd[4:0]
1e22c0a3 ; fcvt d3, s5 ; opcode=5 Rn=5 Rd=3 | 1e6240a3 ; fcvt s3, d5 ; ftype=1 opcode=4 Rn=5 Rd=3
~ {op} s3, s5 ; Rn=5 Rd=3 ; opcode: fmov=0 fabs=1 fneg=2 fsqrt=3 frintn=8 frintp=9 frintm=10 frintz=11 frinta=12
@ fp-3src 1f000000 ftype[23:22] o1[21] Rm[20:16] o0[15] Ra[14:10] Rn[9:5] Rd[4:0]
1f4724a3 ; fmadd d3, d5, d7, d9 ; ftype=1 Rm=7 Ra=9 Rn=5 Rd=3
~ {op} s3, s5, s7, s9 ; Rm=7 Ra=9 Rn=5 Rd=3 ; o1.o0: fmadd=0.0 fmsub=0.1 fnmadd=1.0 fnmsub=1.1
@ fcmp 1e202000 ftype[23:22] Rm[20:16] Rn[9:5] opc[4:3]
1e6720a0 ; fcmp d5, d7 ; ftype=1 Rm=7 Rn=5 | 1e2020a8 ; fcmp s5, #0.0 ; Rn=5 opc=1
@ fcsel 1e200c00 ftype[23:22] Rm[20:16] cond[15:12] Rn[9:5] Rd[4:0]
1e674ca3 ; fcsel d3, d5, d7, mi ; ftype=1 Rm=7 cond=4 Rn=5 Rd=3
@ fmov-imm 1e201000 ftype[23:22] imm8[20:13] Rd[4:0]
1e6e1003 ; fmov d3, #1.0 ; ftype=1 imm8=0x70 Rd=3
@ fp-int 1e200000 sf[31] ftype[23:22] rmode[20:19] opcode[18:16] Rn[9:5] Rd[4:0]
9e6200a3 ; scvtf d3, x5 ; sf=1 ftype=1 opcode=2 Rn=5 Rd=3 | 1e3800a3 ; fcvtzs w3, s5 ; rmode=3 Rn=5 Rd=3
~ {op} d3, x5 ; sf=1 ftype=1 Rn=5 Rd=3 ; rmode.opcode: scvtf=0.2 ucvtf=0.3 fmov=0.7
~ {op} x3, d5 ; sf=1 ftype=1 Rn=5 Rd=3 ; rmode.opcode: fcvtns=0.0 fcvtas=0.4 fcvtps=1.0 fcvtms=2.0 fcvtzs=3.0 fcvtzu=3.1 fmov=0.6
```

```python
def fimm8(i):                      # imm8 = s:E:ee:mmmm
    x = (i >> 4 & 3) - 3 if i & 0x40 else (i >> 4 & 3) + 1
    return (-1.0 if i & 0x80 else 1.0) * (1 + (i & 15) / 16) * 2.0 ** x
```

Magnitudes run 0.125 to 31. 1.0=0x70 2.0=0x00 0.5=0x60 -1.0=0xf0 3.0=0x08. 0.0 does not encode: use `movi d0, #0`. After fcmp, "less than, false on NaN" is `mi`, not `lt`; "less or equal" is `ls`, not `le`.

fnmadd = -(n*m) - a. fmsub = a - n*m. fnmsub = n*m - a.

## NEON

Pattern: `0 Q U 01110 ...` so .16b/.4s/.2d words start `4e` (U=0) or `6e` (U=1); 64-bit ones `0e`/`2e`. Scalar forms set bits 30 and 28: `5e`/`7e`. Shift by immediate, movi and by-element are `01111`: `4f`/`6f`, 64-bit `0f`/`2f`.

```enc
@ v-3same 0e200400 Q[30] U[29] size[23:22] Rm[20:16] opcode[15:11] Rn[9:5] Rd[4:0]
4ea784a3 ; add v3.4s, v5.4s, v7.4s ; Q=1 size=2 Rm=7 opcode=16 Rn=5 Rd=3 | 6e211c00 ; eor v0.16b, v0.16b, v1.16b ; Q=1 U=1 Rm=1 opcode=3
~ {op} v3.4s, v5.4s, v7.4s ; Q=1 size=2 Rm=7 Rn=5 Rd=3 ; U.opcode: cmgt=0.6 cmhi=1.6 cmge=0.7 cmhs=1.7 sshl=0.8 ushl=1.8 smax=0.12 umax=1.12 smin=0.13 umin=1.13 sabd=0.14 uabd=1.14 add=0.16 sub=1.16 cmtst=0.17 cmeq=1.17 mla=0.18 mls=1.18 mul=0.19 smaxp=0.20 umaxp=1.20 addp=0.23
~ {op} v3.16b, v5.16b, v7.16b ; Q=1 Rm=7 Rn=5 Rd=3 ; U.size.opcode: and=0.0.3 bic=0.1.3 orr=0.2.3 orn=0.3.3 eor=1.0.3 bsl=1.1.3 bit=1.2.3 bif=1.3.3
~ {op} v3.4s, v5.4s, v7.4s ; Q=1 Rm=7 Rn=5 Rd=3 ; U.size.opcode: fmla=0.0.25 fmls=0.2.25 fadd=0.0.26 fsub=0.2.26 faddp=1.0.26 fabd=1.2.26 fmul=1.0.27 fcmeq=0.0.28 fcmge=1.0.28 fcmgt=1.2.28 fmax=0.0.30 fmin=0.2.30 fdiv=1.0.31
@ v-dot 0e009400 Q[30] U[29] size[23:22] Rm[20:16] Rn[9:5] Rd[4:0]
6e8794a3 ; udot v3.4s, v5.16b, v7.16b ; Q=1 U=1 size=2 Rm=7 Rn=5 Rd=3
@ v-3diff 0e200000 Q[30] U[29] size[23:22] Rm[20:16] opcode[15:12] Rn[9:5] Rd[4:0]
6e27c0a3 ; umull2 v3.8h, v5.16b, v7.16b ; Q=1 U=1 Rm=7 opcode=12 Rn=5 Rd=3
~ {op} v3.4s, v5.4h, v7.4h ; size=1 Rm=7 Rn=5 Rd=3 ; U.opcode: saddl=0.0 uaddl=1.0 ssubl=0.2 usubl=1.2 sabal=0.5 uabal=1.5 smlal=0.8 umlal=1.8 smull=0.12 umull=1.12
@ v-2misc 0e200800 Q[30] U[29] size[23:22] opcode[16:12] Rn[9:5] Rd[4:0]
4e2058a3 ; cnt v3.16b, v5.16b ; Q=1 opcode=5 Rn=5 Rd=3 | 0ea128a3 ; xtn v3.2s, v5.2d ; size=2 opcode=18 Rn=5 Rd=3
~ {op} v3.16b, v5.16b ; Q=1 Rn=5 Rd=3 ; U.size.opcode: rev64=0.0.0 rev32=1.0.0 rev16=0.0.1 cnt=0.0.5 mvn=1.0.5 rbit=1.1.5 abs=0.0.11 neg=1.0.11 clz=1.0.4
~ {op} v3.4s, v5.4s, #0 ; Q=1 size=2 Rn=5 Rd=3 ; U.opcode: cmgt=0.8 cmge=1.8 cmeq=0.9 cmle=1.9 cmlt=0.10
~ {op} v3.4s, v5.4s ; Q=1 Rn=5 Rd=3 ; U.size.opcode: fabs=0.2.15 fneg=1.2.15 fsqrt=1.2.31 scvtf=0.0.29 ucvtf=1.0.29 fcvtzs=0.2.27 fcvtzu=1.2.27 frintm=0.0.25 frintp=0.2.24 frecpe=0.2.29 frsqrte=1.2.29
@ v-across 0e300800 Q[30] U[29] size[23:22] opcode[16:12] Rn[9:5] Rd[4:0]
4eb1b8a3 ; addv s3, v5.4s ; Q=1 size=2 opcode=27 Rn=5 Rd=3
~ {op} b3, v5.16b ; Q=1 Rn=5 Rd=3 ; U.opcode: smaxv=0.10 umaxv=1.10 sminv=0.26 uminv=1.26 addv=0.27
6e3038a3 ; uaddlv h3, v5.16b ; Q=1 U=1 opcode=3 Rn=5 Rd=3 | 6e30f8a3 ; fmaxv s3, v5.4s ; Q=1 U=1 opcode=15 Rn=5 Rd=3
@ v-shift 0f000400 Q[30] U[29] immhb[22:16] opcode[15:11] Rn[9:5] Rd[4:0]
4f2554a3 ; shl v3.4s, v5.4s, #5 ; Q=1 immhb=37 opcode=10 Rn=5 Rd=3 | 6f0c04a3 ; ushr v3.16b, v5.16b, #4 ; Q=1 U=1 immhb=12 opcode=0 Rn=5 Rd=3
0f0c84a3 ; shrn v3.8b, v5.8h, #4 ; immhb=12 opcode=16 Rn=5 Rd=3 | 2f08a4a3 ; ushll v3.8h, v5.8b, #0 ; U=1 immhb=8 opcode=20 Rn=5 Rd=3
~ {op} v3.4s, v5.4s, #5 ; Q=1 immhb=59 Rn=5 Rd=3 ; U.opcode: sshr=0.0 ushr=1.0 ssra=0.2 usra=1.2 srshr=0.4 urshr=1.4 sri=1.8
@ v-copy 0e000400 Q[30] op[29] imm5[20:16] imm4[14:11] Rn[9:5] Rd[4:0]
4e040ca3 ; dup v3.4s, w5 ; Q=1 imm5=4 imm4=1 Rn=5 Rd=3 | 4e1404a3 ; dup v3.4s, v5.s[2] ; Q=1 imm5=20 Rn=5 Rd=3 | 4e141ca3 ; mov v3.s[2], w5 ; Q=1 imm5=20 imm4=3 Rn=5 Rd=3
0e053ca3 ; umov w3, v5.b[2] ; imm5=5 imm4=7 Rn=5 Rd=3 | 6e1424a3 ; mov v3.s[2], v5.s[1] ; Q=1 op=1 imm5=20 imm4=4 Rn=5 Rd=3
@ v-permute 0e000800 Q[30] size[23:22] Rm[20:16] opcode[14:12] Rn[9:5] Rd[4:0]
4e8738a3 ; zip1 v3.4s, v5.4s, v7.4s ; Q=1 size=2 Rm=7 opcode=3 Rn=5 Rd=3
~ {op} v3.16b, v5.16b, v7.16b ; Q=1 Rm=7 Rn=5 Rd=3 ; opcode: uzp1=1 trn1=2 zip1=3 uzp2=5 trn2=6 zip2=7
@ v-ext 2e000000 Q[30] Rm[20:16] imm4[14:11] Rn[9:5] Rd[4:0]
6e0740a3 ; ext v3.16b, v5.16b, v7.16b, #8 ; Q=1 Rm=7 imm4=8 Rn=5 Rd=3
@ v-tbl 0e000000 Q[30] Rm[20:16] len[14:13] op[12] Rn[9:5] Rd[4:0]
4e0720a3 ; tbl v3.16b, {v5.16b, v6.16b}, v7.16b ; Q=1 Rm=7 len=1 Rn=5 Rd=3 | 4e0710a3 ; tbx v3.16b, {v5.16b}, v7.16b ; Q=1 Rm=7 op=1 Rn=5 Rd=3
@ v-movi 0f000400 Q[30] op[29] abc[18:16] cmode[15:12] defgh[9:5] Rd[4:0]
4f06e4a3 ; movi v3.16b, #0xc5 ; Q=1 abc=6 cmode=14 defgh=5 Rd=3 | 6f00e403 ; movi v3.2d, #0 ; Q=1 op=1 cmode=14 Rd=3
4f03f603 ; fmov v3.4s, #1.0 ; Q=1 abc=3 cmode=15 defgh=16 Rd=3
~ movi v3.4s, #7, lsl {op} ; Q=1 defgh=7 Rd=3 ; cmode: #0=0 #8=2 #16=4 #24=6
@ v-element 0f000000 Q[30] U[29] size[23:22] L[21] Rm[20:16] opcode[15:12] H[11] Rn[9:5] Rd[4:0]
4fa718a3 ; fmla v3.4s, v5.4s, v7.s[3] ; Q=1 size=2 L=1 Rm=7 opcode=1 H=1 Rn=5 Rd=3
~ {op} v3.4s, v5.4s, v7.s[1] ; Q=1 size=2 L=1 Rm=7 Rn=5 Rd=3 ; U.opcode: mla=1.0 fmla=0.1 mls=1.4 fmls=0.5 mul=0.8 fmul=0.9
@ v-crypto 4e280800 opcode[16:12] Rn[9:5] Rd[4:0]
~ {op} v3.16b, v5.16b ; Rn=5 Rd=3 ; opcode: aese=4 aesd=5 aesmc=6 aesimc=7
@ v-ldst 0c000000 Q[30] post[23] L[22] Rm[20:16] opcode[15:12] size[11:10] Rn[9:5] Rt[4:0]
4c4070a3 ; ld1 {v3.16b}, [x5] ; Q=1 L=1 opcode=7 Rn=5 Rt=3 | 4c9fa8a3 ; st1 {v3.4s, v4.4s}, [x5], #32 ; Q=1 post=1 Rm=31 opcode=10 size=2 Rn=5 Rt=3
4cc700a3 ; ld4 {v3.16b, v4.16b, v5.16b, v6.16b}, [x5], x7 ; Q=1 post=1 L=1 Rm=7 opcode=0 Rn=5 Rt=3 | 0c4040a3 ; ld3 {v3.8b, v4.8b, v5.8b}, [x5] ; L=1 opcode=4 Rn=5 Rt=3
4c408ca3 ; ld2 {v3.2d, v4.2d}, [x5] ; Q=1 L=1 opcode=8 size=3 Rn=5 Rt=3 | 4c4020a3 ; ld1 {v3.16b, v4.16b, v5.16b, v6.16b}, [x5] ; Q=1 L=1 opcode=2 Rn=5 Rt=3
@ v-ld1r 0d40c000 Q[30] size[11:10] Rn[9:5] Rt[4:0]
4d40c8a3 ; ld1r {v3.4s}, [x5] ; Q=1 size=2 Rn=5 Rt=3
@ v-ld1-lane-s 0d008000 Q[30] L[22] S[12] Rn[9:5] Rt[4:0]
4d4090a3 ; ld1 {v3.s}[3], [x5] ; Q=1 L=1 S=1 Rn=5 Rt=3
```

- Shift by immediate, element size e: left `immhb = e + n`, right and narrowing `immhb = 2e - n` (e of the narrow side for shrn and sshll/ushll). Highest set bit of immhb picks the element size.
- Copy: `imm5 = index << (size+1) | 1 << size`. For element-to-element mov, `imm4 = src_index << size`.
- .d FP: add 0x400000 (sz). `fadd v3.2d` = `fadd v3.4s` + 0x400000. Bitwise ops exist as .8b/.16b: their size field picks the operation.
- By-element .s: index = H:L, all 32 Rm. For .h: index = H:L:M (M = bit 20), so Rm is v0-v15 only. For .d FP: index = H, L=0.
- ld1 multi opcode: 7=1 reg, 10=2, 6=3, 2=4. ld2=8 ld3=4 ld4=0. Post-index by the transfer size uses Rm=31.
- Byte mask to 64-bit GPR mask (the movemask substitute): `shrn vd.8b, vn.8h, #4` then `fmov xd, dn`, 4 bits per lane.

## Drills

Want ; right word ; the word you are about to write ; what that word is.

```drill
shl v3.4s, v5.4s, #5 ; 4f2554a3 ; 4f0554a3 ; orr v3.4s, #0xa5, lsl #16
fadd v3.2d, v5.2d, v7.2d ; 4e67d4a3 ; 4e27d4a3 ; fadd v3.4s, v5.4s, v7.4s
mul v3.4s, v5.4s, v7.4s ; 4ea79ca3 ; 6ea79ca3 ; UNALLOCATED
fmov d0, #1.0 ; 1e6e1000 ; 1e601000 ; fmov d0, #2.0
```

- A NEON shift whose immhb lacks the element size has immh=0, which is the modified-immediate class. Most opcodes there decode as a valid orr, movi or bic immediate that overwrites Vd with no fault.
- U picks add/sub, mul/pmul, signed/unsigned. mul is U=0 while fmul is U=1.
- fmov imm8=0 is 2.0, not 0.0 and not 1.0.
