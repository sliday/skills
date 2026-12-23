# x86-64 bytes by hand

Read this when you write or read x86-64 machine code bytes without an assembler. Intel operand order (destination first).

`tests/test_c.sh` rebuilds every recipe line below and compares it, the opcode families, condition codes and nops with clang's assembler. Checked for encoding only: this reference holds no timing. For timing use `mc insn` on the target machine.

## Layout

`[legacy prefixes] [REX | VEX | EVEX] opcode [ModRM [SIB]] [disp 1/4] [imm 1/2/4/8]`, 15 bytes at most. Multi-byte disp and imm are little-endian.

Registers: rax=0 rcx=1 rdx=2 rbx=3 rsp=4 rbp=5 rsi=6 rdi=7 r8..r15=8..15. Note the order: c, d, b. The low 3 bits go in ModRM/SIB/opcode, bit 3 goes in REX.

- REX = `0100WRXB` (40..4f), directly before the opcode (after 66/f2/f3). W=64-bit operand, R extends ModRM.reg, X extends SIB.index, B extends ModRM.rm, SIB.base or the opcode register.
- ModRM = `mod<<6 | reg<<3 | rm`. mod 3 = register, 0 = [rm], 1 = [rm+disp8], 2 = [rm+disp32]. `/r` puts a register in reg, `/5` puts the opcode extension 5 there.
- SIB = `log2(scale)<<6 | index<<3 | base`, present when mod!=3 and rm=4.

| low 3 bits | in slot | means |
|---|---|---|
| 4 (rsp, r12) | rm, mod!=3 | a SIB follows, so [rsp] and [r12] cost one more byte (SIB 24) |
| 5 (rbp, r13) | rm, mod=0 | [rip+disp32], so [rbp] and [r13] need mod=1 disp8=0 |
| 4, REX.X=0 | SIB.index | no index. rsp can never be an index, r12 can |
| 5 | SIB.base, mod=0 | no base, disp32 follows |

Defaults: operand size is 32 bits, and a 32-bit write zeroes the upper half. 8-bit and 16-bit writes merge. 66 = 16-bit. push, pop, call, ret and near jumps are 64-bit with no REX.W. rip and branch displacements count from the END of the instruction.

## Recipe notation

`BYTES ; asm ; recipe`. In the recipe: two hex digits = a literal byte, `B8+3` = opcode plus register, `REX.WB` = REX with those bits set, `M3.0.1` = ModRM mod.reg.rm, `S3.1.0` = SIB scale-log2.index.base, `d8= d32=` displacement, `i8= i16= i32= i64=` immediate.

## Integer

