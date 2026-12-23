# Question to bytes (x86-64)

Each block is a whole function: arguments in rdi, rsi, rdx, result in rax (System V: Linux and Intel Macs). `tests/test_idioms_x86.sh` runs every one against a C oracle on random and edge inputs, natively or through Rosetta. Level: x86-64-v3 (BMI1, BMI2, AVX2: Intel since 2013, AMD since 2015), `_prefixxor` also PCLMULQDQ. Check with `mc audit --baseline x86-64-v3`. Other registers: `mc enc --arch x86_64 "..."`. No cycle counts here: nobody ran these on Intel or AMD silicon yet, so race them on yours (`mc race`, `mc insn`).

Windows passes rcx, rdx, r8 and wants xmm6 to xmm15 kept. `vzeroupper` before `ret` stops the SSE penalty in the caller; inside your own loop leave it out, and load the constants once.

## Choose without a branch

Signed clamp of x to [lo, hi].
```
_clamp:
48 39 f7    ; cmp rdi, rsi
48 0f 4c fe ; cmovl rdi, rsi
48 39 d7    ; cmp rdi, rdx
48 0f 4f fa ; cmovg rdi, rdx
48 89 f8    ; mov rax, rdi
c3          ; ret
```

Absolute value. `neg` sets the sign flag of the result.
```
_abs64:
48 89 f8    ; mov rax, rdi
48 f7 d8    ; neg rax
48 0f 48 c7 ; cmovs rax, rdi
c3          ; ret
```

max(a - b, 0), unsigned.
```
_subsat:
31 c0       ; xor eax, eax
48 29 f7    ; sub rdi, rsi
48 0f 43 c7 ; cmovae rax, rdi
c3          ; ret
```

min(a + b, 2^64 - 1).
```
_addsat:
48 83 c8 ff ; or rax, -1  ; 4 bytes, but it waits for the old rax
48 01 f7    ; add rdi, rsi
48 0f 43 c7 ; cmovnc rax, rdi
c3          ; ret
```

lo <= x < hi as 0 or 1: one compare for two.
```
_inrange:
48 29 f7 ; sub rdi, rsi
48 29 f2 ; sub rdx, rsi
31 c0    ; xor eax, eax  ; before cmp: xor changes the flags
48 39 d7 ; cmp rdi, rdx
0f 92 c0 ; setb al
c3       ; ret
```

x ? all ones : 0. neg sets the carry for x != 0.
```
_mask:
48 f7 df ; neg rdi
48 19 c0 ; sbb rax, rax
c3       ; ret
```

## Bits

Keep the lowest set bit.
```
_lowbit:
c4 e2 f8 f3 df ; blsi rax, rdi
c3             ; ret
```

Clear the lowest set bit.
```
_poplow:
c4 e2 f8 f3 cf ; blsr rax, rdi
c3             ; ret
```

1 if exactly one bit is set: x ^ (x-1) > x-1.
```
_ispow2:
48 8d 4f ff ; lea rcx, [rdi - 1]
31 c0       ; xor eax, eax
48 31 cf    ; xor rdi, rcx
48 39 cf    ; cmp rdi, rcx
0f 97 c0    ; seta al
c3          ; ret
```

Set bits. The xor breaks a false dependency on old Intel cores.
```
_popcnt:
31 c0          ; xor eax, eax
f3 48 0f b8 c7 ; popcnt rax, rdi
c3             ; ret
```

len bits of x from bit pos; len up to 64.
```
_field:
c4 e2 cb f7 c7 ; shrx rax, rdi, rsi
c4 e2 e8 f5 c0 ; bzhi rax, rax, rdx
c3             ; ret
```

x up to a multiple of a, a power of two.
```
_roundup:
48 8d 44 37 ff ; lea rax, [rdi + rsi - 1]
48 f7 de       ; neg rsi
48 21 f0       ; and rax, rsi
c3             ; ret
```

