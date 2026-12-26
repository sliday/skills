# Question to instructions (AArch64)

Each block is a whole function in words: arguments in x0, x1, x2, result in x0. `tests/test_idioms.sh` runs every one against a C oracle on random and edge inputs (15 are also proved for all inputs: `references/prove-no-fault.md`), so paste without fear and rename registers with `mc enc`. Constants: `mc imm VALUE`. Cycles: Apple M4 Max P core, macOS 26.6.2.

Reach for these when a loop body holds a branch, a byte load or a divide.

## Choose without a branch

Clamp signed x to [lo, hi], lo <= hi.
```
_clamp:
eb01001f ; cmp x0, x1
9a81c000 ; csel x0, x0, x1, gt
eb02001f ; cmp x0, x2
9a82b000 ; csel x0, x0, x2, lt
d65f03c0 ; ret
```

Absolute value.
```
_abs64:
f100001f ; cmp x0, #0
da805400 ; cneg x0, x0, mi
d65f03c0 ; ret
```

Unsigned a - b, floor 0.
```
_subsat:
eb010000 ; subs x0, x0, x1
9a9f2000 ; csel x0, x0, xzr, hs
d65f03c0 ; ret
```

Unsigned a + b, cap at all ones.
```
_addsat:
ab010000 ; adds x0, x0, x1
da9f3000 ; csinv x0, x0, xzr, lo
d65f03c0 ; ret
```

A == 3 && b < 9: one flag chain.
```
_both:
f1000c1f ; cmp x0, #3
fa490822 ; ccmp x1, #9, #2, eq
1a9f27e0 ; cset w0, lo
d65f03c0 ; ret
```

Lo <= x && x < lo + len with one compare (lo + len must not wrap).
```
_inrange:
cb010008 ; sub x8, x0, x1
eb02011f ; cmp x8, x2
1a9f27e0 ; cset w0, lo
d65f03c0 ; ret
```

N ones at the bottom, n = 0..63.
```
_mask:
92800008 ; mov x8, #-1
9ac02108 ; lsl x8, x8, x0
aa2803e0 ; mvn x0, x8
d65f03c0 ; ret
```

## Bits

Index of the first 1 (64 if none).
```
_lowbit:
dac00000 ; rbit x0, x0
dac01000 ; clz x0, x0
d65f03c0 ; ret
```

Clear the first 1: loop over set bits.
```
_poplow:
d1000408 ; sub x8, x0, #1
8a080000 ; and x0, x0, x8
d65f03c0 ; ret
```

Exactly one bit set.
```
_ispow2:
d1000408 ; sub x8, x0, #1
ca080009 ; eor x9, x0, x8
eb08013f ; cmp x9, x8
1a9f97e0 ; cset w0, hi
d65f03c0 ; ret
```

Number of ones.
```
_popcnt:
9e670000 ; fmov d0, x0
0e205800 ; cnt v0.8b, v0.8b
0e31b800 ; addv b0, v0.8b
1e260000 ; fmov w0, s0
d65f03c0 ; ret
```

Bits 12..19 of x, then scaled by 4.
```
_field:
d34c4c00 ; ubfx x0, x0, #12, #8
d37ef400 ; lsl x0, x0, #2
d65f03c0 ; ret
```

Round up to 64.
```
_roundup:
9100fc00 ; add x0, x0, #63
927ae400 ; and x0, x0, #0xffffffffffffffc0
d65f03c0 ; ret
```

Any zero byte in the word.
```
_haszero:
9e670000 ; fmov d0, x0
2e31a800 ; uminv b0, v0.8b
1e260000 ; fmov w0, s0
7100001f ; cmp w0, #0
1a9f17e0 ; cset w0, eq
d65f03c0 ; ret
```