```x86
b8 2a 00 00 00 ; mov eax, 42 ; B8+0 i32=42
48 c7 c0 ff ff ff ff ; mov rax, -1 ; REX.W C7 M3.0.0 i32=-1
49 b9 88 77 66 55 44 33 22 11 ; movabs r9, 0x1122334455667788 ; REX.WB B8+1 i64=0x1122334455667788
48 89 d8 ; mov rax, rbx ; REX.W 89 M3.3.0
41 89 f8 ; mov r8d, edi ; REX.B 89 M3.7.0
31 c0 ; xor eax, eax ; 31 M3.0.0
48 01 d8 ; add rax, rbx ; REX.W 01 M3.3.0
48 83 c4 10 ; add rsp, 16 ; REX.W 83 M3.0.4 i8=16
48 81 ec 80 00 00 00 ; sub rsp, 128 ; REX.W 81 M3.5.4 i32=128
48 83 c4 80 ; add rsp, -128 ; REX.W 83 M3.0.4 i8=-128
3d e8 03 00 00 ; cmp eax, 1000 ; 3D i32=1000
81 f9 e8 03 00 00 ; cmp ecx, 1000 ; 81 M3.7.1 i32=1000
48 85 ff ; test rdi, rdi ; REX.W 85 M3.7.7
a8 01 ; test al, 1 ; A8 i8=1
ff c1 ; inc ecx ; FF M3.0.1
48 ff ce ; dec rsi ; REX.W FF M3.1.6
48 f7 d8 ; neg rax ; REX.W F7 M3.3.0
48 f7 d0 ; not rax ; REX.W F7 M3.2.0
48 f7 e1 ; mul rcx ; REX.W F7 M3.4.1
48 f7 f1 ; div rcx ; REX.W F7 M3.6.1
48 99 ; cqo ; REX.W 99
48 0f af c1 ; imul rax, rcx ; REX.W 0F AF M3.0.1
6b c1 0a ; imul eax, ecx, 10 ; 6B M3.0.1 i8=10
48 c1 e0 03 ; shl rax, 3 ; REX.W C1 M3.4.0 i8=3
d1 e8 ; shr eax, 1 ; D1 M3.5.0
48 d3 fa ; sar rdx, cl ; REX.W D3 M3.7.2
c1 c1 0d ; rol ecx, 13 ; C1 M3.0.1 i8=13
48 0f c8 ; bswap rax ; REX.W 0F C8+0
0f bd c1 ; bsr eax, ecx ; 0F BD M3.0.1
f3 48 0f b8 c1 ; popcnt rax, rcx ; F3 REX.W 0F B8 M3.0.1
f3 48 0f bc c1 ; tzcnt rax, rcx ; F3 REX.W 0F BC M3.0.1
f3 48 0f bd c1 ; lzcnt rax, rcx ; F3 REX.W 0F BD M3.0.1
0f ba e0 05 ; bt eax, 5 ; 0F BA M3.4.0 i8=5
0f 94 c0 ; sete al ; 0F 94 M3.0.0
40 0f 94 c6 ; sete sil ; REX 0F 94 M3.0.6
0f 4c c1 ; cmovl eax, ecx ; 0F 4C M3.0.1
0f b6 c1 ; movzx eax, cl ; 0F B6 M3.0.1
48 63 c1 ; movsxd rax, ecx ; REX.W 63 M3.0.1
53 ; push rbx ; 50+3
41 5c ; pop r12 ; REX.B 58+4
```

ALU family, n = add 0, or 1, adc 2, sbb 3, and 4, sub 5, xor 6, cmp 7: `n*8+1` = r/m,r ; `n*8+3` = r,r/m ; `n*8+5` = eax,imm32 ; `83 /n ib` ; `81 /n id`. Byte versions use the opcode minus 1 (and `80 /n ib`). Shift family `/n`: rol 0, ror 1, shl 4, shr 5, sar 7. F7 `/n`: test 0, not 2, neg 3, mul 4, imul 5, div 6, idiv 7.

Condition codes (add to 70 short jcc, 0F 80 near jcc, 0F 90 setcc, 0F 40 cmovcc): o=0 no=1 b/c=2 ae/nc=3 e/z=4 ne/nz=5 be=6 a=7 s=8 ns=9 p=a np=b l=c ge=d le=e g=f. Invert = flip bit 0.

## Memory operands