Nonzero if one of the 8 bytes is 0; tzcnt / 8 of it is the index of the first.
```
_haszero:
48 b9 01 01 01 01 01 01 01 01 ; movabs rcx, 0x0101010101010101
48 89 f8                      ; mov rax, rdi
48 29 c8                      ; sub rax, rcx
c4 e2 c0 f2 c0                ; andn rax, rdi, rax  ; ~x & (x - 01..)
48 c1 e1 07                   ; shl rcx, 7  ; 80..
48 21 c8                      ; and rax, rcx
c3                            ; ret
```

Low bit of each of 8 bytes to 8 bits. Microcoded (slow) on AMD before Zen 3.
```
_pack8:
48 b9 01 01 01 01 01 01 01 01 ; movabs rcx, 0x0101010101010101
c4 e2 c2 f5 c1                ; pext rax, rdi, rcx
c3                            ; ret
```

8 bits to the low bit of 8 bytes. Same AMD note.
```
_spread8:
48 b9 01 01 01 01 01 01 01 01 ; movabs rcx, 0x0101010101010101
c4 e2 c3 f5 c1                ; pdep rax, rdi, rcx
c3                            ; ret
```

Bit i = xor of bits 0..i: quote positions to an inside-string mask.
```
_prefixxor:
c4 e1 f9 6e c7    ; vmovq xmm0, rdi
c5 f1 76 c9       ; vpcmpeqd xmm1, xmm1, xmm1
c4 e3 79 44 c1 00 ; vpclmulqdq xmm0, xmm0, xmm1, 0
c4 e1 f9 7e c0    ; vmovq rax, xmm0
c3                ; ret
```

## Arithmetic

High 64 bits of a * b. mulx leaves the flags alone.
```
_mulhi:
48 89 fa       ; mov rdx, rdi
c4 e2 f3 f6 c6 ; mulx rax, rcx, rsi
c3             ; ret
```

u32 x / 10.
```
_div10:
89 f8          ; mov eax, edi
b9 cd cc cc cc ; mov ecx, 0xcccccccd
48 0f af c1    ; imul rax, rcx
48 c1 e8 23    ; shr rax, 35
c3             ; ret
```

(a + b) / 2 without overflow: the carry goes back in.
```
_avg:
48 89 f8 ; mov rax, rdi
48 01 f0 ; add rax, rsi
48 d1 d8 ; rcr rax, 1
c3       ; ret
```

## Hashes

High half xor low half of a * b: the step of wyhash.
```
_mum:
48 89 fa       ; mov rdx, rdi
c4 e2 f3 f6 c6 ; mulx rax, rcx, rsi
48 31 c8       ; xor rax, rcx
c3             ; ret
```

CRC-32C of 8 bytes. Latency 3, one per cycle: run three streams.
```
_crc32c8:
89 f8             ; mov eax, edi
f2 48 0f 38 f1 c6 ; crc32 rax, rsi
c3                ; ret
```

u32 hash to [0, n) without a divide.
```
_bucket:
89 f8       ; mov eax, edi
89 f1       ; mov ecx, esi
48 0f af c1 ; imul rax, rcx
48 c1 e8 20 ; shr rax, 32
c3          ; ret
```

## Thirty-two bytes at once

Index of the first byte == c in 32 bytes at p (32 if none). tzcnt of 0 is 32.
```
_find32:
c5 f9 6e ce    ; vmovd xmm1, esi
c4 e2 7d 78 c9 ; vpbroadcastb ymm1, xmm1
c5 f5 74 0f    ; vpcmpeqb ymm1, ymm1, ymmword ptr [rdi]
c5 fd d7 c1    ; vpmovmskb eax, ymm1
f3 0f bc c0    ; tzcnt eax, eax
c5 f8 77       ; vzeroupper
c3             ; ret
```

How many of 32 bytes equal c.
```
_count32:
c5 f9 6e ce    ; vmovd xmm1, esi
c4 e2 7d 78 c9 ; vpbroadcastb ymm1, xmm1
c5 f5 74 0f    ; vpcmpeqb ymm1, ymm1, ymmword ptr [rdi]
c5 fd d7 c1    ; vpmovmskb eax, ymm1
f3 0f b8 c0    ; popcnt eax, eax
c5 f8 77       ; vzeroupper
c3             ; ret
```

