# Hand-made code on Windows x64

Read this when the target is Windows on x86-64: calling convention, stack layout, unwind data, imports, and a window with D3D11.

**Nothing here ran on Windows.** Behaviour comes from Microsoft's x64 ABI documentation as the author knows it. Checked on macOS: `tests/proofs/w1_hello.s` assembles, links to a 2560-byte PE with lld-link, and `llvm-readobj` decodes its unwind data and imports. `tests/proofs/w2_headers.c` checks the struct offsets, window, memory and D3D11 constants and the vtable indices in sections 5 to 7 against the mingw-w64 headers that ship with zig: all match. Run it with `zig cc -target x86_64-windows-gnu -c w2_headers.c` and add a line there for any new constant. The argument registers, shadow space, struct passing, variadic float copy and the saved rdi/rsi/xmm6 in section 1 match what `clang --target=x86_64-windows-msvc -O2 -S` emits.

## 1. Win64 ABI next to SysV

| | Win64 | SysV (Linux, macOS Intel) |
|---|---|---|
| int args | rcx rdx r8 r9 | rdi rsi rdx rcx r8 r9 |
| float args | xmm0-3 | xmm0-7 |
| numbering | **shared by position** | int and float counted apart |
| 5th arg | `[rsp+32]` before the call | r8 (5th int) |
| shadow space | caller reserves 32 bytes, always | none |
| red zone | **none** | 128 bytes |
| callee-saved | rbx rbp **rdi rsi** r12-r15 **xmm6-xmm15** (128 bits) | rbx rbp r12-r15 |
| struct args | 1, 2, 4, 8 bytes in a register, anything else by pointer to a copy | classified by eightbyte |
| struct return | 1, 2, 4, 8 bytes in rax, else caller passes a buffer in rcx and gets it back in rax | up to 16 bytes in registers |
| variadic floats | also copy the bits to the matching int register | al = number of vector registers |

Consequences:
- `f(int a, double b, int c)`: ecx, xmm1, r8d. The position picks the register.
- xmm6-xmm15 are callee-saved in full. A SIMD kernel ported from Linux corrupts its caller without any visible error. With AVX, only the low 128 bits are preserved; run `vzeroupper` before calling foreign code.
- rdi and rsi are callee-saved: every `rep movsb` needs saves.
- Nothing below rsp is yours, not even for one instruction.
- Keep the direction flag clear. A 32-bit write zero-extends; upper bits of narrow args are garbage.

## 2. Stack frame

At function entry rsp = 8 mod 16. Frame size must be 8 mod 16 counting pushes, so that rsp = 0 mod 16 at each call.
```
push rbx                // entry 8 -> 0 mod 16
sub  rsp, 64            // still 0 mod 16: 32 shadow + args 5.. + locals
...
mov  qword ptr [rsp+32], 0     // 5th arg, first slot above the shadow space
call [rip + __imp_WriteFile]
add  rsp, 64
pop  rbx
ret
```
The callee owns the 32 shadow bytes (`[rsp+8]`..`[rsp+39]` on its entry) and will write there. Forgetting them corrupts your locals.

Frames over 4096 bytes must touch each page in order (`__chkstk`: size in rax, then `sub rsp, rax`), because the stack grows through one guard page.

## 3. Unwind data

A non-leaf function (calls something, moves rsp, or saves a register) needs `.pdata`/`.xdata`. Without it the program works until an exception, a debugger stack walk or a profiler passes through, then it terminates with no useful trace. Leaf functions that leave rsp and the saved registers alone need none.

GNU/LLVM directives, checked with readobj:
```
.seh_proc name
name:
    push rbx
    .seh_pushreg rbx
    sub  rsp, 64
    .seh_stackalloc 64
    movaps [rsp+32], xmm6
    .seh_savexmm xmm6, 32
    .seh_endprologue
    ...
.seh_endproc
```
MASM: `PROC FRAME`, `.pushreg`, `.allocstack`, `.savexmm128`, `.endprolog`. The epilogue must be `add rsp, N` (or `lea rsp, [rbp+N]`), pops, `ret`, in that shape. Generated code registers itself with `RtlAddFunctionTable`.

## 4. PE and imports

- Syscall numbers change between Windows builds. Never use `syscall` directly: import from kernel32/user32/ntdll.
- Call `[rip + __imp_Name]`: the loader fills the import address table. `call Name` goes through a linker thunk.
- Entry (`/entry:start`) is called like a function with rsp = 8 mod 16. Without the CRT, finish with `ExitProcess`; returning ends the thread only.
- Default is ASLR with base 0x140000000. rip-relative code needs no relocations; absolute pointers in data need `.reloc`. Section alignment 4096, file alignment 512.
- Prefer the W functions with UTF-16 strings.

Cross build from macOS or Linux:
```
clang --target=x86_64-windows-msvc -c f.s -o f.obj
llvm-dlltool -m i386:x86-64 -d kernel32.def -l kernel32.lib     # LIBRARY KERNEL32.dll / EXPORTS / names
lld-link /entry:start /subsystem:console /nodefaultlib f.obj kernel32.lib /out:f.exe
```
On Windows: `ml64 /c f.asm`, `link`, or `clang` with the SDK libraries. Subsystem `windows` for a GUI. `mc emit --format pe-x86_64` writes a PE without a linker.