```x86
8b 07 ; mov eax, dword ptr [rdi] ; 8B M0.0.7
48 8b 47 08 ; mov rax, qword ptr [rdi + 8] ; REX.W 8B M1.0.7 d8=8
48 8b 87 00 02 00 00 ; mov rax, qword ptr [rdi + 512] ; REX.W 8B M2.0.7 d32=512
48 8b 44 24 08 ; mov rax, qword ptr [rsp + 8] ; REX.W 8B M1.0.4 S0.4.4 d8=8
49 8b 04 24 ; mov rax, qword ptr [r12] ; REX.WB 8B M0.0.4 S0.4.4
48 8b 45 00 ; mov rax, qword ptr [rbp] ; REX.W 8B M1.0.5 d8=0
49 8b 45 00 ; mov rax, qword ptr [r13] ; REX.WB 8B M1.0.5 d8=0
48 8b 04 cf ; mov rax, qword ptr [rdi + 8*rcx] ; REX.W 8B M0.0.4 S3.1.7
4f 8b 4c 9a 10 ; mov r9, qword ptr [r10 + 4*r11 + 16] ; REX.WRXB 8B M1.1.4 S2.3.2 d8=16
48 8d 04 8d 40 00 00 00 ; lea rax, [4*rcx + 64] ; REX.W 8D M0.0.4 S2.1.5 d32=64
48 8d 05 10 00 00 00 ; lea rax, [rip + 16] ; REX.W 8D M0.0.5 d32=16
8d 04 7f ; lea eax, [rdi + 2*rdi] ; 8D M0.0.4 S1.7.7
48 89 07 ; mov qword ptr [rdi], rax ; REX.W 89 M0.0.7
88 07 ; mov byte ptr [rdi], al ; 88 M0.0.7
40 88 37 ; mov byte ptr [rdi], sil ; REX 88 M0.6.7
66 89 07 ; mov word ptr [rdi], ax ; 66 89 M0.0.7
c7 07 01 00 00 00 ; mov dword ptr [rdi], 1 ; C7 M0.0.7 i32=1
66 c7 07 01 00 ; mov word ptr [rdi], 1 ; 66 C7 M0.0.7 i16=1
0f b6 04 0f ; movzx eax, byte ptr [rdi + rcx] ; 0F B6 M0.0.4 S0.1.7
f0 48 0f c1 07 ; lock xadd qword ptr [rdi], rax ; F0 REX.W 0F C1 M0.0.7
f0 48 0f b1 0f ; lock cmpxchg qword ptr [rdi], rcx ; F0 REX.W 0F B1 M0.1.7
f3 a4 ; rep movsb ; F3 A4
64 48 8b 04 25 00 00 00 00 ; mov rax, qword ptr fs:[0] ; 64 REX.W 8B M0.0.4 S0.4.5 d32=0
```

## Control flow

```x86
eb 0e ; jmp .+16 ; EB d8=14
75 f2 ; jne .-12 ; 75 d8=-14
0f 84 fa 0f 00 00 ; je .+4096 ; 0F 84 d32=4090
e9 fb 0f 00 00 ; jmp .+4096 ; E9 d32=4091
e8 fb 0f 00 00 ; call .+4096 ; E8 d32=4091
ff e0 ; jmp rax ; FF M3.4.0
ff 15 10 00 00 00 ; call qword ptr [rip + 16] ; FF M0.2.5 d32=16
c3 ; ret ; C3
0f 05 ; syscall ; 0F 05
cc ; int3 ; CC
0f 0b ; ud2 ; 0F 0B
f3 0f 1e fa ; endbr64 ; F3 0F 1E FA
f3 90 ; pause ; F3 90
0f 31 ; rdtsc ; 0F 31
0f a2 ; cpuid ; 0F A2
```

`.+N` counts from the start of the instruction, so rel = N - length: 2 bytes for short jumps, 5 for jmp/call rel32, 6 for jcc rel32. rel8 reaches -128..127 from the end.

Multi-byte nops for loop alignment: `90`, `66 90`, `0f 1f 00`, `0f 1f 40 00`, `0f 1f 44 00 00`, `66 0f 1f 44 00 00`, `0f 1f 80` + 4 zero bytes, `0f 1f 84 00` + 4 zero bytes.

## SSE

Mandatory prefix picks the type, it precedes REX: none = ps, 66 = pd/integer, F3 = ss, F2 = sd. reg = destination, except: stores (opcodes 11, 13, 17, 29, 2B, 7F, D6, E7), xmm to GPR or memory (66 0F 7E, 66 0F 3A 14..17), and shifts by immediate (66 0F 71/72/73), where reg is an opcode extension and rm is the register shifted.

