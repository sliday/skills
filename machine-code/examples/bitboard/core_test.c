// Oracle only: slow cell-by-cell rules, used to check the hand-made words on random grids and random 4x4 shapes.
//   ../../scripts/mc build core.words core_test.c -o core_test && ./core_test
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <time.h>
typedef uint16_t u16; typedef uint64_t u64;
int core_fits(u16*,u64,int,int); int core_drop(u16*,u64,int,int); u64 core_stamp(u16*,u64,int,int); int core_sweep(u16*,uint8_t(*)[16]); int core_eval(u16*);
static u64 shape(void){u64 p=0;while(!p)for(int r=0;r<4;r++)p=p<<16|(rand()&rand()&15);return p;}
static int cell(u64 p,int c,int r){return p>>(r*16+c)&1;}
static int rfits(u16*b,u64 p,int x,int y){for(int r=0;r<4;r++)for(int c=0;c<4;c++)if(cell(p,c,r)){int X=x+c,Y=y+r;if(X<3||X>12||Y>=28)return 0;if(b[Y]>>X&1)return 0;}return 1;}
static __attribute__((noinline)) int rdrop(u16*b,u64 p,int x,int y){p<<=x;for(;;y++){u64 v;memcpy(&v,b+y+1,8);if(v&p)return y;}}
static __attribute__((noinline)) int reval(u16*b){int H=0,O=0,B=0,prev=0;for(int c=3;c<13;c++){int h=0;for(int r=0;r<28;r++){int f=b[r]>>c&1;if(f&&!h)h=28-r;if(h&&!f)O++;}H+=h;if(c>3)B+=abs(h-prev);prev=h;}return -500*H-350*O-200*B;}
static __attribute__((noinline)) int reval2(u16*b){unsigned a=0;int H=0,O=0,B=0;for(int r=0;r<28;r++){unsigned v=b[r]&0x1ff8;a|=v;H+=__builtin_popcount(a);O+=__builtin_popcount(a&~v);B+=__builtin_popcount((a^a>>1)&0xff8);}return -500*H-350*O-200*B;}
#define DIE(...) do{printf("FAIL " __VA_ARGS__);exit(1);}while(0)
int main(){ _Alignas(64) u16 b[36],o[36]; uint8_t c[32][16],d[32][16]; srand(7); long fits=0,n=0,full=0;
 for(int t=0;t<400000;t++){ int top=rand()%28; for(int r=0;r<36;r++)b[r]=r>=28?0xffff:(r<top?0xe007:0xe007|(rand()&rand()&0x1ff8)|((rand()%4)?0:(0x1ff8&~(1<<(3+rand()%10)))));
  if(core_eval(b)!=reval(b)||reval2(b)!=reval(b))DIE("eval %d %d\n",core_eval(b),reval(b));
  for(int k=0;k<8;k++){u64 p=shape();int x=rand()%16-3,y=rand()%29;int f=core_fits(b,p,x,y);if(f!=rfits(b,p,x,y))DIE("fits x%d y%d\n",x,y);n++;
   if(f){fits++;int e=y;while(rfits(b,p,x,e+1))e++;if(core_drop(b,p,x,y)!=e)DIE("drop %d want %d y%d\n",core_drop(b,p,x,y),e,y);
    memcpy(o,b,72);for(int r=0;r<4;r++)for(int q=0;q<4;q++)if(cell(p,q,r))o[e+r]|=1<<(x+q);u64 m=0;for(int r=0;r<4;r++)if(e+r<28&&o[e+r]==0xffff&&b[e+r]!=0xffff)m|=0xffffull<<(16*r);
    u16 s[36];memcpy(s,b,72);u64 g=core_stamp(s,p,x,e);if(g!=m||memcmp(s,o,72))DIE("stamp\n");
    for(int r=0;r<32;r++)for(int q=0;q<16;q++)c[r][q]=rand();
    memset(d,0,sizeof d);memcpy(d[28],c[28],64);int w=27;for(int r=27;r>=0;r--)if(s[r]!=0xffff){o[w]=s[r];memcpy(d[w],c[r],16);w--;}int cl=w+1;for(;w>=0;w--)o[w]=0xe007;
    int z=core_sweep(s,c);if(z!=cl||memcmp(s,o,72)||memcmp(c,d,512))DIE("sweep %d %d\n",z,cl);full+=cl;}}}
 printf("ok: %ld poses, %ld drops/stamps/sweeps, %ld full rows\n",n,fits,full);
 #define T(N,E) ({double best=1e9;for(int k=0;k<60;k++){u64 t=clock_gettime_nsec_np(CLOCK_UPTIME_RAW);long s=0;for(int i=0;i<N;i++){b[i&7]^=8*(i&1);s+=E;}__asm__ volatile(""::"r"(s));t=clock_gettime_nsec_np(CLOCK_UPTIME_RAW)-t;if((double)t/N<best)best=(double)t/N;}best;})
 for(int r=0;r<36;r++)b[r]=r>=28?0xffff:r<18?0xe007:0xe007|(rand()&0x1ff8);
 printf("eval ns: words %.2f  clang bit-trick %.2f  clang cells %.2f\n",T(100000,core_eval(b)),T(100000,reval2(b)),T(20000,reval(b)));
 static struct{u64 p;int x;}q[1024];for(int i=0;i<1024;i++){do{q[i].p=shape();q[i].x=rand()%13;}while(!rfits(b,q[i].p,q[i].x,8));}
 #define Q q[i&1023]
 printf("drop ns: words %.2f  clang loop %.2f\n",T(102400,core_drop(b,Q.p,Q.x,8)),T(102400,rdrop(b,Q.p,Q.x,8)));
}
