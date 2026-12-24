// plasma: a macOS window, every pixel computed on the CPU by kernel.s. Assembly only.
//   ./plasma                          run it: space pauses, q or Esc or Cmd-Q quits. The title bar shows the measured rate
//   ./plasma --live [N] [OUT.csv]     frame-rate proof: N display refreshes (default 600), then a report and exit status
//   ./plasma --bench W H N            no window: cost of N frames
//   ./plasma --shot OUT.bmp W H SEC   no window: the picture at second SEC
.macro LA r, s
  adrp \r, \s@PAGE
  add  \r, \r, \s@PAGEOFF
.endm
.macro GOT r, s                   // address of an imported symbol
  adrp \r, \s@GOTPAGE
  ldr  \r, [\r, \s@GOTPAGEOFF]
.endm
.macro ENTER
  stp x29, x30, [sp, #-128]!
  mov x29, sp
  stp x19, x20, [sp, #16]
  stp x21, x22, [sp, #32]
  stp x23, x24, [sp, #48]
  stp x25, x26, [sp, #64]
  stp x27, x28, [sp, #80]
  stp d8, d9, [sp, #96]
  stp d10, d11, [sp, #112]
.endm
.macro LEAVE
  ldp x19, x20, [sp, #16]
  ldp x21, x22, [sp, #32]
  ldp x23, x24, [sp, #48]
  ldp x25, x26, [sp, #64]
  ldp x27, x28, [sp, #80]
  ldp d8, d9, [sp, #96]
  ldp d10, d11, [sp, #112]
  ldp x29, x30, [sp], #128
  ret
.endm
.macro CLOCK r                    // ordered read of the counter; its rate is cntfrq_el0
  isb
  mrs \r, cntvct_el0
.endm

// State block _G.
.equ G_PAUSE,   0                 // u32  1 = time stands still
.equ G_IDX,     4                 // u32  surface used last
.equ G_W,       8                 // u32  size of the surfaces, pixels
.equ G_H,       12                // u32
.equ G_T,       16                // f64  animation time, seconds
.equ G_LAST,    24                // f64  timestamp of the previous tick
.equ G_DRAWN,   32                // u64  frames handed to the window server
.equ G_VIEW,    40
.equ G_WIN,     48
.equ G_LINK,    56
.equ G_SURF,    160               // NSURF surfaces: one on screen, two queued, one to draw; with 3, a busy machine had none free
.equ G_HZ,      88                // u64  refresh rate of the display the window is on
.equ G_LIVE,    96                // u64  refreshes to measure, 0 = normal run
.equ G_SEEN,    104               // u64  ticks so far in --live, warm-up included
.equ G_CSV,     112               // char* or 0
.equ G_BUSY,    120               // u64  ticks skipped because no surface was free
.equ G_T0,      128               // f64  title bar: start of the current second
.equ G_N0,      136               // u64  title bar: frames since then
.equ G_COST0,   144               // u64  title bar: counter ticks since then
.equ NSURF,     4
.equ G_SIZE,    160 + 8*NSURF

.equ WARM,      60                // ticks before --live starts to measure
.equ MAXLIVE,   100000
.equ MAXDIM,    16384             // widest and tallest picture (also the IOSurface limit)
// one record per measured tick
.equ R_TS,      0                 // f64  time of the refresh, from the display link
.equ R_SLACK,   8                 // f64  seconds between hand-over of the frame and the refresh it aims at
.equ R_COST,    16                // u64  counter ticks for the pixels
.equ R_SIZE,    24

// Speeds: turns per second * 65536. Densities: turns per picture height.
.equ K_X,  5900
.equ K_Y,  -4300
.equ K_D,  7700
.equ K_CX, 3100
.equ K_CY, 4100
.equ K_R,  26000
.equ K_V,  5200

.text
.globl _main, _G
.p2align 4
// ---------------------------------------------------------------- one frame
// frame(x0 BGRA pixels, x1 stride bytes, w2 width, w3 height, d0 seconds). Rows hold a multiple of 16 pixels.
//   x19 pixels  x20 stride  w21 width rounded to 16  w22 height  w23 y  x24 X  x25 D  x26 dx2  x27 Y  w28 time
//   s8 scale  s9 centre y * scale  w19.. kept across calls; row clobbers x0-x3, x6, v0-v7, v16-v27
frame:
  ENTER
  mov x19, x0
  mov x20, x1
  mov w22, w3
  scvtf s10, w2                   // width
  add w21, w2, #15
  and w21, w21, #~15
  fcvtzu x28, d0, #16             // seconds in 16.16; only the low 32 bits of time * speed matter
  LA  x24, tab_x
  LA  x25, tab_d
  LA  x26, tab_dx2
  LA  x27, tab_y
  mov w23, w22

  mov x0, x24                     // X: 0.80 turns per height
  mov w9, #K_X
  mul w1, w28, w9
  movz x9, #0xcccc, lsl #16
  udiv x2, x9, x23
  mov x3, x21
  bl  _wave
  mov x0, x27                     // Y: 0.60 turns
  mov w9, #K_Y
  mul w1, w28, w9
  movz x9, #0x9999, lsl #16
  udiv x2, x9, x23
  add x3, x23, #7
  and x3, x3, #~7
  bl  _wave
  mov x0, x25                     // D: 0.45 turns, index x + y
  mov w9, #K_D
  mul w1, w28, w9
  movz x9, #0x7333, lsl #16
  udiv x2, x9, x23
  add x3, x21, x23
  add x3, x3, #7
  and x3, x3, #~7
  bl  _wave
  LA  x0, tab_c                   // ring centre: two slow sines
  mov w9, #K_CX
  mul w1, w28, w9
  mov w2, #0
  mov x3, #8
  bl  _wave
  LA  x0, tab_c + 16
  mov w9, #K_CY
  mul w1, w28, w9
  mov w2, #0
  mov x3, #8
  bl  _wave

  ucvtf s11, w22                  // height
  movz w9, #0x4790, lsl #16       // 73728.0 = 1.125 turns per height
  fmov s8, w9
  fdiv s8, s8, s11                // scale: phase units per pixel
  LA  x9, tab_c
  ldrsh w10, [x9]
  ldrsh w11, [x9, #16]
  scvtf s0, w10, #15              // -0.5 .. 0.5
  scvtf s1, w11, #15
  fmov s2, #0.5
  fmov s3, #0.75
  fmadd s0, s0, s3, s2            // centre = size * (0.5 +- 0.375)
  fmadd s1, s1, s3, s2
  fmul s0, s0, s10
  fmul s1, s1, s11
  fmul s0, s0, s8
  fmul s9, s1, s8
  mov x0, x26
  fmov s1, s8
  mov x1, x21
  bl  _dist2

  mov w9, #K_V                    // w10 colour drift, w5 ring time
  mul w10, w28, w9
  lsr w10, w10, #16
  mov w9, #K_R
  mul w5, w28, w9
  lsr w5, w5, #16
  movz w9, #0x4b80, lsl #16       // 2^24 = 4096^2 under the root: the ring centre is round, not a spike
  fmov s28, w9
  mov w23, #0
1: ucvtf s0, w23
  fmul s0, s0, s8
  fsub s0, s0, s9
  fmadd s0, s0, s0, s28
  ldrh w4, [x27, w23, uxtw #1]
  add w4, w4, w10
  mov x0, x19
  mov x1, x24
  add x2, x25, w23, uxtw #1
  mov x3, x26
  mov x6, x21
  bl  _row                        // w5, w10, v28-v31 survive: our own leaf
  add x19, x19, x20
  add w23, w23, #1
  cmp w23, w22
  b.lo 1b
  LEAVE

// ---------------------------------------------------------------- start
_main:
  ENTER
  mov x19, x0
  mov x20, x1
  LA  x25, _G
  cmp w19, #2
  b.lt window
  ldr x0, [x20, #8]
  LA  x1, a_shot
  bl  _strcmp
  cbz w0, shot
  ldr x0, [x20, #8]
  LA  x1, a_bench
  bl  _strcmp
  cbz w0, bench
  ldr x0, [x20, #8]
  LA  x1, a_live
  bl  _strcmp
  cbnz w0, usage
  cmp w19, #4
  b.gt usage
  mov x9, #600
  str x9, [x25, #G_LIVE]
  cmp w19, #3
  b.lt window
  ldr x0, [x20, #16]
  bl  _atoi
  mov w9, #MAXLIVE & 0xffff
  movk w9, #MAXLIVE >> 16, lsl #16
  cmp w0, #2
  b.lt usage
  cmp w0, w9
  b.gt usage
  str x0, [x25, #G_LIVE]
  cmp w19, #4
  b.lt window
  ldr x9, [x20, #24]
  str x9, [x25, #G_CSV]

window:
  bl  _objc_autoreleasePoolPush
  GOT x0, _OBJC_CLASS_$_NSApplication
  bl  _objc_msgSend$sharedApplication
  mov x19, x0
  ldr x9, [x25, #G_LIVE]          // a measurement must not take the keyboard from anybody: accessory app
  cmp x9, #0
  cset x2, ne
  bl  "_objc_msgSend$setActivationPolicy:"
  GOT x0, _OBJC_CLASS_$_NSView    // class PlasmaView : NSView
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
  str x23, [x25, #G_VIEW]
  mov w2, #1
  bl  "_objc_msgSend$setWantsLayer:"
  mov x0, x23
  mov x2, #0                      // never: AppKit leaves the layer contents to us
  bl  "_objc_msgSend$setLayerContentsRedrawPolicy:"
  mov x0, x23
  bl  _objc_msgSend$layer
  mov w2, #1
  bl  "_objc_msgSend$setOpaque:"
  GOT x0, _OBJC_CLASS_$_NSWindow
  bl  _objc_alloc
  bl  rect
  mov x2, #15                     // titled | closable | miniaturizable | resizable
  mov x3, #2                      // buffered
  mov w4, #0
  bl  "_objc_msgSend$initWithContentRect:styleMask:backing:defer:"
  mov x24, x0
  str x24, [x25, #G_WIN]
  LA  x2, cf_title
  bl  "_objc_msgSend$setTitle:"
  mov x0, x24
  movz x9, #0x4064, lsl #48       // 160 x 100 points at least
  fmov d0, x9
  movz x9, #0x4059, lsl #48
  fmov d1, x9
  bl  "_objc_msgSend$setContentMinSize:"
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
  LA  x0, s_tick
  bl  _sel_registerName
  mov x3, x0
  mov x0, x23
  mov x2, x23
  bl  "_objc_msgSend$displayLinkWithTarget:selector:"   // macOS 14+; follows the window to another display
  str x0, [x25, #G_LINK]
  mov x22, x0
  GOT x0, _OBJC_CLASS_$_NSRunLoop
  bl  _objc_msgSend$mainRunLoop
  mov x2, x0
  GOT x3, _NSRunLoopCommonModes   // common modes: keeps drawing while the window is dragged or resized
  ldr x3, [x3]
  mov x0, x22
  bl  "_objc_msgSend$addToRunLoop:forMode:"
  ldr x9, [x25, #G_LIVE]
  cbnz x9, 4f
  mov x0, x24
  mov x2, #0
  bl  "_objc_msgSend$makeKeyAndOrderFront:"
  mov x0, x19
  mov w2, #1
  bl  "_objc_msgSend$activateIgnoringOtherApps:"
  b   5f
4: mov x0, x24                    // --live: float above other windows, a covered window gets no refreshes
  mov x2, #3
  bl  "_objc_msgSend$setLevel:"
  mov x0, x24
  bl  _objc_msgSend$orderFrontRegardless
  LA  x0, s_giveup                // and stop by itself if the refreshes never come
  bl  _sel_registerName
  mov x2, x0
  ldr x9, [x25, #G_LIVE]
  ucvtf d0, x9
  fmov d1, #30.0
  fdiv d0, d0, d1
  fmov d1, #10.0
  fadd d0, d0, d1
  mov x0, x23
  mov x3, #0
  bl  "_objc_msgSend$performSelector:withObject:afterDelay:"
5: mov x0, x19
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

// ---------------------------------------------------------------- methods of PlasmaView
m_yes:
  mov w0, #1
  ret
m_giveup:
  LA  x0, t_giveup
  bl  _puts
  mov w0, #3
  bl  _exit

m_key:                            // keyDown:(x2 event)
  ENTER
  LA  x25, _G
  mov x19, x2
  mov x0, x2
  bl  _objc_msgSend$isARepeat     // a held space bar is one press
  tst w0, #0xff
  b.ne 9f
  mov x0, x19
  bl  _objc_msgSend$keyCode
  and w20, w0, #0xffff
  mov x0, x19
  bl  _objc_msgSend$charactersIgnoringModifiers
  mov x21, x0
  bl  _objc_msgSend$length
  cbz x0, 9f
  mov x0, x21
  mov x2, #0
  bl  "_objc_msgSend$characterAtIndex:"
  and w0, w0, #0xffff
  cmp w0, #' '
  b.eq 2f
  cmp w0, #27                     // Esc
  b.eq 1f
  orr w9, w0, #0x20
  cmp w9, #'q'
  b.eq 1f
  cmp w0, #128                    // a layout without Latin letters: take the key where q sits
  b.lo 9f
  cmp w20, #12
  b.ne 9f
1: mov w0, #0
  bl  _exit
2: ldr w9, [x25, #G_PAUSE]
  eor w9, w9, #1
  str w9, [x25, #G_PAUSE]
  str xzr, [x25, #G_T0]           // restart the title bar count
  cbz w9, 9f
  ldr x0, [x25, #G_WIN]
  LA  x2, cf_paused
  bl  "_objc_msgSend$setTitle:"
9: LEAVE

// tick:(x2 display link). x25 _G  x24 surface  w19 w20 size  x26 cost  d9 timestamp  d10 target
m_tick:
  ENTER
  LA  x25, _G
  mov x21, x2
  mov x0, x2
  bl  _objc_msgSend$timestamp
  fmov d9, d0
  mov x0, x21
  bl  _objc_msgSend$targetTimestamp
  fmov d10, d0
  ldr d1, [x25, #G_LAST]          // advance by real time, at most 0.1 s: a sleep is not a jump
  str d9, [x25, #G_LAST]
  fsub d0, d9, d1
  movz x9, #0x3fb9, lsl #48       // 0.0977
  fmov d1, x9
  fminnm d0, d0, d1
  ldr w9, [x25, #G_PAUSE]
  cbnz w9, 1f
  ldr d1, [x25, #G_T]
  fadd d1, d1, d0
  str d1, [x25, #G_T]
1: ldr x0, [x25, #G_WIN]          // ask for every refresh of the display we are on
  bl  _objc_msgSend$screen
  bl  _objc_msgSend$maximumFramesPerSecond
  cbz x0, 2f
  ldr x9, [x25, #G_HZ]
  cmp x0, x9
  b.eq 2f
  str x0, [x25, #G_HZ]
  ucvtf s0, x0                    // CAFrameRateRange min, max, preferred
  fmov s1, s0
  fmov s2, s0
  mov x0, x21
  bl  "_objc_msgSend$setPreferredFrameRateRange:"
2: ldr x0, [x25, #G_WIN]
  bl  _objc_msgSend$backingScaleFactor
  fmov d8, d0
  ldr x0, [x25, #G_VIEW]
  bl  _objc_msgSend$bounds
  fmul d2, d2, d8
  fmul d3, d3, d8
  fcvtzs w19, d2
  fcvtzs w20, d3
  mov w9, #16
  mov w10, #MAXDIM
  cmp w19, w9
  csel w19, w19, w9, gt
  cmp w19, w10
  csel w19, w19, w10, lt
  cmp w20, w9
  csel w20, w20, w9, gt
  cmp w20, w10
  csel w20, w20, w10, lt
  ldp w9, w10, [x25, #G_W]
  cmp w9, w19
  ccmp w10, w20, #0, eq
  b.eq 3f
  stp w19, w20, [x25, #G_W]
  bl  surfaces
  b   4f
3: ldr w9, [x25, #G_PAUSE]        // paused and same size: the picture on screen is still right
  cbnz w9, 9f
4: mov w23, #NSURF                  // take a surface the window server is not reading
5: ldr w9, [x25, #G_IDX]
  add w9, w9, #1
  cmp w9, #NSURF
  csel w9, w9, wzr, ne
  str w9, [x25, #G_IDX]
  add x10, x25, #G_SURF
  ldr x24, [x10, w9, uxtw #3]
  cbz x24, 6f
  mov x0, x24
  bl  _IOSurfaceIsInUse
  tst w0, #0xff
  b.eq 7f
6: subs w23, w23, #1
  b.ne 5b
  ldr x9, [x25, #G_BUSY]          // none free: leave the last picture up and count it
  add x9, x9, #1
  str x9, [x25, #G_BUSY]
  b   9f
7: mov x0, x24
  mov w1, #0
  mov x2, #0
  bl  _IOSurfaceLock
  mov x0, x24
  bl  _IOSurfaceGetBytesPerRow
  mov x22, x0
  mov x0, x24
  bl  _IOSurfaceGetBaseAddress
  mov x1, x22
  mov w2, w19
  mov w3, w20
  ldr d0, [x25, #G_T]
  CLOCK x26
  bl  frame
  CLOCK x9
  sub x26, x9, x26
  mov x0, x24
  mov w1, #0
  mov x2, #0
  bl  _IOSurfaceUnlock
  ldr x0, [x25, #G_VIEW]
  bl  _objc_msgSend$layer
  mov x2, x24
  bl  "_objc_msgSend$setContents:"
  GOT x0, _OBJC_CLASS_$_CATransaction   // hand it over now, then look at the clock
  bl  _objc_msgSend$flush
  ldr x9, [x25, #G_DRAWN]
  add x9, x9, #1
  str x9, [x25, #G_DRAWN]
  bl  _CACurrentMediaTime
  fsub d11, d10, d0               // slack
  ldr x9, [x25, #G_LIVE]
  cbnz x9, live

  ldr d1, [x25, #G_T0]            // title bar, once a second
  fcmp d1, #0.0
  b.eq 8f
  ldr x9, [x25, #G_N0]
  ldr x10, [x25, #G_COST0]
  add x9, x9, #1
  add x10, x10, x26
  stp x9, x10, [x25, #G_N0]
  fsub d8, d9, d1
  fmov d2, #1.0
  fcmp d8, d2
  b.lt 9f
  ucvtf d0, x9
  ucvtf d1, x10
  mrs x11, cntfrq_el0
  ucvtf d3, x11
  fdiv d1, d1, d3
  fdiv d1, d1, d0
  mov x12, #1000
  ucvtf d3, x12
  fmul d1, d1, d3                 // ms per frame
  fdiv d0, d0, d8
  sub sp, sp, #32                 // variadic arguments go on the stack
  stp d0, d1, [sp]
  stp x19, x20, [sp, #16]
  LA  x0, titlebuf
  mov x1, #96
  LA  x2, t_title
  bl  _snprintf
  add sp, sp, #32
  mov x0, #0
  LA  x1, titlebuf
  movz w2, #0x0800, lsl #16       // kCFStringEncodingUTF8
  movk w2, #0x0100
  bl  _CFStringCreateWithCString
  mov x22, x0
  mov x2, x0
  ldr x0, [x25, #G_WIN]
  bl  "_objc_msgSend$setTitle:"
  mov x0, x22
  bl  _CFRelease
8: str d9, [x25, #G_T0]
  stp xzr, xzr, [x25, #G_N0]
9: LEAVE

// ---------------------------------------------------------------- --live: record, then report
live:                             // still inside m_tick's frame
  ldp x9, x10, [x25, #G_LIVE]     // N, ticks seen
  add x11, x10, #1
  str x11, [x25, #G_SEEN]
  cmp x10, #WARM
  b.lo 9b
  b.ne 1f
  str xzr, [x25, #G_BUSY]
1: sub x10, x10, #WARM            // records 0..N: N intervals
  LA  x12, records
  mov w13, #R_SIZE
  madd x12, x10, x13, x12
  stp d9, d11, [x12]
  str x26, [x12, #R_COST]
  cmp x10, x9
  b.lo 9b

// report. x19 N  x20 records  x21 refreshes missed  x22 late  d8 worst interval  d9 time span
  mov x19, x9
  LA  x20, records
  mov x21, #0
  mov x22, #0
  movi d8, #0
  ldr x11, [x25, #G_HZ]
  ucvtf d7, x11
  LA  x13, sorted
  mov x14, x20
  mov x10, x19
2: ldr d0, [x14]                  // gap to the next refresh, in refresh periods
  add x14, x14, #R_SIZE
  ldp d1, d2, [x14]
  ldr x15, [x14, #R_COST]
  str x15, [x13], #8
  fsub d0, d1, d0
  fmaxnm d8, d8, d0
  fmul d0, d0, d7
  fcvtas x15, d0
  add x21, x21, x15
  sub x21, x21, #1
  fcmp d2, #0.0                   // handed over after the refresh it aimed at
  cinc x22, x22, lt
  subs x10, x10, #1
  b.ne 2b
  ldr d0, [x20]
  ldr d1, [x14]
  fsub d9, d1, d0
  LA  x0, sorted
  mov x1, x19
  mov x2, #8
  LA  x3, by_u64
  bl  _qsort
  mrs x9, cntfrq_el0
  ucvtf d7, x9
  mov x9, #1000
  ucvtf d6, x9
  LA  x10, sorted
  lsr x11, x19, #1
  ldr d0, [x10, x11, lsl #3]
  ucvtf d0, d0
  fdiv d0, d0, d7
  fmul d3, d0, d6                 // median cost, ms
  sub x11, x19, #1
  ldr d0, [x10, x11, lsl #3]
  ucvtf d0, d0
  fdiv d0, d0, d7
  fmul d4, d0, d6                 // worst cost, ms
  ucvtf d0, x19
  fdiv d1, d0, d9                 // rate
  fmul d5, d8, d6                 // worst interval, ms
  ldp w9, w10, [x25, #G_W]
  ldr x11, [x25, #G_HZ]
  ldr x12, [x25, #G_BUSY]
  sub sp, sp, #96
  stp x9, x10, [sp]
  str x11, [sp, #16]
  stp x19, x9, [sp, #24]
  str d9, [sp, #32]
  str d1, [sp, #40]
  stp x21, x12, [sp, #48]
  str d5, [sp, #64]
  str x22, [sp, #72]
  stp d3, d4, [sp, #80]
  LA  x0, t_live
  bl  _printf
  add sp, sp, #96
  ldr x0, [x25, #G_CSV]
  cbz x0, 5f
  LA  x1, a_w                     // the raw stamps, so that anybody can redo the sums
  bl  _fopen
  cbz x0, 6f
  mov x23, x0
  mov x1, x0
  LA  x0, t_head
  bl  _fputs
  mov x24, #0
  mrs x9, cntfrq_el0
  ucvtf d8, x9
  movz x9, #0x4240
  movk x9, #0xf, lsl #16
  ucvtf d9, x9                    // 1e6
3: ldp d0, d1, [x20]
  ldr d2, [x20, #R_COST]
  ucvtf d2, d2
  fdiv d2, d2, d8
  fmul d2, d2, d9
  fmul d1, d1, d9
  sub sp, sp, #32
  str x24, [sp]
  str d0, [sp, #8]
  stp d1, d2, [sp, #16]
  mov x0, x23
  LA  x1, t_row
  bl  _fprintf
  add sp, sp, #32
  add x20, x20, #R_SIZE
  add x24, x24, #1
  cmp x24, x19
  b.ls 3b
  mov x0, x23
  bl  _fclose
5: ldr x9, [x25, #G_BUSY]         // status 0 only if each refresh got its own frame in time
  add x9, x9, x21
  adds x9, x9, x22
  cset w0, ne
  bl  _exit
6: LA  x0, a_live
  bl  _perror
  mov w0, #2
  bl  _exit

by_u64:
  ldr x8, [x0]
  ldr x9, [x1]
  cmp x8, x9
  cset w0, hi
  cinv w0, w0, lo
  ret

surfaces:                         // NSURF BGRA surfaces of w19 x w20; a stride of 64-byte multiples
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
  add x24, x25, #G_SURF
  mov w23, #NSURF
2: ldr x0, [x24]                  // the window server keeps its own reference to the one on screen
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

// ---------------------------------------------------------------- no window
picture:                          // x0 argv + index of W: -> w21 w, w22 h, x24 stride, x26 buffer or 0. Sets its caller's registers on purpose
  stp x29, x30, [sp, #-32]!
  mov x29, sp
  str x0, [sp, #16]
  ldr x0, [x0]
  bl  _atoi
  mov w21, w0                     // lint: ok callee-saved
  ldr x0, [sp, #16]
  ldr x0, [x0, #8]
  bl  _atoi
  mov w22, w0                     // lint: ok callee-saved
  mov x26, #0                     // lint: ok callee-saved
  sub w9, w21, #1
  sub w10, w22, #1
  cmp w9, #MAXDIM
  b.hs 1f
  cmp w10, #MAXDIM
  b.hs 1f
  lsl w24, w21, #2                // lint: ok callee-saved
  add w24, w24, #63
  and w24, w24, #~63
  umull x0, w24, w22
  bl  _malloc
  mov x26, x0
1: ldp x29, x30, [sp], #32
  ret

bench:                            // --bench W H N
  cmp w19, #5
  b.ne usage
  add x0, x20, #16
  bl  picture
  cbz x26, usage
  ldr x0, [x20, #32]
  bl  _atoi
  mov w23, w0
  cmp w23, #1
  b.lt usage
  mov w0, #0x21                   // user interactive: performance cores
  mov w1, #0
  bl  _pthread_set_qos_class_self_np
  mov x0, #-2                     // RTLD_DEFAULT; private call, so look it up and live without it
  LA  x1, s_counts
  bl  _dlsym
  mov x27, x0
  mov x19, #-1                    // least counter ticks
  mov x28, #-1                    // least cycles
  mov w20, #0
  sub sp, sp, #32
1: cbz x27, 2f
  mov w0, #1
  mov x1, sp
  mov x2, #16
  blr x27
2: ucvtf d0, w20
  movz x9, #0x3f81, lsl #48       // 1/120 s or so
  fmov d1, x9
  fmul d0, d0, d1
  mov x0, x26
  mov x1, x24
  mov w2, w21
  mov w3, w22
  CLOCK x25
  bl  frame
  CLOCK x9
  sub x25, x9, x25
  cmp x25, x19
  csel x19, x25, x19, lo
  cbz x27, 3f
  mov w0, #1
  add x1, sp, #16
  mov x2, #16
  blr x27
  ldr x9, [sp, #8]
  ldr x10, [sp, #24]
  sub x9, x10, x9
  cmp x9, x28
  csel x28, x9, x28, lo
3: add w20, w20, #1
  cmp w20, w23
  b.lo 1b
  mrs x9, cntfrq_el0
  ucvtf d1, x9
  ucvtf d0, x19
  fdiv d0, d0, d1
  mov x9, #1000
  ucvtf d1, x9
  fmul d0, d0, d1                 // ms
  umull x9, w21, w22
  ucvtf d2, x9
  ucvtf d1, x28
  fdiv d1, d1, d2                 // cycles per pixel
  cmp x27, #0
  csel x28, x28, xzr, ne
  fmov d3, xzr
  fcsel d1, d1, d3, ne
  sub sp, sp, #32
  stp x21, x22, [sp]
  stp x23, x28, [sp, #16]
  stp d0, d1, [sp, #32]
  LA  x0, t_bench
  bl  _printf
  add sp, sp, #64
  mov w0, #0
  LEAVE

shot:                             // --shot OUT.bmp W H SEC
  cmp w19, #6
  b.ne usage
  add x0, x20, #24
  bl  picture
  cbz x26, usage
  ldr x0, [x20, #40]
  bl  _atof                       // negative seconds saturate to 0
  mov x0, x26
  mov x1, x24
  mov w2, w21
  mov w3, w22
  bl  frame
  ldr x0, [x20, #16]
  mov w1, #0x601                  // O_WRONLY | O_CREAT | O_TRUNC
  mov x9, #420
  str x9, [sp, #-16]!
  bl  _open
  add sp, sp, #16
  tbnz w0, #31, 3f
  mov w23, w0
  LA  x1, bmp
  stur w21, [x1, #18]
  neg w9, w22                     // negative height = top row first
  stur w9, [x1, #22]
  mul w9, w21, w22
  lsl w9, w9, #2
  add w9, w9, #54
  stur w9, [x1, #2]               // file size
  mov x2, #54
  bl  _write
  cmp x0, #54
  b.ne 3f
  lsl w25, w21, #2
2: mov w0, w23
  mov x1, x26
  mov x2, x25
  bl  _write
  cmp x0, x25
  b.ne 3f
  add x26, x26, x24
  subs w22, w22, #1
  b.ne 2b
  mov w0, w23
  bl  _close
  mov w0, #0
  LEAVE
3: ldr x0, [x20, #16]
  bl  _perror
  mov w0, #1
  LEAVE
usage:
  LA  x0, t_use
  bl  _puts
  mov w0, #2
  LEAVE

.section __TEXT,__cstring,cstring_literals
a_shot:  .asciz "--shot"
a_live:  .asciz "--live"
a_bench: .asciz "--bench"
a_w:     .asciz "w"
s_counts: .asciz "thread_selfcounts"
t_title: .asciz "plasma   %.1f fps   %.2f ms per frame   %llu x %llu"
t_giveup: .asciz "--live: the display stopped asking for frames (asleep, locked, or window covered)"
t_live:  .ascii "window     %llu x %llu pixels on a %llu Hz display\n"
         .ascii "rate       %llu frames in %.4f s = %.2f fps\n"
         .ascii "missed     %llu refreshes without a tick, %llu without a free surface\n"
         .ascii "worst gap  %.3f ms between two refreshes\n"
         .ascii "late       %llu frames handed over after their refresh\n"
         .asciz "cost       %.3f ms median, %.3f ms worst\n"
t_head:  .asciz "frame,refresh_s,slack_us,cost_us\n"
t_row:   .asciz "%llu,%.6f,%.1f,%.1f\n"
t_bench: .asciz "%llu x %llu, best of %llu frames: %llu cycles, %.3f ms, %.3f cycles per pixel\n"
t_use:   .ascii "usage: plasma                            space pauses, q quits\n"
         .ascii "       plasma --live [N] [OUT.csv]       frame-rate proof over N refreshes, 2 to 100000\n"
         .ascii "       plasma --bench W H N              cost of a frame, no window\n"
         .asciz "       plasma --shot OUT.bmp W H SEC     one picture, no window"
c_name:  .asciz "PlasmaView"
s_tick:  .asciz "tick:"
s_down:  .asciz "keyDown:"
s_giveup: .asciz "giveUp:"
s_first: .asciz "acceptsFirstResponder"
s_last:  .asciz "applicationShouldTerminateAfterLastWindowClosed:"
s_terminate: .asciz "terminate:"
e_v:     .asciz "v@:@"
e_b:     .asciz "B@:"
e_bo:    .asciz "B@:@"
l_title: .asciz "plasma"
l_paused: .asciz "plasma   paused"
l_quit:  .asciz "Quit plasma"
l_q:     .asciz "q"

.section __DATA,__const
.p2align 3
methods:                          // selector, code, type encoding
.quad s_tick, m_tick, e_v
.quad s_down, m_key, e_v
.quad s_giveup, m_giveup, e_v
.quad s_first, m_yes, e_b
.quad s_last, m_yes, e_bo
.quad 0
surfkey: .quad _kIOSurfaceWidth, _kIOSurfaceHeight, _kIOSurfaceBytesPerRow, _kIOSurfaceBytesPerElement, _kIOSurfacePixelFormat
.section __DATA,__cfstring
.p2align 3
cf_title:  .quad ___CFConstantStringClassReference, 0x7c8, l_title, 6
cf_paused: .quad ___CFConstantStringClassReference, 0x7c8, l_paused, 15
cf_quit:   .quad ___CFConstantStringClassReference, 0x7c8, l_quit, 11
cf_q:      .quad ___CFConstantStringClassReference, 0x7c8, l_q, 1

.data
.p2align 2
surfval: .long 0, 0, 0, 4, 0x42475241          // w, h, stride, bytes per pixel, 'BGRA'
bmp: .byte 0x42, 0x4d
.long 0, 0, 54, 40, 0, 0
.short 1, 32
.long 0, 0, 2835, 2835, 0, 0
.zerofill __DATA,__bss,_G,G_SIZE,4
.zerofill __DATA,__bss,titlebuf,96,4
.zerofill __DATA,__bss,tab_x,MAXDIM*2,7
.zerofill __DATA,__bss,tab_y,MAXDIM*2,7
.zerofill __DATA,__bss,tab_d,MAXDIM*4+32,7
.zerofill __DATA,__bss,tab_dx2,MAXDIM*4,7
.zerofill __DATA,__bss,tab_c,32,4
.zerofill __DATA,__bss,records,(MAXLIVE+1)*R_SIZE,4
.zerofill __DATA,__bss,sorted,MAXLIVE*8,4

// Without this section libobjc ignores the image and the first selector aborts.
.section __DATA,__objc_imageinfo,regular,no_dead_strip
.p2align 2
.long 0, 64
