#include <stdint.h>
#include <stdio.h>
#include <sys/mman.h>
static uint64_t s=88172645463325252ull;
static uint64_t r(void){s^=s<<13;s^=s>>7;s^=s<<17;uint64_t k=s>>60;return k<3?s&15:k<5?~(s&15):k<7?1ull<<(s&63):k==7?s&0x00ff00ffff00ff00ull:s>>(s&31);}
static uint64_t lerp(uint32_t a,uint32_t b,uint32_t t){uint64_t o=0;for(int i=0;i<4;i++){unsigned v=(a>>8*i&255)*(255-t)+(b>>8*i&255)*t;v+=0;unsigned q=(v+128)>>8;q=(v+q+128)>>8;o|=(uint64_t)q<<8*i;}return o;}
static uint8_t buf[64],out[64],*pg;
static uint8_t *digs(void){static uint8_t d[9];uint64_t x=r()*0x9e3779b97f4a7c15ull>>8;for(int i=0;i<8;i++)d[i]=48+x%10,x/=10;return d;}
int64_t clamp(int64_t x,int64_t lo,int64_t hi);static int64_t o_clamp(int64_t x,int64_t lo,int64_t hi){return x<lo?lo:x>hi?hi:x;}
int64_t abs64(int64_t x);static int64_t o_abs64(int64_t x){return x<0?(int64_t)-(uint64_t)x:x;}
uint64_t subsat(uint64_t a,uint64_t b);static uint64_t o_subsat(uint64_t a,uint64_t b){return a>b?a-b:0;}
uint64_t addsat(uint64_t a,uint64_t b);static uint64_t o_addsat(uint64_t a,uint64_t b){return a+b<a?~0ull:a+b;}
uint64_t both(uint64_t a,uint64_t b);static uint64_t o_both(uint64_t a,uint64_t b){return a==3&&b<9;}
uint64_t inrange(uint64_t x,uint64_t lo,uint64_t len);static uint64_t o_inrange(uint64_t x,uint64_t lo,uint64_t len){return x>=lo&&x-lo<len;}
uint64_t mask(uint64_t n);static uint64_t o_mask(uint64_t n){return n?~0ull>>(64-n):0;}
uint64_t lowbit(uint64_t x);static uint64_t o_lowbit(uint64_t x){return x?__builtin_ctzll(x):64;}
uint64_t reach(const uint64_t*a,uint64_t s,uint64_t m);static uint64_t o_reach(const uint64_t*a,uint64_t s,uint64_t m){uint64_t v=s&m,w;do{w=v;for(int i=0;i<64;i++)if(v>>i&1)v|=a[i]&m;}while(v!=w);return v;}
uint64_t poplow(uint64_t x);static uint64_t o_poplow(uint64_t x){return x&(x-1);}
uint64_t ispow2(uint64_t x);static uint64_t o_ispow2(uint64_t x){return x&&!(x&(x-1));}
uint64_t popcnt(uint64_t x);static uint64_t o_popcnt(uint64_t x){return __builtin_popcountll(x);}
uint64_t field(uint64_t x);static uint64_t o_field(uint64_t x){return (x>>12&255)*4;}
uint64_t roundup(uint64_t x);static uint64_t o_roundup(uint64_t x){return (x+63)&~63ull;}
uint64_t haszero(uint64_t x);static uint64_t o_haszero(uint64_t x){return ({int r=0;for(int i=0;i<8;i++)r|=!(x>>8*i&255);r;});}
uint64_t pack8(uint64_t x,uint64_t m);static uint64_t o_pack8(uint64_t x,uint64_t m){return ({uint64_t o=0;int k=0;for(int i=0;i<8;i++)if(m>>8*i&255)o|=(x>>8*i&255)<<8*k++;o;});}
uint64_t mod12(uint32_t x);static uint64_t o_mod12(uint32_t x){return (uint64_t)(x/12)<<32|x%12;}
uint64_t mulhi(uint64_t a,uint64_t b);static uint64_t o_mulhi(uint64_t a,uint64_t b){return (unsigned __int128)a*b>>64;}
uint64_t lerp8(uint32_t a,uint32_t b,uint32_t t);static uint64_t o_lerp8(uint32_t a,uint32_t b,uint32_t t){return lerp(a,b,t);}
uint64_t div10(uint64_t x);static uint64_t o_div10(uint64_t x){return x/10;}
uint64_t sin16(uint64_t x);static uint64_t o_sin16(uint64_t x){int16_t p=x,q=(int16_t)(p<0?-p:p)^0x7fff;return (int64_t)((2*(int)p*q)>>16);}
uint64_t bitflip8(uint64_t x);static uint64_t o_bitflip8(uint64_t x){return ({uint64_t o=0;for(int i=0;i<8;i++)for(int j=0;j<8;j++)o|=(x>>(8*i+j)&1)<<(8*j+i);o;});}
uint64_t prefixxor(uint64_t x);static uint64_t o_prefixxor(uint64_t x){return ({uint64_t o=0,c=0;for(int i=0;i<64;i++){c^=x>>i&1;o|=c<<i;}o;});}
uint64_t mum(uint64_t a,uint64_t b);static uint64_t o_mum(uint64_t a,uint64_t b){return ({unsigned __int128 m=(unsigned __int128)a*b;(uint64_t)m^(uint64_t)(m>>64);});}
uint64_t crc32c8(uint64_t x,uint32_t c);static uint64_t o_crc32c8(uint64_t x,uint32_t c){return ({uint64_t v=x^c;for(int i=0;i<64;i++)v=v&1?v>>1^0x82f63b78:v>>1;v;});}
uint64_t bucket(uint64_t h,uint32_t n);static uint64_t o_bucket(uint64_t h,uint32_t n){return (uint64_t)(uint32_t)(h>>32)*n>>32;}
uint64_t find16(const uint8_t *p,uint64_t c);static uint64_t o_find16(const uint8_t *p,uint64_t c){return ({int i=0;while(i<16&&p[i]!=c)i++;i;});}
uint64_t count16(const uint8_t *p,uint64_t c);static uint64_t o_count16(const uint8_t *p,uint64_t c){return ({int k=0;for(int i=0;i<16;i++)k+=p[i]<c;k;});}
uint64_t hex16(uint64_t x);static uint64_t o_hex16(uint64_t x){return ({uint64_t r=0;for(int i=0;i<8;i++){int n=x>>4*(7-i)&15;r|=(uint64_t)(n<10?48+n:87+n)<<8*i;}r;});}
uint64_t diff16(const uint8_t *p,const uint8_t *q);static uint64_t o_diff16(const uint8_t *p,const uint8_t *q){return ({int i=0;while(i<16&&p[i]==q[i])i++;i;});}
uint64_t sumtail(const uint8_t *p,uint64_t n);static uint64_t o_sumtail(const uint8_t *p,uint64_t n){uint64_t v=0;for(uint64_t i=0;i<n;i++)v+=p[i];return v;}
uint64_t argmax16(const uint8_t *p);static uint64_t o_argmax16(const uint8_t *p){return ({int k=0;for(int i=1;i<16;i++)if(p[i]>p[k])k=i;k;});}
uint64_t tail8(const uint8_t *p,uint64_t n);static uint64_t o_tail8(const uint8_t *p,uint64_t n){return ({uint64_t v=0;for(uint64_t i=0;i<n;i++)v|=(uint64_t)p[i]<<8*i;v;});}
uint64_t flip4x4(uint32_t *d,const uint32_t *p);static uint64_t o_flip4x4(uint32_t *d,const uint32_t *p){return ({int k=1;for(int i=0;i<4;i++)for(int j=0;j<4;j++)k&=d[4*j+i]==p[4*i+j];k?(uint64_t)d:0;});}
uint64_t flip8x8(uint8_t *d,const uint8_t *p);static uint64_t o_flip8x8(uint8_t *d,const uint8_t *p){return ({int k=1;for(int i=0;i<8;i++)for(int j=0;j<8;j++)k&=d[8*j+i]==p[8*i+j];k?(uint64_t)d:0;});}
uint64_t ascii16(const uint8_t *p);static uint64_t o_ascii16(const uint8_t *p){return ({int k=1;for(int i=0;i<16;i++)k&=p[i]<128;k;});}
uint64_t upper8(uint64_t x);static uint64_t o_upper8(uint64_t x){return ({uint64_t o=0;for(int i=0;i<8;i++){uint8_t c=x>>8*i;if(c>96&&c<123)c-=32;o|=(uint64_t)c<<8*i;}o;});}
uint64_t parse8(const uint8_t *p);static uint64_t o_parse8(const uint8_t *p){return ({uint64_t v=0;for(int i=0;i<8;i++)v=v*10+p[i]-48;v;});}
uint64_t print8(uint64_t x);static uint64_t o_print8(uint64_t x){return ({uint64_t o=0;for(int i=7;i>=0;i--){o|=(48+x%10)<<8*i;x/=10;}o;});}
void putn(uint8_t *d,uint64_t lo,uint64_t hi,uint64_t n);
int main(void){int bad=0,n=0;pg=mmap(0,32768,3,MAP_ANON|MAP_PRIVATE,-1,0);mprotect(pg+16384,16384,0);for(int i=0;i<16384;i++)pg[i]=r()*31>>3;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();int64_t a0=r();int64_t a1=(int64_t)r()>>1;int64_t a2=a1+(int64_t)(r()>>2);uint64_t g=clamp(a0,a1,a2),w=o_clamp(a0,a1,a2);if(g!=w){printf("FAIL clamp: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();int64_t a0=r();uint64_t g=abs64(a0),w=o_abs64(a0);if(g!=w){printf("FAIL abs64: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint64_t a0=r();uint64_t a1=r();uint64_t g=subsat(a0,a1),w=o_subsat(a0,a1);if(g!=w){printf("FAIL subsat: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint64_t a0=r();uint64_t a1=r();uint64_t g=addsat(a0,a1),w=o_addsat(a0,a1);if(g!=w){printf("FAIL addsat: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint64_t a0=r();uint64_t a1=r();uint64_t g=both(a0,a1),w=o_both(a0,a1);if(g!=w){printf("FAIL both: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint64_t a0=r();uint64_t a1=r()>>1;uint64_t a2=r()>>1;uint64_t g=inrange(a0,a1,a2),w=o_inrange(a0,a1,a2);if(g!=w){printf("FAIL inrange: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint64_t a0=r()&63;uint64_t g=mask(a0),w=o_mask(a0);if(g!=w){printf("FAIL mask: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint64_t a0=r();uint64_t g=lowbit(a0),w=o_lowbit(a0);if(g!=w){printf("FAIL lowbit: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint64_t a0=r();uint64_t g=poplow(a0),w=o_poplow(a0);if(g!=w){printf("FAIL poplow: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint64_t a0=r();uint64_t g=ispow2(a0),w=o_ispow2(a0);if(g!=w){printf("FAIL ispow2: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint64_t a0=r();uint64_t g=popcnt(a0),w=o_popcnt(a0);if(g!=w){printf("FAIL popcnt: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint64_t a0=r();uint64_t g=field(a0),w=o_field(a0);if(g!=w){printf("FAIL field: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint64_t a0=r();uint64_t g=roundup(a0),w=o_roundup(a0);if(g!=w){printf("FAIL roundup: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint64_t a0=r();uint64_t g=haszero(a0),w=o_haszero(a0);if(g!=w){printf("FAIL haszero: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint64_t a0=r();uint64_t a1=((r()>>3)&0x0101010101010101ull)*255;uint64_t g=pack8(a0,a1),w=o_pack8(a0,a1);if(g!=w){printf("FAIL pack8: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint32_t a0=r();uint64_t g=mod12(a0),w=o_mod12(a0);if(g!=w){printf("FAIL mod12: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint64_t a0=r();uint64_t a1=r();uint64_t g=mulhi(a0,a1),w=o_mulhi(a0,a1);if(g!=w){printf("FAIL mulhi: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint32_t a0=r();uint32_t a1=r();uint32_t a2=r()&255;uint64_t g=lerp8(a0,a1,a2),w=o_lerp8(a0,a1,a2);if(g!=w){printf("FAIL lerp8: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint64_t a0=r();uint64_t g=div10(a0),w=o_div10(a0);if(g!=w){printf("FAIL div10: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint64_t a0=r();uint64_t g=sin16(a0),w=o_sin16(a0);if(g!=w){printf("FAIL sin16: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint64_t a0=r();uint64_t g=bitflip8(a0),w=o_bitflip8(a0);if(g!=w){printf("FAIL bitflip8: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint64_t a0=r();uint64_t g=prefixxor(a0),w=o_prefixxor(a0);if(g!=w){printf("FAIL prefixxor: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint64_t a0=r();uint64_t a1=r();uint64_t g=mum(a0,a1),w=o_mum(a0,a1);if(g!=w){printf("FAIL mum: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint64_t a0=r();uint32_t a1=r();uint64_t g=crc32c8(a0,a1),w=o_crc32c8(a0,a1);if(g!=w){printf("FAIL crc32c8: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint64_t a0=r();uint32_t a1=r();uint64_t g=bucket(a0,a1),w=o_bucket(a0,a1);if(g!=w){printf("FAIL bucket: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();const uint8_t * a0=buf+(r()&31);uint64_t a1=r()&255;uint64_t g=find16(a0,a1),w=o_find16(a0,a1);if(g!=w){printf("FAIL find16: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();const uint8_t * a0=buf+(r()&31);uint64_t a1=r()&255;uint64_t g=count16(a0,a1),w=o_count16(a0,a1);if(g!=w){printf("FAIL count16: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint64_t a0=r();uint64_t g=hex16(a0),w=o_hex16(a0);if(g!=w){printf("FAIL hex16: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();const uint8_t * a0=buf+(r()&31);const uint8_t * a1=(r()&1?a0:buf+(r()&31));uint64_t g=diff16(a0,a1),w=o_diff16(a0,a1);if(g!=w){printf("FAIL diff16: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();const uint8_t * a0=buf+(r()&31);uint64_t g=argmax16(a0),w=o_argmax16(a0);if(g!=w){printf("FAIL argmax16: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();const uint8_t * a0=pg+(r()&1?16384-8+(r()&7):r()&255);uint64_t a1=1+r()%(pg+16384-a0<8?pg+16384-a0:8);uint64_t g=tail8(a0,a1),w=o_tail8(a0,a1);if(g!=w){printf("FAIL tail8: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();const uint8_t * a0=pg+(r()&1?16384-16+(r()&15):r()&255);uint64_t a1=1+r()%(pg+16384-a0<16?pg+16384-a0:16);uint64_t g=sumtail(a0,a1),w=o_sumtail(a0,a1);if(g!=w){printf("FAIL sumtail: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint32_t * a0=(uint32_t*)out;const uint32_t * a1=(uint32_t*)(pg+(r()&255));uint64_t g=flip4x4(a0,a1),w=o_flip4x4(a0,a1);if(g!=w){printf("FAIL flip4x4: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint8_t * a0=out;const uint8_t * a1=pg+(r()&255);uint64_t g=flip8x8(a0,a1),w=o_flip8x8(a0,a1);if(g!=w){printf("FAIL flip8x8: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();const uint8_t * a0=buf+(r()&31);uint64_t g=ascii16(a0),w=o_ascii16(a0);if(g!=w){printf("FAIL ascii16: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint64_t a0=r();uint64_t g=upper8(a0),w=o_upper8(a0);if(g!=w){printf("FAIL upper8: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();const uint8_t * a0=digs();uint64_t g=parse8(a0),w=o_parse8(a0);if(g!=w){printf("FAIL parse8: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){if(!(i&7))for(int j=0;j<64;j++)buf[j]=r();uint64_t a0=r()%100000000;uint64_t g=print8(a0),w=o_print8(a0);if(g!=w){printf("FAIL print8: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  for(int i=0;i<200000;i++){uint64_t v[2]={r()*0x9e3779b97f4a7c15ull,r()*0x9e3779b97f4a7c15ull},k=r()&15;uint8_t b[48];for(int j=0;j<48;j++)b[j]=0xa5;uint8_t*q=i&1?b+16:pg+16384-k;uint8_t was=q[-1];putn(q,v[0],v[1],k);int f=q[-1]!=was;for(uint64_t j=0;j<k;j++)f|=q[j]!=((uint8_t*)v)[j];if(i&1)for(int j=k;j<32;j++)f|=q[j]!=0xa5;if(f){printf("FAIL putn: n %d\n",(int)k);bad++;break;}}n++;
  for(int i=0;i<20000;i++){uint64_t a[64];for(int j=0;j<64;j++){a[j]=i&1?1ull<<(r()*0x9e3779b97f4a7c15ull>>58):r();}uint64_t s0=1ull<<(r()*0x9e3779b97f4a7c15ull>>58),m=i&2?~0ull:r()*0x9e3779b97f4a7c15ull,g=reach(a,s0,m),w=o_reach(a,s0,m);if(g!=w){printf("FAIL reach: got %llx want %llx\n",(unsigned long long)g,(unsigned long long)w);bad++;break;}}n++;
  printf("idioms: %d checked, %d failed\n",n,bad);return bad!=0;}