```x86
0f 28 c1 ; movaps xmm0, xmm1 ; 0F 28 M3.0.1
0f 10 07 ; movups xmm0, xmmword ptr [rdi] ; 0F 10 M0.0.7
0f 11 07 ; movups xmmword ptr [rdi], xmm0 ; 0F 11 M0.0.7
f3 0f 6f 06 ; movdqu xmm0, xmmword ptr [rsi] ; F3 0F 6F M0.0.6
f3 0f 10 07 ; movss xmm0, dword ptr [rdi] ; F3 0F 10 M0.0.7
66 48 0f 6e c0 ; movq xmm0, rax ; 66 REX.W 0F 6E M3.0.0
66 48 0f 7e c0 ; movq rax, xmm0 ; 66 REX.W 0F 7E M3.0.0
0f 58 c1 ; addps xmm0, xmm1 ; 0F 58 M3.0.1
f2 0f 58 c1 ; addsd xmm0, xmm1 ; F2 0F 58 M3.0.1
f3 44 0f 59 c1 ; mulss xmm8, xmm1 ; F3 REX.R 0F 59 M3.0.1
f2 0f 5e c1 ; divsd xmm0, xmm1 ; F2 0F 5E M3.0.1
f2 0f 51 c0 ; sqrtsd xmm0, xmm0 ; F2 0F 51 M3.0.0
66 0f 2e c1 ; ucomisd xmm0, xmm1 ; 66 0F 2E M3.0.1
f2 48 0f 2a c0 ; cvtsi2sd xmm0, rax ; F2 REX.W 0F 2A M3.0.0
f2 48 0f 2c c0 ; cvttsd2si rax, xmm0 ; F2 REX.W 0F 2C M3.0.0
0f 57 c0 ; xorps xmm0, xmm0 ; 0F 57 M3.0.0
66 0f ef c1 ; pxor xmm0, xmm1 ; 66 0F EF M3.0.1
66 0f fe c1 ; paddd xmm0, xmm1 ; 66 0F FE M3.0.1
66 0f 74 c1 ; pcmpeqb xmm0, xmm1 ; 66 0F 74 M3.0.1
66 0f d7 c0 ; pmovmskb eax, xmm0 ; 66 0F D7 M3.0.0
66 0f 70 c1 1b ; pshufd xmm0, xmm1, 0x1b ; 66 0F 70 M3.0.1 i8=0x1b
66 0f 38 00 c1 ; pshufb xmm0, xmm1 ; 66 0F 38 00 M3.0.1
66 0f 73 db 04 ; psrldq xmm3, 4 ; 66 0F 73 M3.3.3 i8=4
66 0f 72 f3 04 ; pslld xmm3, 4 ; 66 0F 72 M3.6.3 i8=4
66 0f 3a 16 d8 01 ; pextrd eax, xmm3, 1 ; 66 0F 3A 16 M3.3.0 i8=1
66 0f e7 1f ; movntdq xmmword ptr [rdi], xmm3 ; 66 0F E7 M0.3.7
```

## VEX (AVX, AVX2, FMA, BMI)

VEX replaces REX, the 66/F3/F2 prefix and the 0F escape bytes. R, X, B and vvvv are stored INVERTED.

- 2 bytes: `C5`, `~R ~vvvv L pp`. Only for map 0F, W=0, X=0, B=0.
- 3 bytes: `C4`, `~R ~X ~B mmmmm`, `W ~vvvv L pp`.
- mmmmm: 1 = 0F, 2 = 0F38, 3 = 0F3A. pp: 0 none, 1 = 66, 2 = F3, 3 = F2. L: 0 = xmm or scalar, 1 = ymm. vvvv = first source, must be 1111 (v=0 here) when the instruction has none. In a shift by immediate vvvv is the destination.

The recipe writes plain register numbers and true values. The builder inverts.

