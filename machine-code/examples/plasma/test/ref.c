// Test only, never linked into the app: slow obvious versions of the three kernels, to fuzz against.
#include <math.h>
#include <stddef.h>
#include <stdint.h>
static int s(int16_t p){int16_t a=(int16_t)(p<0?-p:p);int16_t q=a^0x7fff;return (2*(int)p*q)>>16;}
static uint32_t c8(int16_t p){int v=(s(p)+32)>>6;v=v>127?127:v<-128?-128:v;return (uint32_t)(v+128);}
void wave(int16_t*restrict o,uint32_t ph,uint32_t st,size_t n){for(size_t i=0;i<n;i++)o[i]=(int16_t)(2*s((int16_t)((ph+(uint32_t)i*st)>>16)));}
void dist2(float*restrict o,float c,float k,size_t n){for(size_t i=0;i<n;i++){float d=(float)(int)i*k;d=d-c;o[i]=d*d;}}
void row(uint32_t*restrict px,const int16_t*restrict X,const int16_t*restrict D,const float*restrict dx2,float dy2,uint32_t y,uint32_t t,size_t n){
  for(size_t i=0;i<n;i++){
    int16_t r=(int16_t)((int32_t)sqrtf(dx2[i]+dy2)-(int32_t)t);
    int16_t v=(int16_t)(X[i]+D[i]+(int32_t)y+2*s(r));
    px[i]=c8(v)|c8((int16_t)(v+0x1600))<<8|c8((int16_t)(v+0x4a00))<<16|0xff000000u;
  }
}
