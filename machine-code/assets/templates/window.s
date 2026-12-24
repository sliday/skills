// TITLE: a macOS window whose pixels are yours. AppKit shell, IOSurface swap chain, display link, NEON fill.
//   ./TITLE                         run it (space pauses; q, Esc or Cmd-Q quits)
//   ./TITLE --shot OUT.bmp W H N    draw N frames with no window, save the last: look at the picture
//   ./TITLE --live                  open the window, count 600 real display ticks: rate, late refreshes, worst interval (exit 3 if the screen sleeps)
// Edit three places: `frame` (pixels), `key` (input), G_ (your state).
.macro LA r, s
  adrp \r, \s@PAGE
  add  \r, \r, \s@PAGEOFF
.endm
.macro GOT r, s                   // address of an imported symbol; one more ldr gives its value
  adrp \r, \s@GOTPAGE
  ldr  \r, [\r, \s@GOTPAGEOFF]
.endm
.macro ENTER
  stp x29, x30, [sp, #-96]!
  mov x29, sp
  stp x19, x20, [sp, #16]
  stp x21, x22, [sp, #32]
  stp x23, x24, [sp, #48]
  stp x25, x26, [sp, #64]
  stp d8, d9, [sp, #80]
.endm
.macro LEAVE
  ldp x19, x20, [sp, #16]
  ldp x21, x22, [sp, #32]
  ldp x23, x24, [sp, #48]
  ldp x25, x26, [sp, #64]
  ldp d8, d9, [sp, #80]
  ldp x29, x30, [sp], #96
  ret
.endm

.equ G_N,     0                   // frame number
.equ G_KEY,   4                   // last virtual key code
.equ V_VIEW,  8
.equ V_WIN,   16
.equ V_IDX,   48
.equ V_LIVE,  52                  // ticks left in --live, 0 = normal
.equ V_W,     56
.equ V_H,     60
.equ V_T0,    64
.equ V_WORST, 72                  // worst frame, 24 MHz or 1 GHz counter ticks
.equ G_PAUSE, 80                  // 1 = G_N stands still
.equ V_LATE,  88                  // refreshes that came late, and the longest interval in s
.equ V_GAP,   96
.equ V_LAST,  104
.equ V_DUR,   112                 // seconds per refresh, from the display link
.equ V_SURF,  120                 // 4 surfaces: the window server may hold two and a late one; with 3 a busy Mac misses refreshes
.equ V_SIZE,  152

.text
.globl _main, _G                  // _G is exported so that a test library can find it with dlsym
.p2align 4
// ---------------------------------------------------------------- your program
// frame(x0 BGRA pixels, x1 stride bytes, w2 width, w3 height). Leaf. May read past nothing: rows are 64-byte padded.
frame:
  LA  x8, _G
  ldr w9, [x8, #G_N]
  ldr w10, [x8, #G_PAUSE]
  eor w10, w10, #1
  add w10, w9, w10
  str w10, [x8, #G_N]
  LA  x10, ramp
  ldr q0, [x10]                   // x = 0 1 2 3
  movi v1.4s, #4
  dup v2.4s, w9                   // t
  movi v7.4s, #255, lsl #24       // opaque
  mov w11, #0
1: dup v3.4s, w11                 // y
  add v3.4s, v3.4s, v2.4s
  mov v4.16b, v0.16b
  mov x12, x0
  mov w13, w2
2: eor v5.16b, v4.16b, v3.16b     // one pixel = x ^ (y + t) in blue, half of it in green
  movi v6.4s, #255
  and v5.16b, v5.16b, v6.16b
  ushr v6.4s, v5.4s, #1
  sli v5.4s, v6.4s, #8
  orr v5.16b, v5.16b, v7.16b
  str q5, [x12], #16
  add v4.4s, v4.4s, v1.4s
  subs w13, w13, #4
  b.gt 2b
  add x0, x0, x1
  add w11, w11, #1
  cmp w11, w3
  b.lo 1b
  ret

// key(w0 virtual key code). Called on the main thread, between frames.
key:
  LA  x8, _G
  str w0, [x8, #G_KEY]
  cmp w0, #49                     // space
  b.eq 2f
  cmp w0, #53                     // Esc
  ccmp w0, #12, #4, ne            // q
  b.ne 1f
  mov w0, #0
  b   _exit
2: ldr w9, [x8, #G_PAUSE]
  eor w9, w9, #1
  str w9, [x8, #G_PAUSE]
1: ret

// ---------------------------------------------------------------- shell
_main:
  ENTER
  mov x19, x0
  mov x20, x1
  LA  x25, _G
  cmp w19, #2
  b.lt 1f
  ldr x0, [x20, #8]
  LA  x1, a_shot
  bl  _strcmp
  cbz w0, shot
  ldr x0, [x20, #8]
  LA  x1, a_live
  bl  _strcmp
  mov w9, #660                    // 60 ticks to settle, 600 to measure
  cmp w0, #0
  csel w9, w9, wzr, eq
  str w9, [x25, #V_LIVE]
  cbnz w0, 1f
  mov w0, #14                     // SIGALRM: a locked or sleeping screen gives no ticks at all
  LA  x1, asleep
  bl  _signal
  mov w0, #30
  bl  _alarm
1: bl  _objc_autoreleasePoolPush
  GOT x0, _OBJC_CLASS_$_NSApplication
  bl  _objc_msgSend$sharedApplication
  mov x19, x0
  mov x2, #0
  bl  "_objc_msgSend$setActivationPolicy:"
  GOT x0, _OBJC_CLASS_$_NSView    // class McView : NSView
  LA  x1, c_name
  mov x2, #0
  bl  _objc_allocateClassPair
  mov x21, x0
  LA  x22, methods
2: ldr x0, [x22]
  cbz x0, 3f
  bl  _sel_registerName
  mov x1, x0
  ldp x2, x3, [x22, #8]
  mov x0, x21
  bl  _class_addMethod
  add x22, x22, #24
  b   2b
3: mov x0, x21
  bl  _objc_registerClassPair
  mov x0, x21
  bl  _objc_alloc
  bl  rect
  bl  "_objc_msgSend$initWithFrame:"
  mov x23, x0
  str x23, [x25, #V_VIEW]
  mov w2, #1
  bl  "_objc_msgSend$setWantsLayer:"
  GOT x0, _OBJC_CLASS_$_NSWindow
  bl  _objc_alloc
  bl  rect
  mov x2, #15                     // titled | closable | miniaturizable | resizable
  mov x3, #2                      // buffered
  mov w4, #0
  bl  "_objc_msgSend$initWithContentRect:styleMask:backing:defer:"
  mov x24, x0
  str x24, [x25, #V_WIN]
  LA  x2, cf_title
  bl  "_objc_msgSend$setTitle:"
  mov x0, x24
  mov x2, x23
  bl  "_objc_msgSend$setContentView:"
  mov x0, x24
  mov x2, x23
  bl  "_objc_msgSend$makeFirstResponder:"
  mov x0, x24
  bl  _objc_msgSend$center
  mov x0, x19
  mov x2, x23
  bl  "_objc_msgSend$setDelegate:"
  GOT x0, _OBJC_CLASS_$_NSMenu    // one menu item: Cmd-Q
  bl  _objc_opt_new
  mov x20, x0
  GOT x0, _OBJC_CLASS_$_NSMenu
  bl  _objc_opt_new
  mov x21, x0
  LA  x0, s_terminate
  bl  _sel_registerName
  mov x3, x0
  mov x0, x21
  LA  x2, cf_quit
  LA  x4, cf_q
  bl  "_objc_msgSend$addItemWithTitle:action:keyEquivalent:"
  GOT x0, _OBJC_CLASS_$_NSMenuItem
  bl  _objc_opt_new
  mov x22, x0
  mov x2, x21
  bl  "_objc_msgSend$setSubmenu:"
  mov x0, x20
  mov x2, x22
  bl  "_objc_msgSend$addItem:"
  mov x0, x19
  mov x2, x20
  bl  "_objc_msgSend$setMainMenu:"
  mov x0, x24
  mov x2, #0
  bl  "_objc_msgSend$makeKeyAndOrderFront:"
  LA  x0, s_tick
  bl  _sel_registerName
  mov x3, x0
  mov x0, x23
  mov x2, x23
  bl  "_objc_msgSend$displayLinkWithTarget:selector:"   // macOS 14+
  mov x22, x0
  GOT x0, _OBJC_CLASS_$_NSScreen
  bl  _objc_msgSend$mainScreen
  bl  _objc_msgSend$maximumFramesPerSecond
  mov w9, #60                     // min 60 (or the screen's own maximum), max and preferred = what the screen can do
  cmp w0, #0
  csel w0, w0, w9, gt
  cmp w0, w9
  csel w9, w0, w9, lt
  scvtf s0, w9
  scvtf s1, w0
  fmov s2, s1
  mov x0, x22
  bl  "_objc_msgSend$setPreferredFrameRateRange:"
  GOT x0, _OBJC_CLASS_$_NSRunLoop
  bl  _objc_msgSend$mainRunLoop
  mov x2, x0
  GOT x3, _NSRunLoopCommonModes
  ldr x3, [x3]
  mov x0, x22
  bl  "_objc_msgSend$addToRunLoop:forMode:"
  mov x0, x19
  mov w2, #1
  bl  "_objc_msgSend$activateIgnoringOtherApps:"
  mov x0, x19
  bl  _objc_msgSend$run
  mov w0, #0
  LEAVE

rect:                             // {0, 0, 960, 640}: a CGRect travels in d0-d3
  movi d0, #0
  movi d1, #0
  movz x9, #0x408e, lsl #48       // 960.0
  fmov d2, x9
  movz x9, #0x4084, lsl #48       // 640.0
  fmov d3, x9
  ret
m_yes:
  mov w0, #1
  ret
m_key:                            // keyDown:(x2 event)
  stp x29, x30, [sp, #-32]!
  mov x29, sp
  str x19, [sp, #16]
  mov x19, x2
  mov x0, x2
  bl  _objc_msgSend$isARepeat     // drop this check if a held key should repeat
  tbnz w0, #0, 1f
  mov x0, x19
  bl  _objc_msgSend$keyCode
  and w0, w0, #0xffff
  bl  key
1: ldr x19, [sp, #16]
  ldp x29, x30, [sp], #32
  ret

m_tick:                           // tick:(x2 display link)
  ENTER
  LA  x25, _G
  mov x21, x2
  mov x0, x2
  bl  _objc_msgSend$duration
  str d0, [x25, #V_DUR]
  mov x0, x21
  bl  _objc_msgSend$timestamp
  fmov d9, d0
  ldr x0, [x25, #V_WIN]
  bl  _objc_msgSend$backingScaleFactor
  fmov d8, d0
  ldr x0, [x25, #V_VIEW]
  bl  _objc_msgSend$bounds
  fmul d2, d2, d8
  fmul d3, d3, d8
  fcvtzs w19, d2
  fcvtzs w20, d3
  mov w9, #16
  cmp w19, w9
  csel w19, w19, w9, gt
  cmp w20, w9
  csel w20, w20, w9, gt
  ldp w9, w10, [x25, #V_W]
  cmp w9, w19
  ccmp w10, w20, #0, eq
  b.eq 1f
  stp w19, w20, [x25, #V_W]
  bl  surfaces
1: isb
  mrs x22, cntvct_el0
  mov w23, #4                     // take a surface the window server is not reading
2: ldr w9, [x25, #V_IDX]
  add w9, w9, #1
  cmp w9, #4
  csel w9, w9, wzr, ne
  str w9, [x25, #V_IDX]
  add x10, x25, #V_SURF
  ldr x24, [x10, w9, uxtw #3]
  cbz x24, 9f                     // no memory for a surface: skip the frame
  mov x0, x24
  bl  _IOSurfaceIsInUse
  cbz w0, 3f
  subs w23, w23, #1
  b.ne 2b
3: mov x0, x24
  mov w1, #0
  mov x2, #0
  bl  _IOSurfaceLock
  mov x0, x24
  bl  _IOSurfaceGetBaseAddress
  mov x26, x0
  mov x0, x24
  bl  _IOSurfaceGetBytesPerRow
  mov x1, x0
  mov x0, x26
  mov w2, w19
  mov w3, w20
  bl  frame
  mov x0, x24
  mov w1, #0
  mov x2, #0
  bl  _IOSurfaceUnlock
  isb
  mrs x9, cntvct_el0
  sub x0, x9, x22
  bl  live
  ldr x0, [x25, #V_VIEW]
  bl  _objc_msgSend$layer
  mov x2, x24
  bl  "_objc_msgSend$setContents:"
9: LEAVE

live:                             // x0 frame cost in counter ticks, d9 timestamp
  ldr w9, [x25, #V_LIVE]
  cbz w9, 9f
  sub w9, w9, #1
  str w9, [x25, #V_LIVE]
  cmp w9, #600
  b.lo 1f
  str d9, [x25, #V_T0]            // warm-up: keep moving the start line
  str d9, [x25, #V_LAST]
  str xzr, [x25, #V_WORST]
  ret
1: ldr d0, [x25, #V_LAST]
  str d9, [x25, #V_LAST]
  fsub d0, d9, d0                 // time since the last tick
  ldr d1, [x25, #V_GAP]
  fmaxnm d1, d1, d0
  str d1, [x25, #V_GAP]
  ldr d1, [x25, #V_DUR]
  fmov d2, #1.5
  fmul d1, d1, d2
  fcmp d0, d1                     // late: more than 1.5 refreshes
  ldr w10, [x25, #V_LATE]
  cinc w10, w10, gt
  str w10, [x25, #V_LATE]
  ldr x10, [x25, #V_WORST]
  cmp x0, x10
  csel x10, x0, x10, hi
  str x10, [x25, #V_WORST]
  cbnz w9, 9f
  stp x29, x30, [sp, #-64]!
  mov x29, sp
  ldr d1, [x25, #V_T0]
  fsub d1, d9, d1
  mov w11, #600
  ucvtf d0, w11
  fdiv d0, d0, d1
  mrs x11, cntfrq_el0
  movz w12, #0x4240
  movk w12, #0xf, lsl #16
  mul x10, x10, x12
  udiv x10, x10, x11              // us
  ldp w13, w14, [x25, #V_W]
  stp x13, x14, [sp, #-48]!       // variadic arguments go on the stack
  str d0, [sp, #16]
  ldr w11, [x25, #V_LATE]
  str x11, [sp, #24]
  ldr d1, [x25, #V_GAP]
  movz x11, #0x408f, lsl #48      // 1000.0, to ms
  movk x11, #0x4000, lsl #32
  fmov d2, x11
  fmul d1, d1, d2
  str d1, [sp, #32]
  str x10, [sp, #40]
  LA  x0, t_live
  bl  _printf
  mov w0, #0
  bl  _exit
9: ret

asleep:                           // SIGALRM: only async-signal-safe calls
  mov w0, #2
  LA  x1, t_asleep
  mov x2, #T_ASLEEP
  bl  _write
  mov w0, #3
  bl  __exit

surfaces:                         // four BGRA surfaces of w19 x w20; a stride of 64-byte multiples
  ENTER
  lsl w9, w19, #2
  add w9, w9, #63
  and w9, w9, #~63
  LA  x21, surfval
  stp w19, w20, [x21]
  str w9, [x21, #8]
  mov x0, #0
  mov x1, #0
  GOT x2, _kCFTypeDictionaryKeyCallBacks
  GOT x3, _kCFTypeDictionaryValueCallBacks
  bl  _CFDictionaryCreateMutable
  mov x20, x0
  LA  x22, surfkey
  mov w23, #5
1: mov x0, #0
  mov w1, #3                      // SInt32
  mov x2, x21
  bl  _CFNumberCreate
  mov x24, x0
  mov x2, x0
  ldr x9, [x22], #8
  ldr x1, [x9]
  mov x0, x20
  bl  _CFDictionarySetValue
  mov x0, x24
  bl  _CFRelease
  add x21, x21, #4
  subs w23, w23, #1
  b.ne 1b
  add x24, x25, #V_SURF
  mov w23, #4
2: ldr x0, [x24]
  cbz x0, 3f
  bl  _CFRelease
3: mov x0, x20
  bl  _IOSurfaceCreate
  str x0, [x24], #8
  subs w23, w23, #1
  b.ne 2b
  mov x0, x20
  bl  _CFRelease
  LEAVE

shot:                             // --shot OUT.bmp W H N
  cmp w19, #6
  b.ne usage
  ldr x0, [x20, #24]
  bl  _atoi
  mov w21, w0
  ldr x0, [x20, #32]
  bl  _atoi
  mov w22, w0
  ldr x0, [x20, #40]
  bl  _atoi
  mov w23, w0
  cmp w21, #1
  ccmp w22, #1, #8, ge
  ccmp w23, #1, #8, ge
  b.lt usage
  lsl w24, w21, #2
  add w24, w24, #63
  and w24, w24, #~63
  umull x0, w24, w22
  bl  _malloc
  cbz x0, usage
  mov x26, x0
1: mov x0, x26
  mov x1, x24
  mov w2, w21
  mov w3, w22
  bl  frame
  subs w23, w23, #1
  b.ne 1b
  ldr x0, [x20, #16]
  mov w1, #0x601                  // O_WRONLY | O_CREAT | O_TRUNC
  mov w9, #420
  str x9, [sp, #-16]!
  bl  _open
  add sp, sp, #16
  tbnz w0, #31, usage
  mov w23, w0
  LA  x1, bmp
  stur w21, [x1, #18]
  neg w9, w22                     // negative height = top row first
  stur w9, [x1, #22]
  umull x9, w21, w22
  lsl w9, w9, #2
  add w9, w9, #54
  stur w9, [x1, #2]               // file size
  mov x2, #54
  bl  _write
  cmp x0, #54                     // a full disk writes less, and says so only here
  b.ne usage
2: mov w0, w23
  mov x1, x26
  lsl w2, w21, #2
  bl  _write
  cmp x0, w21, uxtw #2
  b.ne usage
  add x26, x26, x24
  subs w22, w22, #1
  b.ne 2b
  mov w0, w23
  bl  _close
  mov w0, #0
  LEAVE
usage:
  LA  x0, t_use
  bl  _puts
  mov w0, #2
  LEAVE

.const
.p2align 4
ramp: .long 0, 1, 2, 3
.section __TEXT,__cstring,cstring_literals
a_shot:  .asciz "--shot"
a_live:  .asciz "--live"
t_live:  .asciz "window %llu x %llu px: %.2f ticks/s, %llu of 600 refreshes late, longest interval %.1f ms, worst frame cost %llu us\n"
t_asleep: .asciz "no 660 display ticks in 30 s: is the screen locked or asleep?\n"
.equ T_ASLEEP, . - t_asleep - 1
t_use:   .asciz "usage: TITLE | --live | --shot OUT.bmp W H FRAMES"
c_name:  .asciz "McView"
s_tick:  .asciz "tick:"
s_down:  .asciz "keyDown:"
s_first: .asciz "acceptsFirstResponder"
s_last:  .asciz "applicationShouldTerminateAfterLastWindowClosed:"
s_terminate: .asciz "terminate:"
e_v:     .asciz "v@:@"
e_b:     .asciz "B@:"
e_bo:    .asciz "B@:@"
l_title: .asciz "TITLE"
.equ L_TITLE, . - l_title - 1
l_quit:  .asciz "Quit"
l_q:     .asciz "q"

.section __DATA,__const
.p2align 3
methods:                          // selector, code, type encoding
.quad s_tick, m_tick, e_v
.quad s_down, m_key, e_v
.quad s_first, m_yes, e_b
.quad s_last, m_yes, e_bo
.quad 0
surfkey: .quad _kIOSurfaceWidth, _kIOSurfaceHeight, _kIOSurfaceBytesPerRow, _kIOSurfaceBytesPerElement, _kIOSurfacePixelFormat
.section __DATA,__cfstring
.p2align 3
cf_title: .quad ___CFConstantStringClassReference, 0x7c8, l_title, L_TITLE
cf_quit:  .quad ___CFConstantStringClassReference, 0x7c8, l_quit, 4
cf_q:     .quad ___CFConstantStringClassReference, 0x7c8, l_q, 1

.data
.p2align 2
surfval: .long 0, 0, 0, 4, 0x42475241          // w, h, stride, bytes per pixel, 'BGRA'
bmp: .byte 0x42, 0x4d
.long 0, 0, 54, 40, 0, 0
.short 1, 32
.long 0, 0, 2835, 2835, 0, 0
.zerofill __DATA,__bss,_G,V_SIZE,4

// Without this section libobjc ignores the image and the first selector aborts.
.section __DATA,__objc_imageinfo,regular,no_dead_strip
.p2align 2
.long 0, 64