```x86
c5 f4 58 c2 ; vaddps ymm0, ymm1, ymm2 ; VEX2(v=1,L=1) 58 M3.0.2
c5 f5 fe c2 ; vpaddd ymm0, ymm1, ymm2 ; VEX2(v=1,L=1,pp=1) FE M3.0.2
c5 fe 6f 07 ; vmovdqu ymm0, ymmword ptr [rdi] ; VEX2(L=1,pp=2) 6F M0.0.7
c5 fe 7f 07 ; vmovdqu ymmword ptr [rdi], ymm0 ; VEX2(L=1,pp=2) 7F M0.0.7
c5 f9 ef c0 ; vpxor xmm0, xmm0, xmm0 ; VEX2(pp=1) EF M3.0.0
c5 fd 74 07 ; vpcmpeqb ymm0, ymm0, ymmword ptr [rdi] ; VEX2(L=1,pp=1) 74 M0.0.7
c5 fd d7 c0 ; vpmovmskb eax, ymm0 ; VEX2(L=1,pp=1) D7 M3.0.0
c5 33 58 c2 ; vaddsd xmm8, xmm9, xmm2 ; VEX2(R=1,v=9,pp=3) 58 M3.0.2
c4 c1 74 5c c2 ; vsubps ymm0, ymm1, ymm10 ; VEX3(B=1,m=1,v=1,L=1) 5C M3.0.2
c4 e2 75 b8 c2 ; vfmadd231ps ymm0, ymm1, ymm2 ; VEX3(m=2,v=1,L=1,pp=1) B8 M3.0.2
c4 e2 f5 b8 c2 ; vfmadd231pd ymm0, ymm1, ymm2 ; VEX3(m=2,W=1,v=1,L=1,pp=1) B8 M3.0.2
c4 e2 7d 58 c1 ; vpbroadcastd ymm0, xmm1 ; VEX3(m=2,L=1,pp=1) 58 M3.0.1
c4 e2 75 00 c2 ; vpshufb ymm0, ymm1, ymm2 ; VEX3(m=2,v=1,L=1,pp=1) 00 M3.0.2
c4 e3 75 46 c2 31 ; vperm2i128 ymm0, ymm1, ymm2, 0x31 ; VEX3(m=3,v=1,L=1,pp=1) 46 M3.0.2 i8=0x31
c4 e3 7d 39 c8 01 ; vextracti128 xmm0, ymm1, 1 ; VEX3(m=3,L=1,pp=1) 39 M3.1.0 i8=1
c5 ed 72 d3 04 ; vpsrld ymm2, ymm3, 4 ; VEX2(v=2,L=1,pp=1) 72 M3.2.3 i8=4
c5 f8 77 ; vzeroupper ; VEX2() 77
c4 e2 70 f2 c2 ; andn eax, ecx, edx ; VEX3(m=2,v=1) F2 M3.0.2
c4 e2 f2 f5 c2 ; pext rax, rcx, rdx ; VEX3(m=2,W=1,v=1,pp=2) F5 M3.0.2
c4 e2 f3 f6 c6 ; mulx rax, rcx, rsi ; VEX3(m=2,W=1,v=1,pp=3) F6 M3.0.6
c4 e2 e9 f7 c1 ; shlx rax, rcx, rdx ; VEX3(m=2,W=1,v=2,pp=1) F7 M3.0.1
```

## EVEX outline (AVX-512)

`62`, P0 = `~R ~X ~B ~R' 0 mmm`, P1 = `W ~vvvv 1 pp`, P2 = `z LL b ~V' aaa`, opcode, ModRM. LL: 0 = 128, 1 = 256, 2 = 512. aaa = mask register, z = zeroing, b = broadcast or rounding. Register bit 4 is R' for reg, V' for vvvv, and X for a register rm. disp8 is scaled by N = the bytes the memory operand reads: the full vector, half of it for a widening load, one element for a scalar or a broadcast.

```x86
62 f1 74 48 58 c2 ; vaddps zmm0, zmm1, zmm2 ; EVEX(m=1,v=1,LL=2) 58 M3.0.2
62 a1 74 40 58 c2 ; vaddps zmm16, zmm17, zmm18 ; EVEX(X=1,R2=1,m=1,v=1,V2=1,LL=2) 58 M3.0.2
62 f1 75 c9 fe c2 ; vpaddd zmm0 {k1} {z}, zmm1, zmm2 ; EVEX(m=1,v=1,LL=2,pp=1,a=1,z=1) FE M3.0.2
62 f1 74 58 58 07 ; vaddps zmm0, zmm1, dword ptr [rdi]{1to16} ; EVEX(m=1,v=1,LL=2,b=1) 58 M0.0.7
62 f1 fe 48 6f 47 01 ; vmovdqu64 zmm0, zmmword ptr [rdi + 64] ; EVEX(m=1,W=1,LL=2,pp=2) 6F M1.0.7 d8=1
62 f1 fe 48 6f 87 08 00 00 00 ; vmovdqu64 zmm0, zmmword ptr [rdi + 8] ; EVEX(m=1,W=1,LL=2,pp=2) 6F M2.0.7 d32=8
62 e1 7e 08 10 47 01 ; vmovss xmm16, dword ptr [rdi + 4] ; EVEX(R2=1,m=1,pp=2) 10 M1.0.7 d8=1
62 f1 7c 48 5a 47 01 ; vcvtps2pd zmm0, ymmword ptr [rdi + 32] ; EVEX(m=1,LL=2) 5A M1.0.7 d8=1
```

