// A complete frame loop in asm: NSWindow + CAMetalLayer + CAMetalDisplayLink + runtime-compiled shaders + key input.
// Opens a 320x200 window for 60 frames without taking focus, reads back the centre pixel, sends itself a key event.
.include "mac.inc"
.include "objc.inc"
.macro gl r, s                  // load global
    adrp \r, \s@PAGE
    ldr  \r, [\r, \s@PAGEOFF]
.endm
.macro gs r, s                  // store global, clobbers x9
    adrp x9, \s@PAGE
    str  \r, [x9, \s@PAGEOFF]
.endm
.equ FRAMES, 60
.globl _main
_main: enter
    bl _objc_autoreleasePoolPush
    class x0, NSApplication
    msg "sharedApplication"
    mov x19, x0
    mov x2, #1                  // accessory: no Dock icon, no focus. A real app passes 0, then activates
    msg "setActivationPolicy:"
    // Runtime classes: no need to hand-lay __objc_classlist metadata.
    class x0, NSView
    cstr x1, "MCView"
    mov x2, #0
    bl _objc_allocateClassPair
    mov x20, x0
    cstr x0, "keyDown:"
    bl _sel_registerName
    mov x1, x0
    mov x0, x20
    la x2, _key_down
    cstr x3, "v@:@"
    bl _class_addMethod
    cstr x0, "acceptsFirstResponder"
    bl _sel_registerName
    mov x1, x0
    mov x0, x20
    la x2, _yes
    cstr x3, "B@:"
    bl _class_addMethod
    cstr x0, "metalDisplayLink:needsUpdate:"
    bl _sel_registerName
    mov x1, x0
    mov x0, x20
    la x2, _frame
    cstr x3, "v@:@@"
    bl _class_addMethod
    mov x0, x20
    bl _objc_registerClassPair
    // Window
    class x0, NSWindow
    msg "alloc"
    movi d0, #0
    movi d1, #0
    mov x8, #320
    scvtf d2, x8
    mov x8, #200
    scvtf d3, x8
    mov x2, #3                  // titled | closable
    mov x3, #2                  // NSBackingStoreBuffered
    mov w4, #0
    msg "initWithContentRect:styleMask:backing:defer:"
    mov x21, x0
    nsstr x2, "machine code"
    msg "setTitle:"
    mov x0, x20
    msg "new"
    mov x22, x0                 // view, also the display link delegate (held weakly by the link: keep this +1)
    // Metal
    bl _MTLCreateSystemDefaultDevice
    mov x23, x0
    class x0, CAMetalLayer
    msg "layer"
    mov x24, x0
    mov x2, x23
    msg "setDevice:"
    mov x0, x24
    mov x2, #80                 // BGRA8Unorm
    msg "setPixelFormat:"
    mov x0, x24
    mov w2, #0                  // readback below needs this; a real app keeps the default YES
    msg "setFramebufferOnly:"
    mov x0, x24
    mov x8, #640
    scvtf d0, x8
    mov x8, #400
    scvtf d1, x8
    msg "setDrawableSize:"      // CGSize: d0, d1
    mov x0, x22
    mov x2, x24
    msg "setLayer:"             // before setWantsLayer: => layer-hosting view
    mov x0, x22
    mov w2, #1
    msg "setWantsLayer:"
    mov x0, x21
    mov x2, x22
    msg "setContentView:"
    mov x0, x21
    mov x2, x22
    msg "makeFirstResponder:"
    mov x0, x23
    msg "newCommandQueue"
    gs x0, _queue
    mov x0, #0                  // NSString from the NUL-terminated shader source
    la x1, _src
    movz w2, #0x0800, lsl #16   // kCFStringEncodingUTF8 0x08000100
    movk w2, #0x0100
    bl _CFStringCreateWithCString
    mov x2, x0
    mov x0, x23
    mov x3, #0
    la x4, _err
    msg "newLibraryWithSource:options:error:"
    mov x25, x0
    cbz x25, Lbad
    class x0, MTLRenderPipelineDescriptor
    msg "new"
    mov x26, x0
    mov x0, x25
    nsstr x2, "v"
    msg "newFunctionWithName:"
    mov x2, x0
    mov x0, x26
    msg "setVertexFunction:"
    mov x0, x25
    nsstr x2, "f"
    msg "newFunctionWithName:"
    mov x2, x0
    mov x0, x26
    msg "setFragmentFunction:"
    mov x0, x26
    msg "colorAttachments"
    mov x2, #0
    msg "objectAtIndexedSubscript:"
    mov x2, #80
    msg "setPixelFormat:"
    mov x0, x23
    mov x2, x26
    la x3, _err
    msg "newRenderPipelineStateWithDescriptor:error:"
    cbz x0, Lbad
    gs x0, _pso
    mov x0, x23
    mov x2, #0x4000
    mov x3, #0
    msg "newBufferWithLength:options:"
    gs x0, _buf
    // Frame clock
    class x0, CAMetalDisplayLink
    msg "alloc"
    mov x2, x24
    msg "initWithMetalLayer:"
    mov x27, x0
    mov x2, x22
    msg "setDelegate:"
    mov x8, #60
    scvtf s0, x8
    mov x8, #120
    scvtf s1, x8
    fmov s2, s1
    mov x0, x27
    msg "setPreferredFrameRateRange:"   // three floats: s0, s1, s2
    class x0, NSRunLoop
    msg "mainRunLoop"
    mov x2, x0
    adrp x3, _NSRunLoopCommonModes@GOTPAGE
    ldr x3, [x3, _NSRunLoopCommonModes@GOTPAGEOFF]
    ldr x3, [x3]
    mov x0, x27
    msg "addToRunLoop:forMode:"
    mov x0, x21
    msg "center"
    mov x0, x21
    msg "orderFrontRegardless"  // a focused app: makeKeyAndOrderFront: + activate
    // Synthesize a key press: 12 arguments, the last two packed on the stack
    mov x0, x21
    msg "windowNumber"
    mov x4, x0
    class x0, NSEvent
    mov x2, #10                 // NSEventTypeKeyDown
    movi d0, #0
    movi d1, #0
    mov x3, #0
    movi d2, #0
    mov x5, #0
    nsstr x6, "a"
    nsstr x7, "a"
    strb wzr, [sp]              // BOOL isARepeat at sp+0
    mov w8, #123
    strh w8, [sp, #2]           // unsigned short keyCode at sp+2, not sp+8
    msg "keyEventWithType:location:modifierFlags:timestamp:windowNumber:context:characters:charactersIgnoringModifiers:isARepeat:keyCode:"
    mov x2, x0
    mov x0, x21
    msg "sendEvent:"
    mov x0, x19
    msg "run"
Lbad: mov w0, #9
Lfail: leave

_yes: mov w0, #1
    ret
_key_down:                      // x0 self, x1 _cmd, x2 event
    stp x29, x30, [sp, #-16]!
    mov x29, sp
    mov x0, x2
    msg "keyCode"
    gs x0, _keycode
    ldp x29, x30, [sp], #16
    ret

_frame: enter                   // x0 self, x1 _cmd, x2 link, x3 update
    mov x19, x3
    gl x20, _count
    mov x0, x19
    msg "targetTimestamp"       // double in d0
    la x8, _t0
    cbnz x20, 1f
    str d0, [x8]
1:  str d0, [x8, #8]
    mov x0, x19
    msg "drawable"
    mov x21, x0
    msg "texture"
    mov x22, x0
    class x0, MTLRenderPassDescriptor
    msg "renderPassDescriptor"
    mov x23, x0
    msg "colorAttachments"
    mov x2, #0
    msg "objectAtIndexedSubscript:"
    mov x24, x0
    mov x2, x22
    msg "setTexture:"
    mov x0, x24
    mov x2, #2                  // MTLLoadActionClear
    msg "setLoadAction:"
    mov x0, x24
    mov x2, #1                  // MTLStoreActionStore
    msg "setStoreAction:"
    movi d0, #0                 // MTLClearColor: four doubles, d0-d3
    movi d1, #0
    fmov d2, #0.5
    fmov d3, #1.0
    mov x0, x24
    msg "setClearColor:"
    gl x0, _queue
    msg "commandBuffer"
    mov x25, x0
    mov x2, x23
    msg "renderCommandEncoderWithDescriptor:"
    mov x26, x0
    gl x2, _pso
    msg "setRenderPipelineState:"
    mov x0, x26
    str w20, [sp]
    mov x2, sp
    mov x3, #4
    mov x4, #0
    msg "setVertexBytes:length:atIndex:"
    mov x0, x26
    mov x2, #3                  // triangle
    mov x3, #0
    mov x4, #3
    msg "drawPrimitives:vertexStart:vertexCount:"
    mov x0, x26
    msg "endEncoding"
    cmp x20, #FRAMES
    b.ne 2f
    mov x0, x25                 // last frame: copy 1 pixel at the centre into a CPU-visible buffer
    msg "blitCommandEncoder"
    mov x27, x0
    mov x2, x22
    mov x3, #0
    mov x4, #0
    mov x8, #320
    mov x9, #200
    stp x8, x9, [sp, #24]       // MTLOrigin {320,200,0}, by pointer in x5
    str xzr, [sp, #40]
    add x5, sp, #24
    la x6, _one                 // MTLSize {1,1,1}, by pointer in x6
    gl x7, _buf
    str xzr, [sp]
    mov x8, #256
    stp x8, x8, [sp, #8]
    msg "copyFromTexture:sourceSlice:sourceLevel:sourceOrigin:sourceSize:toBuffer:destinationOffset:destinationBytesPerRow:destinationBytesPerImage:"
    mov x0, x27
    msg "endEncoding"
2:  mov x0, x25
    mov x2, x21
    msg "presentDrawable:"
    mov x0, x25
    msg "commit"
    cmp x20, #FRAMES
    b.ne 3f
    mov x0, x25
    msg "waitUntilCompleted"
    gl x0, _buf
    msg "contents"
    ldr w23, [x0]
    gl x24, _keycode
    la x8, _t0
    ldp d0, d1, [x8]
    fsub d0, d1, d0
    mov x9, #FRAMES
    scvtf d1, x9
    fdiv d0, d1, d0
    str x20, [sp]
    str d0, [sp, #8]
    stp x23, x24, [sp, #16]
    say "%lld frames at %.1f Hz; centre pixel ARGB %#x; keyCode %lld\n"
    mov x0, #0
    bl _fflush
    lsr w9, w23, #16            // expect ARGB ff ff 80|7f 00
    mov w10, #0xffff
    and w11, w23, #0xff
    cmp w9, w10
    ccmp w11, #0, #0, eq        // ccmp immediates are 5 bits: bigger constants need a register
    mov w12, #123
    ccmp w24, w12, #0, eq
    cset w0, ne
    bl __exit
3:  add x20, x20, #1
    gs x20, _count
    leave

.section __DATA,__data
.p2align 3
_one: .quad 1, 1, 1
_count: .quad 0
_keycode: .quad 0
_queue: .quad 0
_pso: .quad 0
_buf: .quad 0
_err: .quad 0
_t0: .quad 0, 0
.section __TEXT,__cstring,cstring_literals
_src: .ascii "#include <metal_stdlib>\nusing namespace metal;\n"
    .ascii "vertex float4 v(uint i [[vertex_id]], constant uint &t [[buffer(0)]]) {"
    .ascii "  float2 p[3] = {{-.8,-.8},{.8,-.8},{0,.8}}; return float4(p[i], 0, 1); }"
    .asciz "fragment float4 f() { return float4(1, .5, 0, 1); }"