Left-pack 8 bytes: keep byte i of x where byte i of m is 0xff (else 0), zeros above, no table.
```
_pack8:
8a010000 ; and x0, x0, x1
b200c3e9 ; orr x9, xzr, #0x0101010101010101
8a210128 ; bic x8, x9, x1
9b097d08 ; mul x8, x8, x9
8a010108 ; and x8, x8, x1
8a09010a ; and x10, x8, x9
d378dd4b ; lsl x11, x10, #8
cb0a016a ; sub x10, x11, x10
8a0a000b ; and x11, x0, x10
ca0b0000 ; eor x0, x0, x11
aa4b2000 ; orr x0, x0, x11, lsr #8
8a0a010b ; and x11, x8, x10
ca0b0108 ; eor x8, x8, x11
aa4b2108 ; orr x8, x8, x11, lsr #8
8a48052a ; and x10, x9, x8, lsr #1
d378dd4b ; lsl x11, x10, #8
cb0a016a ; sub x10, x11, x10
8a0a000b ; and x11, x0, x10
ca0b0000 ; eor x0, x0, x11
aa4b4000 ; orr x0, x0, x11, lsr #16
8a0a010b ; and x11, x8, x10
ca0b0108 ; eor x8, x8, x11
aa4b4108 ; orr x8, x8, x11, lsr #16
8a48092a ; and x10, x9, x8, lsr #2
d378dd4b ; lsl x11, x10, #8
cb0a016a ; sub x10, x11, x10
8a0a000b ; and x11, x0, x10
ca0b0000 ; eor x0, x0, x11
aa4b8000 ; orr x0, x0, x11, lsr #32
d65f03c0 ; ret
```

Nodes that can be reached from a set: up to 64 nodes, one bit each, `adj[i]` = neighbours of node i. x1 = start set, x2 = nodes that take part. Flood fill with no queue: the work list is a register.
```
_reach:
8a020023 ; and x3, x1, x2
aa0303e4 ; mov x4, x3
b4000164 ; cbz x4, out
next:
dac00085 ; rbit x5, x4
dac010a5 ; clz x5, x5
f8657806 ; ldr x6, [x0, x5, lsl #3]
d1000487 ; sub x7, x4, #1
8a070084 ; and x4, x4, x7
8a0200c6 ; and x6, x6, x2
8a2300c6 ; bic x6, x6, x3
aa060063 ; orr x3, x3, x6
aa060084 ; orr x4, x4, x6
b5fffee4 ; cbnz x4, next
out:
aa0303e0 ; mov x0, x3
d65f03c0 ; ret
```

## Arithmetic

X / 12 and x % 12 in one go: returns q << 32 | r (32-bit x).
```
_mod12:
52955568 ; movz w8, #0xaaab
72b55548 ; movk w8, #0xaaaa, lsl #16
9ba87c08 ; umull x8, w0, w8
d363fd08 ; lsr x8, x8, #35
52800189 ; mov w9, #12
1b098100 ; msub w0, w8, w9, w0
aa088000 ; orr x0, x0, x8, lsl #32
d65f03c0 ; ret
```

Fixed point: a * b >> 64.
```
_mulhi:
9bc17c00 ; umulh x0, x0, x1
d65f03c0 ; ret
```

Blend two BGRA pixels, alpha 0..255: (a*(255-t) + b*t + 127) / 255 to within 1.
```
_lerp8:
1e270000 ; fmov s0, w0
1e270021 ; fmov s1, w1
0e010c42 ; dup v2.8b, w2
2e205843 ; mvn v3.8b, v2.8b
2e23c000 ; umull v0.8h, v0.8b, v3.8b
2e228020 ; umlal v0.8h, v1.8b, v2.8b
0f088c01 ; rshrn v1.8b, v0.8h, #8
2e211000 ; uaddw v0.8h, v0.8h, v1.8b
0f088c00 ; rshrn v0.8b, v0.8h, #8
1e260000 ; fmov w0, s0
d65f03c0 ; ret
```

X / 10 for any 64-bit x, no divide.
```
_div10:
b202e7e8 ; orr x8, xzr, #0xcccccccccccccccc
f29999a8 ; movk x8, #0xcccd
9bc87c00 ; umulh x0, x0, x8
d343fc00 ; lsr x0, x0, #3
d65f03c0 ; ret
```

Sine of a 16-bit phase (65536 = one turn, so wrap-around is the integer overflow): a parabola, error up to 5.6% of full scale, result -8192 to 8192. Three instructions for 8 lanes: plasma, audio wobble, colour cycles. Keep `v1` outside the loop.
```
_sin16:
6f04a401 ; mvni v1.8h, #0x80, lsl #8    // 0x7fff
4e020c00 ; dup v0.8h, w0
4e60b802 ; abs v2.8h, v0.8h
6e211c42 ; eor v2.16b, v2.16b, v1.16b
4e62b400 ; sqdmulh v0.8h, v0.8h, v2.8h
4e022c00 ; smov x0, v0.h[0]
d65f03c0 ; ret
```