(R2 and V2 are R' and V'.)

## Same meaning, two encodings

Assemblers pick one. Both decode to the same text, so a round trip can change bytes and still be right. clang also swaps the sources of a commutative VEX op to fit the 2-byte prefix: `vaddps ymm0, ymm1, ymm10` becomes `c5 ac 58 c1`, which decodes with the sources swapped.

```x86-alt
48 8b c3 ; mov rax, rbx ; REX.W 8B M3.0.3
48 03 c3 ; add rax, rbx ; REX.W 03 M3.0.3
48 81 c4 10 00 00 00 ; add rsp, 16 ; REX.W 81 M3.0.4 i32=16
c4 e1 74 58 c2 ; vaddps ymm0, ymm1, ymm2 ; VEX3(m=1,v=1,L=1) 58 M3.0.2
```

## Drills: the bytes you will get wrong

Format: want ; right ; wrong ; what the wrong bytes are.

```x86-drill
mov rax, rbx ; 48 89 d8 ; 48 89 c3 ; mov rbx, rax
mov rax, rbx ; 48 89 d8 ; 89 d8 ; mov eax, ebx
mov rax, qword ptr [rbp] ; 48 8b 45 00 ; 48 8b 05 00 00 00 00 ; mov rax, qword ptr [rip]
mov byte ptr [rdi], sil ; 40 88 37 ; 88 37 ; mov byte ptr [rdi], dh
sub rsp, 128 ; 48 81 ec 80 00 00 00 ; 48 83 ec 80 ; sub rsp, -128
jne .-12 ; 75 f2 ; 75 f4 ; jne .-10
movq xmm0, rax ; 66 48 0f 6e c0 ; 48 66 0f 6e c0 ; movd xmm0, eax
tzcnt eax, ecx ; f3 0f bc c1 ; 0f bc c1 ; bsf eax, ecx
vaddps ymm0, ymm1, ymm2 ; c5 f4 58 c2 ; c5 8c 58 c2 ; vaddps ymm0, ymm14, ymm2
```

- `89 /r` stores reg into rm: the destination is in the LOW bits. `8B /r` is the other way round.
- 83 sign-extends its imm8, so 128 does not fit. `add rsp, -128` does.
- spl, bpl, sil, dil need some REX, even an empty `40`. Without it codes 4..7 mean ah, ch, dh, bh.
- A REX that is not directly before the opcode is dropped with no fault.
- tzcnt and lzcnt without F3, or on a CPU without BMI, run as bsf and bsr with no fault: on a Nehalem model (`scripts/x86-vm.sh -cpu Nehalem`) `lzcnt` of 16 gave 4, not 27, and `tzcnt` of 0 kept the old register. Check CPUID or `mc audit --baseline`.
- Size: 32-bit ops save the REX byte (`xor eax, eax` is 2 bytes, `mov rax, 0` is 7). r8-r15 cost a REX. As a base, rsp and r12 also cost a SIB, rbp and r13 a disp8 if there is no displacement.

## Worked function: u64 sum(const u32 *p, u64 n), SysV

```x86-run-sum
00 31 c0 ; xor eax, eax
02 48 85 f6 ; test rsi, rsi
05 74 0e ; je .+16
07 8b 17 ; mov edx, dword ptr [rdi]
09 48 01 d0 ; add rax, rdx
0c 48 83 c7 04 ; add rdi, 4
10 48 ff ce ; dec rsi
13 75 f2 ; jne .-12
15 c3 ; ret
```

je at 05 ends at 07, target 15: rel = 0x0e. jne at 13 ends at 15, target 07: -14 = f2. Win64 passes the arguments in rcx and rdx instead, and rdx would need saving from the `mov edx` above.