## 5. kernel32 essentials

`GetStdHandle(-11)`, `WriteFile(h, buf, n, &written, 0)`, `VirtualAlloc(0, size, 0x3000, 4)` (commit+reserve, RW), `VirtualProtect(p, n, 0x20, &old)` (RX) then `FlushInstructionCache(GetCurrentProcess(), p, n)`, `QueryPerformanceCounter/Frequency`, `GetLastError`, `SetThreadAffinityMask`. `IsProcessorFeaturePresent` is coarse: use CPUID plus `xgetbv` as in linux.md section 6.

For timing pin the thread, raise its priority, use `rdtsc` with `lfence`, and convert to core cycles with a dependent add chain, because TSC ticks are not core cycles.

## 6. user32 window

1. `GetModuleHandleW(0)`.
2. `WNDCLASSEXW`, 80 bytes: cbSize 0, style 4, lpfnWndProc 8, cbClsExtra 16, cbWndExtra 20, hInstance 24, hIcon 32, hCursor 40, hbrBackground 48, lpszMenuName 56, lpszClassName 64, hIconSm 72. `RegisterClassExW`.
3. `AdjustWindowRect` so the client area gets your size, then `CreateWindowExW`: 12 arguments, 8 of them on the stack from `[rsp+32]` to `[rsp+88]`, so reserve at least 96 bytes. Style WS_OVERLAPPEDWINDOW 0x00CF0000 | WS_VISIBLE 0x10000000.
4. Loop: `PeekMessageW(&msg, 0, 0, 0, 1)`, `TranslateMessage`, `DispatchMessageW`; when empty, render. MSG is 48 bytes: hwnd 0, message 8, wParam 16, lParam 24.
5. The window procedure is a full Win64 function (rcx hwnd, edx msg, r8 wParam, r9 lParam) with unwind data. WM_DESTROY 2: `PostQuitMessage`. WM_KEYDOWN 0x100: r8 = virtual key (left 0x25, up 0x26, right 0x27, down 0x28, space 0x20), r9 bit 30 set = autorepeat. Everything else: tail into `DefWindowProcW`.

Call `SetProcessDpiAwarenessContext(-4)` before the window or Windows scales a blurry bitmap.

## 7. D3D11 outline

COM call: `mov rcx, obj ; mov rax, [rcx] ; call [rax + 8*index]`, with shadow space. Index 2 = Release. HRESULT in eax, negative = failure.

1. `D3D11CreateDeviceAndSwapChain` (d3d11.dll), 12 arguments. Swap chain desc: format 87 (B8G8R8A8_UNORM) or 28 (R8G8B8A8_UNORM), 2 buffers, SwapEffect 4 (FLIP_DISCARD), SampleDesc.Count 1.
2. Swap chain: GetBuffer 9 with IID_ID3D11Texture2D, Present 8, ResizeBuffers 13.
3. Device: CreateBuffer 3, CreateRenderTargetView 9, CreateInputLayout 11, CreateVertexShader 12, CreatePixelShader 15.
4. Shaders: `D3DCompile` from d3dcompiler_47.dll at run time (targets `vs_5_0`, `ps_5_0`), the counterpart of Metal's `newLibraryWithSource:`.
5. Context: PSSetShader 9, VSSetShader 11, Draw 13, Map 14, Unmap 15, IASetPrimitiveTopology 24 (4 = triangle list), OMSetRenderTargets 33, RSSetViewports 44, ClearRenderTargetView 50.
6. Per frame: Map the dynamic buffer with WRITE_DISCARD (4), fill it with your SIMD code, Unmap, set targets (FLIP modes unbind them after Present), draw, `Present(1, 0)` for vsync.

Use SV_VertexID in the vertex shader and you can skip the input layout. Pass D3D11_CREATE_DEVICE_DEBUG (2) while developing.

Simpler for software rendering: `StretchDIBits` from your own BGRA buffer inside the loop, with a negative biHeight for top-down rows. Pace with `DwmFlush`.

## 8. Windows on arm64

AAPCS64 with changes: x18 holds the TEB, never write it. The red zone is 16 bytes. Variadic calls put float args in x registers like ints. Unwind data is required and uses a different encoding. Pages are 4K. Detect features with `IsProcessorFeaturePresent`.

## 9. Symptom table

| Symptom | Look at |
|---|---|
| Crash in movaps inside a system DLL | rsp misaligned at your call |
| Locals change after a call | shadow space missing |
| Caller's floats wrong after your kernel | xmm6-xmm15 not saved |
| Caller's pointers wrong | rdi, rsi not saved |
| Process vanishes on an exception | missing or wrong unwind data |
| 5th argument is garbage | stored at `[rsp]` instead of `[rsp+32]` |
| Random crash with a 5 KB local buffer | no stack probe |