The same for the first n bytes only, n <= 32, no branch. All 32 must be readable (see pagesafe).
```
_tailcount:
c5 f9 6e ce    ; vmovd xmm1, esi
c4 e2 7d 78 c9 ; vpbroadcastb ymm1, xmm1
c5 f5 74 0f    ; vpcmpeqb ymm1, ymm1, ymmword ptr [rdi]
c5 fd d7 c1    ; vpmovmskb eax, ymm1
c4 e2 68 f5 c0 ; bzhi eax, eax, edx  ; drops the bits from n up
f3 0f b8 c0    ; popcnt eax, eax
c5 f8 77       ; vzeroupper
c3             ; ret
```

Index of the first difference of 32 bytes (32 if equal).
```
_diff32:
c5 fe 6f 07 ; vmovdqu ymm0, ymmword ptr [rdi]
c5 fd 74 06 ; vpcmpeqb ymm0, ymm0, ymmword ptr [rsi]
c5 fd d7 c0 ; vpmovmskb eax, ymm0
f7 d0       ; not eax
f3 0f bc c0 ; tzcnt eax, eax
c5 f8 77    ; vzeroupper
c3          ; ret
```

Index of the first JSON escape (< 0x20, quote, backslash), 32 if none. AVX2 has no unsigned compare: min, then equal.
```
_escape32:
c5 fe 6f 07    ; vmovdqu ymm0, ymmword ptr [rdi]
b8 02 5c 20 00 ; mov eax, 0x00205c02
c5 f9 6e e0    ; vmovd xmm4, eax
c4 e2 7d 78 cc ; vpbroadcastb ymm1, xmm4  ; 02
c5 d9 72 d4 08 ; vpsrld xmm4, xmm4, 8
c4 e2 7d 78 d4 ; vpbroadcastb ymm2, xmm4  ; 5c
c5 d9 72 d4 08 ; vpsrld xmm4, xmm4, 8
c4 e2 7d 78 dc ; vpbroadcastb ymm3, xmm4  ; 20
c5 f5 ef c8    ; vpxor ymm1, ymm1, ymm0  ; quote -> 0x20, control codes stay below 0x20
c5 ed 74 d0    ; vpcmpeqb ymm2, ymm2, ymm0  ; backslash
c5 e5 da d9    ; vpminub ymm3, ymm3, ymm1
c5 f5 74 cb    ; vpcmpeqb ymm1, ymm1, ymm3  ; d <= 0x20
c5 f5 eb ca    ; vpor ymm1, ymm1, ymm2
c5 fd d7 c1    ; vpmovmskb eax, ymm1
f3 0f bc c0    ; tzcnt eax, eax
c5 f8 77       ; vzeroupper
c3             ; ret
```

Sum of 32 bytes: vpsadbw against zero widens for nothing.
```
_sum32:
c5 f1 ef c9       ; vpxor xmm1, xmm1, xmm1
c5 f5 f6 07       ; vpsadbw ymm0, ymm1, ymmword ptr [rdi]
c4 e3 7d 39 c1 01 ; vextracti128 xmm1, ymm0, 1
c5 f9 d4 c1       ; vpaddq xmm0, xmm0, xmm1
c5 f9 70 c8 ee    ; vpshufd xmm1, xmm0, 0xee
c5 f9 d4 c1       ; vpaddq xmm0, xmm0, xmm1
c5 f9 7e c0       ; vmovd eax, xmm0
c5 f8 77          ; vzeroupper
c3                ; ret
```

1 if 32 bytes are ASCII.
```
_ascii32:
c5 fe 6f 07 ; vmovdqu ymm0, ymmword ptr [rdi]
c5 fd d7 c8 ; vpmovmskb ecx, ymm0
31 c0       ; xor eax, eax
85 c9       ; test ecx, ecx
0f 94 c0    ; sete al
c5 f8 77    ; vzeroupper
c3          ; ret
```

