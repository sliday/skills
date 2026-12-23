// Claims: MSL compiles at run time with no offline compiler; MTLSize (24 bytes) is passed by pointer in x2/x3.
.include "mac.inc"
.include "objc.inc"
.globl _main
_main: enter
    bl _objc_autoreleasePoolPush
    bl _MTLCreateSystemDefaultDevice
    mov x19, x0
    nsstr x2, "kernel void sq(device uint *b [[buffer(0)]], uint i [[thread_position_in_grid]]) { b[i] = i * i; }"
    mov x3, #0
    la x4, _err
    msg "newLibraryWithSource:options:error:"
    mov x20, x0
    cbz x20, 9f
    nsstr x2, "sq"
    msg "newFunctionWithName:"
    mov x2, x0
    mov x0, x19
    la x3, _err
    msg "newComputePipelineStateWithFunction:error:"
    mov x21, x0
    mov x0, x19
    mov x2, #4096
    mov x3, #0                  // MTLResourceStorageModeShared: CPU reads it in place
    msg "newBufferWithLength:options:"
    mov x22, x0
    mov x0, x19
    msg "newCommandQueue"
    msg "commandBuffer"
    mov x23, x0
    msg "computeCommandEncoder"
    mov x24, x0
    mov x2, x21
    msg "setComputePipelineState:"
    mov x0, x24
    mov x2, x22
    mov x3, #0
    mov x4, #0
    msg "setBuffer:offset:atIndex:"
    mov x8, #1024               // two MTLSize structs in our frame
    mov x9, #1
    stp x8, x9, [sp]
    str x9, [sp, #16]
    mov x8, #32
    stp x8, x9, [sp, #24]
    str x9, [sp, #40]
    mov x0, x24
    mov x2, sp
    add x3, sp, #24
    msg "dispatchThreads:threadsPerThreadgroup:"
    mov x0, x24
    msg "endEncoding"
    mov x0, x23
    msg "commit"
    mov x0, x23
    msg "waitUntilCompleted"
    mov x0, x22
    msg "contents"
    ldr w25, [x0, #4092]
    mov x0, x19
    msg "name"
    msg "UTF8String"
    stp x0, x25, [sp]
    say "%s: b[1023] = %u\n"
    mov w8, #1023
    mul w8, w8, w8
    need w25, w8, 2
    done
9:  mov w0, #3
    b Lfail
.zerofill __DATA,__bss,_err,8,3