Transpose an 8 x 8 bit matrix, row i = byte i.
```
_bitflip8:
ca401c08 ; eor x8, x0, x0, lsr #7
d2801549 ; movz x9, #0xaa
f2a01549 ; movk x9, #0xaa, lsl #16
f2c01549 ; movk x9, #0xaa, lsl #32
f2e01549 ; movk x9, #0xaa, lsl #48
8a090108 ; and x8, x8, x9
ca080000 ; eor x0, x0, x8
ca081c00 ; eor x0, x0, x8, lsl #7
ca403808 ; eor x8, x0, x0, lsr #14
d2999989 ; movz x9, #0xcccc
f2d99989 ; movk x9, #0xcccc, lsl #32
8a090108 ; and x8, x8, x9
ca080000 ; eor x0, x0, x8
ca083800 ; eor x0, x0, x8, lsl #14
ca407008 ; eor x8, x0, x0, lsr #28
1204cd08 ; and w8, w8, #0xf0f0f0f0
ca080000 ; eor x0, x0, x8
ca087000 ; eor x0, x0, x8, lsl #28
d65f03c0 ; ret
```

Bit i = parity of bits 0..i: from quote marks to an inside-the-string mask.
```
_prefixxor:
9e670000 ; fmov d0, x0
6f07e7e1 ; movi v1.2d, #0xffffffffffffffff
0ee1e000 ; pmull v0.1q, v0.1d, v1.1d
9e660000 ; fmov x0, d0
d65f03c0 ; ret
```

## Hashes

Mix two words: multiply to 128 bits, fold. One `mul` + `umulh` + `eor` is the core of wyhash.
```
_mum:
9b017c08 ; mul x8, x0, x1
9bc17c00 ; umulh x0, x0, x1
ca000100 ; eor x0, x8, x0
d65f03c0 ; ret
```

8 bytes into a CRC-32C (start with all ones, invert at the end).
```
_crc32c8:
9ac05c20 ; crc32cx w0, w1, x0
d65f03c0 ; ret
```

Hash to a bucket 0..n-1 without a divide (32-bit n, uses the high hash bits).
```
_bucket:
d360fc00 ; lsr x0, x0, #32
9ba17c00 ; umull x0, w0, w1
d360fc00 ; lsr x0, x0, #32
d65f03c0 ; ret
```

## Byte classes and lane maps

`mc super --neon` found each row and ran it on all inputs. Ask it for yours (about a second): it knows `bcax`, `tbl` and wrap-around tricks that clang does not use. `T` is a table of 16 bytes per register, `k` a register with one byte in all lanes.

