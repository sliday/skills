#include <arm_neon.h>
#include <ctype.h>
#include <stdio.h>
#include <stdint.h>
typedef uint8x16_t V;
#define K(x) vdupq_n_u8(x)
static uint8_t t2[32]; static int bad;
#define OP2(i) ({V r;__asm__(i " %0.16b,%1.16b,%2.16b":"=w"(r):"w"(a),"w"(b));r;})
static V o2(int op,V a,V b){switch(op){case 0:return OP2("add");case 1:return OP2("cmhi");case 2:return OP2("cmgt");case 3:return OP2("uhsub");case 4:return OP2("mul");case 5:return OP2("eor");case 6:return OP2("and");default:return OP2("cmeq");}}
enum{ADD,CMHI,CMGT,UHSUB,MUL,EOR,AND,CMEQ};
static V tb2(const uint8_t*t,V i){return vqtbl2q_u8(vld1q_u8_x2(t),i);}
static V digit(V x){return o2(CMHI,o2(ADD,x,K(0xc6)),K(0xf5));}
static V upper(V x){return o2(CMGT,o2(ADD,x,K(0x25)),K(0x65));}
static V alpha(V x){for(int i=0;i<32;i++)t2[i]=(i&15)<3?0:255;return tb2(t2,o2(UHSUB,x,K(0x3b)));}
static V space(V x){for(int i=0;i<32;i++)t2[i]=(i<5||i==23)?255:0;return tb2(t2,o2(ADD,x,K(0xf7)));}
static V alnum(V x){return o2(AND,o2(CMHI,o2(MUL,x,K(0xf8)),K(0x28)),o2(CMGT,o2(EOR,x,K(0x0f)),K(0x35)));}
static V json(V x){V e=o2(CMEQ,x,K(0x5c)),r;__asm__(".arch_extension sha3\nbcax %0.16b,%1.16b,%2.16b,%3.16b":"=w"(r):"w"(K(2)),"w"(x),"w"(e));return o2(CMHI,K(0x21),r);}
static V hexv(V x){for(int i=0;i<32;i++)t2[i]=i>=1&&i<=6?9+i:i>=16&&i<26?i-16:0;return tb2(t2,o2(AND,x,K(0x1f)));}
#define CK(n,f,pre,want) {int b=0;for(int c=0;c<256;c++)if(pre){uint8_t g=vgetq_lane_u8(f(K(c)),0);if(g!=(uint8_t)(want))b++;}printf("%-6s %d wrong\n",n,b);bad+=b;}
int main(){CK("digit",digit,1,c>='0'&&c<='9'?255:0)CK("upper",upper,1,c>='A'&&c<='Z'?255:0)CK("alpha",alpha,1,c<128&&isalpha(c)?255:0)
CK("space",space,1,c<128&&isspace(c)?255:0)CK("alnum",alnum,1,c<128&&isalnum(c)?255:0)CK("json",json,1,c<32||c=='"'||c==92?255:0)
CK("hexv",hexv,(c<128&&isxdigit(c)),c<='9'?c-'0':(c|32)-'a'+10)
int b=0;for(uint32_t x=0;x<256;x++){uint32_t w8,r;__asm__("orr %w0,%w2,#0x55555555\nmadd %w1,%w2,%w0,%w2\nlsr %w1,%w1,#30":"=&r"(w8),"=&r"(r):"r"(x));b+=r!=x%3;}printf("x%%3 %d wrong\n",b);return bad+b;}