1 if a 32-byte load at p stays in its 4 KB page: then it may read past the end of your data.
```
_pagesafe:
89 f9             ; mov ecx, edi
31 c0             ; xor eax, eax
81 e1 ff 0f 00 00 ; and ecx, 4095
81 f9 e0 0f 00 00 ; cmp ecx, 4064
0f 96 c0          ; setbe al
c3                ; ret
```

## Text

Eight ASCII digits to a number, three multiply-adds.
```
_parse8:
48 8b 07                      ; mov rax, qword ptr [rdi]
48 b9 30 30 30 30 30 30 30 30 ; movabs rcx, 0x3030303030303030
48 29 c8                      ; sub rax, rcx
c4 e1 f9 6e c0                ; vmovq xmm0, rax
b8 0a 01 0a 01                ; mov eax, 0x010a010a  ; 10, 1
c5 f9 6e c8                   ; vmovd xmm1, eax
c4 e2 79 58 c9                ; vpbroadcastd xmm1, xmm1
c4 e2 79 04 c1                ; vpmaddubsw xmm0, xmm0, xmm1
b8 64 00 01 00                ; mov eax, 0x00010064  ; 100, 1
c5 f9 6e c8                   ; vmovd xmm1, eax
c4 e2 79 58 c9                ; vpbroadcastd xmm1, xmm1
c5 f9 f5 c1                   ; vpmaddwd xmm0, xmm0, xmm1
c4 e2 79 2b c0                ; vpackusdw xmm0, xmm0, xmm0
b8 10 27 01 00                ; mov eax, 0x00012710  ; 10000, 1
c5 f9 6e c8                   ; vmovd xmm1, eax
c5 f9 f5 c1                   ; vpmaddwd xmm0, xmm0, xmm1
c5 f9 7e c0                   ; vmovd eax, xmm0
c3                            ; ret
```

u64 to 16 hex digits at p (x in rsi), most significant first.
```
_hex16:
48 0f ce                      ; bswap rsi
c4 e1 f9 6e c6                ; vmovq xmm0, rsi
48 b8 30 31 32 33 34 35 36 37 ; movabs rax, 0x3736353433323130  ; "01234567"
48 b9 38 39 61 62 63 64 65 66 ; movabs rcx, 0x6665646362613938  ; "89abcdef"
c4 e1 f9 6e d8                ; vmovq xmm3, rax
c4 e3 e1 22 d9 01             ; vpinsrq xmm3, xmm3, rcx, 1
b8 0f 0f 0f 0f                ; mov eax, 0x0f0f0f0f
c5 f9 6e d0                   ; vmovd xmm2, eax
c4 e2 79 58 d2                ; vpbroadcastd xmm2, xmm2
c5 f1 71 d0 04                ; vpsrlw xmm1, xmm0, 4
c5 f1 60 c0                   ; vpunpcklbw xmm0, xmm1, xmm0  ; high nibble first
c5 f9 db c2                   ; vpand xmm0, xmm0, xmm2
c4 e2 61 00 c0                ; vpshufb xmm0, xmm3, xmm0
c5 fa 7f 07                   ; vmovdqu xmmword ptr [rdi], xmm0
c3                            ; ret
```

## Traps

- 32-bit writes clear the upper half (`mov eax, edi`); 8 and 16-bit writes keep it and wait for the old value. Use `movzx`, or `xor` before `setcc`. `xor` changes the flags: put it before the `cmp`.
- `cmov` and `setcc` wait for both inputs. A branch that the CPU predicts is cheaper in latency; use `cmov` for data that looks random.
- `tzcnt` and `lzcnt` run as `bsf` and `bsr` on a CPU without BMI: no fault, other results. `pext` and `pdep` are microcode, many times slower, on AMD before Zen 3.
- AVX2 compares bytes signed. Unsigned `a <= b`: `vpminub` then `vpcmpeqb`.
- `vpshufb`, `vpackuswb`, `vpunpck*` work inside each 128-bit half. Cross it with `vpermq` or `vextracti128`.
