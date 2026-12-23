// Every Windows constant, offset and vtable index in windows-x64.md, checked against real headers at compile time.
// zig cc -target x86_64-windows-gnu -c w2_headers.c   (-DBAD plants a wrong size: must fail)
#define COBJMACROS
#define WIN32_LEAN_AND_MEAN
#define _WIN32_WINNT 0x0A00
#define UNICODE
#include <windows.h>
#include <d3d11.h>
#include <dxgi1_4.h>
#include <stddef.h>
#define A(x,v) _Static_assert((long long)(x)==(long long)(v),#x " != " #v)
#define O(m,v) A(offsetof(WNDCLASSEXW,m),v)
A(sizeof(WNDCLASSEXW),80);O(style,4);O(lpfnWndProc,8);O(cbClsExtra,16);O(cbWndExtra,20);O(hInstance,24);O(hIcon,32);O(hCursor,40);O(hbrBackground,48);O(lpszMenuName,56);O(lpszClassName,64);O(hIconSm,72);
A(sizeof(MSG),48);A(offsetof(MSG,message),8);A(offsetof(MSG,wParam),16);A(offsetof(MSG,lParam),24);
A(WS_OVERLAPPEDWINDOW,0xCF0000);A(WS_VISIBLE,0x10000000);A(WM_DESTROY,2);A(WM_KEYDOWN,0x100);A(VK_LEFT,0x25);A(VK_UP,0x26);A(VK_RIGHT,0x27);A(VK_DOWN,0x28);A(VK_SPACE,0x20);A(PM_REMOVE,1);
A(STD_OUTPUT_HANDLE,(DWORD)-11);A(MEM_COMMIT|MEM_RESERVE,0x3000);A(PAGE_READWRITE,4);A(PAGE_EXECUTE_READ,0x20);
A((LONG_PTR)DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2,-4);
#define V(I,m,i) A(offsetof(I##Vtbl,m)/8,i)
V(ID3D11Device,Release,2);V(IDXGISwapChain,GetBuffer,9);V(IDXGISwapChain,Present,8);V(IDXGISwapChain,ResizeBuffers,13);
V(ID3D11Device,CreateBuffer,3);V(ID3D11Device,CreateRenderTargetView,9);V(ID3D11Device,CreateInputLayout,11);V(ID3D11Device,CreateVertexShader,12);V(ID3D11Device,CreatePixelShader,15);
#define C(m,i) V(ID3D11DeviceContext,m,i)
C(PSSetShader,9);C(VSSetShader,11);C(Draw,13);C(Map,14);C(Unmap,15);C(IASetPrimitiveTopology,24);C(OMSetRenderTargets,33);C(RSSetViewports,44);C(ClearRenderTargetView,50);
A(DXGI_FORMAT_B8G8R8A8_UNORM,87);A(DXGI_FORMAT_R8G8B8A8_UNORM,28);A(DXGI_SWAP_EFFECT_FLIP_DISCARD,4);A(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST,4);A(D3D11_MAP_WRITE_DISCARD,4);A(D3D11_CREATE_DEVICE_DEBUG,2);
#ifdef BAD
A(sizeof(MSG),40);
#endif