| Want | Ops, latency | Words to write |
|---|---|---|
| `isdigit` mask | 2, 4 | `add v2, v0, k(0xc6)` ; `cmhi v0, v2, k(0xf5)` |
| `isupper` mask | 2, 4 | `add v2, v0, k(0x25)` ; `cmgt v0, v2, k(0x65)` |
| `isalpha` mask | 2, 4 | `uhsub v2, v0, k(0x3b)` ; `tbl v0, {T0,T1}, v2`, T0 = T1 = 3 x 00, 13 x ff |
| `isspace` mask | 2, 4 | `add v2, v0, k(0xf7)` ; `tbl v0, {T0,T1}, v2`, T0 = 5 x ff then 00, T1 = ff at 7 only |
| `isalnum` mask | 5, 7 | `mul v2, v0, k(0xf8)` ; `cmhi v3, v2, k(0x28)` ; `eor v4, v0, k(0x0f)` ; `cmgt v5, v4, k(0x35)` ; `and v0, v3, v5` |
| JSON escape mask (`< 0x20`, `"`, `\`) | 3, 6 | `cmeq v2, v0, k(0x5c)` ; `bcax v3, k(2), v0, v2` ; `cmhi v0, k(0x21), v3` |
| any set of bytes below 32 | 1, 2 | `tbl v0, {T0,T1}, v0`: a bigger index gives 0 |
| hex digit to value (input is a hex digit) | 2, 4 | `and v2, v0, k(0x1f)` ; `tbl v0, {T0,T1}, v2`, T0[1..6] = 10..15, T1[0..9] = 0..9 |
| nibble to hex digit | 1, 2 | `tbl v0, {"0123456789abcdef"}, v0` |
| average, rounded down, no overflow | 1, 2 | `uhadd v0, v0, v1` |
| average, rounded up, no overflow | 1, 2 | `urhadd v0, v0, v1` |

`tbl` with 3 registers takes 2 vector slots, with 4 it takes 3, and both have latency 4 (2 for one or two registers).

Scalar, same method (`mc super`): `x % 3` for a byte is `orr w8, w0, #0x55555555 ; madd w9, w0, w8, w0 ; lsr w0, w9, #30` (clang: 6). `x*10 + (c-'0')` is `add x8, x0, x0, lsl #2 ; sub x9, x1, #48 ; add x0, x9, x8, lsl #1` (clang: 4).
The average `(x+y)/2` without overflow is `and w8, w0, w1 ; eor w9, w0, w1 ; add w0, w8, w9, lsr #1`.

## Sixteen bytes at once

Index of the first byte == c in 16 bytes at p (16 if none).
```
_find16:
3dc00000 ; ldr q0, [x0]
4e010c21 ; dup v1.16b, w1
6e218c00 ; cmeq v0.16b, v0.16b, v1.16b
0f0c8400 ; shrn v0.8b, v0.8h, #4
9e660000 ; fmov x0, d0
dac00000 ; rbit x0, x0
dac01000 ; clz x0, x0
d342fc00 ; lsr x0, x0, #2
d65f03c0 ; ret
```

How many of 16 bytes are < c.
```
_count16:
3dc00000 ; ldr q0, [x0]
4e010c21 ; dup v1.16b, w1
6e203420 ; cmhi v0.16b, v1.16b, v0.16b
4e31b800 ; addv b0, v0.16b
1e260000 ; fmov w0, s0
4b0003e0 ; neg w0, w0
92401c00 ; and x0, x0, #0xff
d65f03c0 ; ret
```

16 nibbles of x to a hex digit string: returns the last 8 digits as bytes.
```
_hex16:
5ac00800 ; rev w0, w0
1e270000 ; fmov s0, w0
2f0c0401 ; ushr v1.8b, v0.8b, #4
0f00e5e2 ; movi v2.8b, #15
0e221c00 ; and v0.8b, v0.8b, v2.8b
0e003820 ; zip1 v0.8b, v1.8b, v0.8b
0f00e521 ; movi v1.8b, #9
2e213401 ; cmhi v1.8b, v0.8b, v1.8b
0f01e4e2 ; movi v2.8b, #39
0e221c21 ; and v1.8b, v1.8b, v2.8b
0f01e602 ; movi v2.8b, #48
0e228400 ; add v0.8b, v0.8b, v2.8b
0e218400 ; add v0.8b, v0.8b, v1.8b
9e660000 ; fmov x0, d0
d65f03c0 ; ret
```

Index of the first byte where two 16-byte blocks differ (16 if equal).
```
_diff16:
3dc00000 ; ldr q0, [x0]
3dc00021 ; ldr q1, [x1]
6e218c00 ; cmeq v0.16b, v0.16b, v1.16b
0f0c8400 ; shrn v0.8b, v0.8h, #4
9e660000 ; fmov x0, d0
aa2003e0 ; mvn x0, x0
dac00000 ; rbit x0, x0
dac01000 ; clz x0, x0
d342fc00 ; lsr x0, x0, #2
d65f03c0 ; ret
```

Any tail of 1 to 16 bytes with one load and no branch on the size: sum of n bytes at p. Pattern: mask = 16 bytes at table + 16 - n. The load passes the end but never the page; the rare case near a page end reads backward. For up to 64 bytes: `examples/countge/countge.s`.
```
_sumtail:
92402c03 ; and x3, x0, #0xfff
f13fc07f ; cmp x3, #0xff0
54000128 ; b.hi L_tailend
3dc00000 ; ldr q0, [x0]
10000184 ; adr x4, L_tailmask
cb010084 ; sub x4, x4, x1
L_tailmid:
3dc00481 ; ldr q1, [x4, #0x10]
4e211c00 ; and v0.16b, v0.16b, v1.16b
6e303800 ; uaddlv h0, v0.16b
0e023c00 ; umov w0, v0.h[0]
d65f03c0 ; ret
L_tailend:
8b010000 ; add x0, x0, x1
3cdf0000 ; ldur q0, [x0, #-0x10]
10000064 ; adr x4, L_tailmask
8b010084 ; add x4, x4, x1
17fffff7 ; b L_tailmid
L_tailmask:
.quad -1, -1, 0, 0, -1, -1
```

Index of the first largest of 16 bytes.
```
_argmax16:
3dc00000 ; ldr q0, [x0]
6e30a801 ; umaxv b1, v0.16b
4e010421 ; dup v1.16b, v1.b[0]
6e218c00 ; cmeq v0.16b, v0.16b, v1.16b
0f0c8400 ; shrn v0.8b, v0.8h, #4
9e660000 ; fmov x0, d0
dac00000 ; rbit x0, x0
dac01000 ; clz x0, x0
d342fc00 ; lsr x0, x0, #2
d65f03c0 ; ret
```

Load the last n = 1..8 bytes at p as a number, zeros above, and never touch the next page.
```
_tail8:
4b010fe9 ; neg w9, w1, lsl #3
2a2003e8 ; mvn w8, w0
721d211f ; tst w8, #0xff8
540000a0 ; b.eq tail8_near
f9400008 ; ldr x8, [x0]
9ac92108 ; lsl x8, x8, x9
9ac92500 ; lsr x0, x8, x9
d65f03c0 ; ret
tail8_near:
8b010008 ; add x8, x0, x1
f85f8108 ; ldur x8, [x8, #-8]
9ac92500 ; lsr x0, x8, x9
d65f03c0 ; ret
```

Transpose 4 x 4 words from p to d (M4: 2.1 cycles; `ld4` + `st1` does it in 2 instructions and 3.0 cycles).
```
_flip4x4:
ad400420 ; ldp q0, q1, [x1]
ad410c22 ; ldp q2, q3, [x1, #32]
4e823804 ; zip1 v4.4s, v0.4s, v2.4s
4e827805 ; zip2 v5.4s, v0.4s, v2.4s
4e833826 ; zip1 v6.4s, v1.4s, v3.4s
4e837827 ; zip2 v7.4s, v1.4s, v3.4s
4e863880 ; zip1 v0.4s, v4.4s, v6.4s
4e867881 ; zip2 v1.4s, v4.4s, v6.4s
4e8738a2 ; zip1 v2.4s, v5.4s, v7.4s
4e8778a3 ; zip2 v3.4s, v5.4s, v7.4s
ad000400 ; stp q0, q1, [x0]
ad010c02 ; stp q2, q3, [x0, #32]
d65f03c0 ; ret
```

Transpose 8 x 8 bytes from p to d: `ld4` does two of the three steps (M4: 3.1 cycles).
```
_flip8x8:
4c400020 ; ld4 {v0.16b, v1.16b, v2.16b, v3.16b}, [x1]
4e011804 ; uzp1 v4.16b, v0.16b, v1.16b
4e031845 ; uzp1 v5.16b, v2.16b, v3.16b
4e015806 ; uzp2 v6.16b, v0.16b, v1.16b
4e035847 ; uzp2 v7.16b, v2.16b, v3.16b
ad001404 ; stp q4, q5, [x0]
ad011c06 ; stp q6, q7, [x0, #32]
d65f03c0 ; ret
```

Store exactly n bytes, 0 to 15, with no branch and not one byte more: x0 target, x1 and x2 the 16 bytes, x3 n. One store for each bit of n; a clear bit sends its store to scratch. Uses 32 bytes under sp: fine in an Apple leaf, on Linux move sp first. For 1 to 31 bytes behind a decoder: `examples/hexdec/`.
```
_putn:
a93f0be1 ; stp x1, x2, [sp, #-0x10]
d10043e8 ; sub x8, sp, #0x10
d10083e9 ; sub x9, sp, #0x20
f27d0064 ; ands x4, x3, #0x8
9a891005 ; csel x5, x0, x9, ne
f90000a1 ; str x1, [x5]
b8646906 ; ldr w6, [x8, x4]
8b040007 ; add x7, x0, x4
f27e007f ; tst x3, #0x4
9a8910e7 ; csel x7, x7, x9, ne
b90000e6 ; str w6, [x7]
927e0464 ; and x4, x3, #0xc
78646906 ; ldrh w6, [x8, x4]
8b040007 ; add x7, x0, x4
f27f007f ; tst x3, #0x2
9a8910e7 ; csel x7, x7, x9, ne
790000e6 ; strh w6, [x7]
927f0864 ; and x4, x3, #0xe
38646906 ; ldrb w6, [x8, x4]
8b040007 ; add x7, x0, x4
f240007f ; tst x3, #0x1
9a8910e7 ; csel x7, x7, x9, ne
390000e6 ; strb w6, [x7]
d65f03c0 ; ret
```

## Text

All 16 bytes below 128.
```
_ascii16:
3dc00000 ; ldr q0, [x0]
6e30a800 ; umaxv b0, v0.16b
1e260008 ; fmov w8, s0
7102011f ; cmp w8, #128
1a9f27e0 ; cset w0, lo
d65f03c0 ; ret
```

A-z to A-Z in 8 bytes, rest untouched.
```
_upper8:
9e670000 ; fmov d0, x0
0f03e421 ; movi v1.8b, #97
2e218401 ; sub v1.8b, v0.8b, v1.8b
0f00e742 ; movi v2.8b, #26
2e213441 ; cmhi v1.8b, v2.8b, v1.8b
0f01e402 ; movi v2.8b, #32
0e221c21 ; and v1.8b, v1.8b, v2.8b
2e211c00 ; eor v0.8b, v0.8b, v1.8b
9e660000 ; fmov x0, d0
d65f03c0 ; ret
```

8 ASCII digits at p to a number.
```
_parse8:
fd400000 ; ldr d0, [x0]
0f01e601 ; movi v1.8b, #48
2e218400 ; sub v0.8b, v0.8b, v1.8b
52802148 ; mov w8, #0x10a
0e020d01 ; dup v1.4h, w8
2e21c000 ; umull v0.8h, v0.8b, v1.8b
4e60bc00 ; addp v0.8h, v0.8h, v0.8h
52800c88 ; movz w8, #100
72a00028 ; movk w8, #1, lsl #16
0e040d01 ; dup v1.2s, w8
2e61c000 ; umull v0.4s, v0.4h, v1.4h
4ea0bc00 ; addp v0.4s, v0.4s, v0.4s
9e660008 ; fmov x8, d0
5284e209 ; mov w9, #10000
d360fd0a ; lsr x10, x8, #32
1b092900 ; madd w0, w8, w9, w10
d65f03c0 ; ret
```

X below 100,000,000 to 8 digits with leading zeros: store x0 and the text is in order.
```
_print8:
5284e208 ; mov w8, #10000
1ac80809 ; udiv w9, w0, w8
1b08812a ; msub w10, w9, w8, w0
aa0a8129 ; orr x9, x9, x10, lsl #32
52828f68 ; mov w8, #5243
9b087d2a ; mul x10, x9, x8
d353fd4a ; lsr x10, x10, #19
9200194a ; and x10, x10, #0x7f0000007f
52800c88 ; mov w8, #100
9b08a549 ; msub x9, x10, x8, x9
aa094149 ; orr x9, x10, x9, lsl #16
52800ce8 ; mov w8, #103
9b087d2a ; mul x10, x9, x8
d34afd4a ; lsr x10, x10, #10
92008d4a ; and x10, x10, #0xf000f000f000f
52800148 ; mov w8, #10
9b08a549 ; msub x9, x10, x8, x9
aa092140 ; orr x0, x10, x9, lsl #8
b204c400 ; orr x0, x0, #0x3030303030303030
d65f03c0 ; ret
```

## Traps

- `lsl x, x, n` uses n mod 64. `1 << 64` is 1, not 0.
- `cnt` exists only in NEON before FEAT_CSSC (`mc probe` shows CSSC). Moving x to d and back costs more than the count: for a table of rows keep the data in NEON registers.
- `pack8` is for one word at a time. In a loop over 16 bytes, a 256-entry `tbl` index table (2 KB) costs one load and one `tbl` per 8 bytes: see `assets/kernels/lineclear.s`.
- A whole UTF-8 check at 4 bytes per cycle, with tails that never touch a missing page: `examples/utf8`.
- `lerp8` divides by 255 exactly (rounded). `>> 8` alone turns white into 254.
- Reading 16 bytes at p is safe past the end only if p + 15 stays in the same 16 KB page (4 KB on most Linux and x86). `tail8` tests for 4 KB, so it is right on both; `examples/countge` shows the 16-byte form.
- `prefixxor` needs FEAT_PMULL: each Apple chip has it, small Linux boards may not.
- For a reduction, accumulators = latency x instructions per cycle (`mc insn "fmla v0.4s, v1.4s, v2.4s"`). Fewer leaves the pipes idle, more only costs registers. `assets/kernels/dotf32.s` is the worked case.
- `shrn #4` gives 4 bits per byte: shift the index right by 2, and clear a hit with `bic x, x, #0xf << 4i`.
