// size_t first_escape(const uint8_t *p, size_t n)
// Index of the first byte that is < 0x20, '"' or '\\'; n if there is none.
//
//   x0 p, x1 n -> x0.  Leaf, no stack. Clobbers x0, x2-x6, v0-v7, v28-v31, flags (all caller-saved).
//   Needs FEAT_SHA3 (bcax): every Apple Silicon Mac has it.
//   Reads up to 63 bytes outside [p, p+n), always inside a 16 KB page that holds string bytes.
//
// State: one bit per byte, 64 bytes = one x register. Answer = min(ctz(mask), n).
//   c = (x == 0x5c)                        ff where backslash
//   d = 2 ^ (x & ~c)        one bcax       backslash -> 2, '"' -> 0x20, 0x00-0x1f stay below 0x20
//   bad  <=>  d < 33                       three classes, three instructions
// Strings of 1 to 63 bytes take one data-dependent branch: is there a hit? The caller asks the
// same question next. Length and hit position cost no miss.
//
// Registers: v28 = 2, v29 = 33, v30 = 0x5c, v31 = 1,2,4..128 twice (bit of each lane)
//   x2 table, x3 loop cursor, x4 start of the last 64 bytes,
//   x5 mask, then index, x6 scratch
// Loop floor: 13 SIMD instructions / 4 pipes = 3.25 cycles per 64 bytes; measured 3.27 (M4 Max P core)

.macro LOAD64 base              // v0-v3 = 64 bytes
    ldp     q0, q1, [\base]
    ldp     q2, q3, [\base, #32]
.endm
.macro CLASSIFY                 // v0-v3 -> d values in v4-v7
    cmeq    v4.16b, v0.16b, v30.16b
    cmeq    v5.16b, v1.16b, v30.16b
    cmeq    v6.16b, v2.16b, v30.16b
    cmeq    v7.16b, v3.16b, v30.16b
    bcax    v4.16b, v28.16b, v0.16b, v4.16b
    bcax    v5.16b, v28.16b, v1.16b, v5.16b
    bcax    v6.16b, v28.16b, v2.16b, v6.16b
    bcax    v7.16b, v28.16b, v3.16b, v7.16b
.endm
.macro MASK64                   // v4-v7 -> x5, bit 63 = byte 0 (reversed, ready for clz)
    cmhi    v4.16b, v29.16b, v4.16b
    cmhi    v5.16b, v29.16b, v5.16b
    cmhi    v6.16b, v29.16b, v6.16b
    cmhi    v7.16b, v29.16b, v7.16b
    and     v4.16b, v4.16b, v31.16b
    and     v5.16b, v5.16b, v31.16b
    and     v6.16b, v6.16b, v31.16b
    and     v7.16b, v7.16b, v31.16b
    addp    v4.16b, v4.16b, v5.16b
    addp    v6.16b, v6.16b, v7.16b
    addp    v4.16b, v4.16b, v6.16b
    addp    v4.16b, v4.16b, v4.16b
    fmov    x5, d4
    rbit    x5, x5
.endm

.section __TEXT,__text,regular,pure_instructions
.globl _first_escape
.p2align 7
_first_escape:
    adr     x2, L_const
    ldp     q28, q29, [x2]
    ldp     q30, q31, [x2, #32]
    cbz     x1, L_clean             // p may be NULL or one past a mapping
    add     x6, x0, #63
    eor     x6, x6, x0
    tbnz    x6, #14, L_page         // would the 64-byte load enter the next 16 KB page?
L_first:
    LOAD64  x0
    CLASSIFY
    MASK64
    cmp     x1, #64
    b.hi    L_long
    clz     x5, x5                  // 64 if these 64 bytes are clean
    cmp     x5, x1
    b.lo    L_hit0                  // hit inside the string
L_clean:                            // n comes from x1, so the caller need not wait for the mask
    mov     x0, x1
    ret
L_hit1:
    clz     x5, x5
L_hit0:
    mov     x0, x5
    ret
L_long:                             // n > 64
    cbnz    x5, L_hit1
    add     x4, x0, x1
    sub     x4, x4, #64             // the last 64 bytes; overlap with clean bytes is harmless
    add     x3, x0, #64
    cmp     x3, x4
    b.hs    L_last
L_loop:
    LOAD64  x3
    CLASSIFY
    umin    v4.16b, v4.16b, v5.16b
    umin    v6.16b, v6.16b, v7.16b
    umin    v4.16b, v4.16b, v6.16b
    uminv   b4, v4.16b
    fmov    w6, s4
    cmp     w6, #33
    b.lo    L_hit
    add     x3, x3, #64
    cmp     x3, x4
    b.lo    L_loop
L_last:
    mov     x3, x4
L_hit:
    LOAD64  x3
    CLASSIFY
    MASK64
    cbz     x5, L_clean             // only the last block can be clean
    clz     x5, x5
    sub     x0, x3, x0
    add     x0, x0, x5
    ret
L_page:                             // p + 63 is in the next page
    cmp     x1, #64
    b.hs    L_first                 // the string itself goes there
    add     x3, x0, x1              // read the 64 bytes that end at the last byte
    sub     x3, x3, #64
    LOAD64  x3
    CLASSIFY
    MASK64
    neg     x6, x1
    lsl     x5, x5, x6              // drop the 64 - n bytes before p
    clz     x5, x5
    cmp     x5, x1
    csel    x0, x5, x1, lo
    ret
.p2align 6
L_const:
    .quad 0x0202020202020202, 0x0202020202020202
    .quad 0x2121212121212121, 0x2121212121212121
    .quad 0x5c5c5c5c5c5c5c5c, 0x5c5c5c5c5c5c5c5c
    .quad 0x8040201008040201, 0x8040201008040201
