// Memory, TLB, branch and cache-line-sharing bench behind references/apple-silicon-tuning.md (macOS arm64).
// cc -O2 -mcpu=native membench.c -o membench && ./membench P ltmi      Bandwidth mode (b) skips its SME rows without SME2.
// Cycles come from thread_selfcounts(2,...): per-thread {instructions, cycles} per core type, no root needed.
// P or E is requested through QoS; samples that ran on the other core type are dropped. Mode f needs two P clusters.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <pthread.h>
#include <stdatomic.h>
#include <sys/mman.h>
#include <sys/qos.h>
#include <sys/sysctl.h>
#include <unistd.h>
extern int thread_selfcounts(uint32_t kind, void*buf, size_t n);
static inline uint64_t cnt(){uint64_t v;__asm__ volatile("isb\nmrs %0,cntvct_el0":"=r"(v));return v;}
static int LV; typedef struct{uint64_t l[2][2];}C;
typedef struct{double cy,ns;int ok;}R; static C a0;static uint64_t t0;
static void beg(){thread_selfcounts(2,&a0,sizeof a0);t0=cnt();}
static R end(){C b;uint64_t t=cnt();thread_selfcounts(2,&b,sizeof b);R r={b.l[LV][1]-a0.l[LV][1],t-t0,b.l[1-LV][1]==a0.l[1-LV][1]};return r;}
static uint64_t rs=88172645463325252ull;static uint64_t rnd(){rs^=rs<<13;rs^=rs>>7;rs^=rs<<17;return rs;}
static void*chain(char*b,size_t n,size_t stride,int jitter){ /* Sattolo cycle over n slots */
 uint32_t*p=malloc(n*4);for(size_t i=0;i<n;i++)p[i]=i;for(size_t i=n-1;i>0;i--){size_t j=rnd()%i;uint32_t t=p[i];p[i]=p[j];p[j]=t;}
#define AD(i) (b+(i)*stride+(jitter?(((i)*37)%(stride/128))*128:0))
 for(size_t i=0;i<n;i++)*(void**)AD((size_t)i)=AD((size_t)p[i]);free(p);return AD(0);}
static void*chase(void*p,long n){__asm__ volatile("1:\n.rept 16\nldr %0,[%0]\n.endr\nsubs %1,%1,#16\nb.gt 1b":"+r"(p),"+r"(n)::"cc","memory");return p;}
static void lat(const char*nm,char*buf,size_t n,size_t stride,int jit){void*p=chain(buf,n,stride,jit);p=chase(p,n<200000?n*2:n);
 long it=n<4096?16384:(n*1<400000?n:400000);double mc=1e18,mn=1e18;int good=0;for(int r=0;r<(n<100000?60:12)*2&&good<(n<100000?60:12);r++){beg();p=chase(p,it);R x=end();if(!x.ok)continue;good++;if(x.cy<mc)mc=x.cy;if(x.ns<mn)mn=x.ns;}
 printf("%s size %8zuK n %7zu: %7.2f cyc %7.2f ns (good %d)\n",nm,n*stride/1024,n,(mc-400)/it,mn/it,good);fflush(stdout);}
static void rd_q(char*b,size_t n){__asm__ volatile("1:\nldp q0,q1,[%0]\nldp q2,q3,[%0,#32]\nldp q4,q5,[%0,#64]\nldp q6,q7,[%0,#96]\nadd %0,%0,#128\nsubs %1,%1,#128\nb.gt 1b":"+r"(b),"+r"(n)::"cc","memory","v0","v1","v2","v3","v4","v5","v6","v7");}
static void wr_q(char*b,size_t n){__asm__ volatile("movi v0.16b,#1\n1:\nstp q0,q0,[%0]\nstp q0,q0,[%0,#32]\nstp q0,q0,[%0,#64]\nstp q0,q0,[%0,#96]\nadd %0,%0,#128\nsubs %1,%1,#128\nb.gt 1b":"+r"(b),"+r"(n)::"cc","memory","v0");}
static void wr_np(char*b,size_t n){__asm__ volatile("movi v0.16b,#1\n1:\nstnp q0,q0,[%0]\nstnp q0,q0,[%0,#32]\nstnp q0,q0,[%0,#64]\nstnp q0,q0,[%0,#96]\nadd %0,%0,#128\nsubs %1,%1,#128\nb.gt 1b":"+r"(b),"+r"(n)::"cc","memory","v0");}
static void zva(char*b,size_t n){__asm__ volatile("1:\ndc zva,%0\nadd %0,%0,#64\nsubs %1,%1,#64\nb.gt 1b":"+r"(b),"+r"(n)::"cc","memory");}
#define SMC "p0","p8","z0","z1","z2","z3","z4","z5","z6","z7","z8","z9","z10","z11","z12","z13","z14","z15","z16","z17","z18","z19","z20","z21","z22","z23","z24","z25","z26","z27","z28","z29","z30","z31","za"
__attribute__((target("sme2"),noinline)) static void rd_sme(char*b,size_t n){__asm__ volatile("smstart\nptrue pn8.b\n1:\nld1b {z0.b-z3.b},pn8/z,[%0]\nld1b {z4.b-z7.b},pn8/z,[%0,#4,mul vl]\nadd %0,%0,#512\nsubs %1,%1,#512\nb.gt 1b\nsmstop":"+r"(b),"+r"(n)::"cc","memory","d8","d9","d10","d11","d12","d13","d14","d15","d0","d1","d2","d3","d4","d5","d6","d7");}
__attribute__((target("sme2"),noinline)) static void rd_sme1(char*b,size_t n){__asm__ volatile("smstart\nptrue pn8.b\n1:\nldr z0,[%0]\nldr z1,[%0,#1,mul vl]\nldr z2,[%0,#2,mul vl]\nldr z3,[%0,#3,mul vl]\nadd %0,%0,#256\nsubs %1,%1,#256\nb.gt 1b\nsmstop":"+r"(b),"+r"(n)::"cc","memory","d8","d9","d10","d11","d12","d13","d14","d15","d0","d1","d2","d3");}
__attribute__((target("sme2"),noinline)) static void rd_za(char*b,size_t n){__asm__ volatile("smstart\nmov w12,#0\n1:\nldr za[w12,#0],[%0]\nldr za[w12,#1],[%0,#1,mul vl]\nldr za[w12,#2],[%0,#2,mul vl]\nldr za[w12,#3],[%0,#3,mul vl]\nadd %0,%0,#256\nsubs %1,%1,#256\nb.gt 1b\nsmstop":"+r"(b),"+r"(n)::"cc","memory","x12","d8","d9","d10","d11","d12","d13","d14","d15");}
__attribute__((target("sme2"),noinline)) static void wr_sme(char*b,size_t n){__asm__ volatile("smstart\nptrue pn8.b\n1:\nst1b {z0.b-z3.b},pn8,[%0]\nst1b {z4.b-z7.b},pn8,[%0,#4,mul vl]\nadd %0,%0,#512\nsubs %1,%1,#512\nb.gt 1b\nsmstop":"+r"(b),"+r"(n)::"cc","memory","d8","d9","d10","d11","d12","d13","d14","d15");}
__attribute__((noinline)) static void do_ms(char*b,size_t n){memset(b,1,n);} static void do_mc(char*b,size_t n){memcpy(b+n/2,b,n/2);}
static void bw(const char*nm,void(*f)(char*,size_t),char*b,size_t n){size_t tot=n<(1<<20)?(4<<20):(n<(64<<20)?n*2:n);long k=tot/n;double mn=1e18,mc=1e18;for(int i=0;i<2;i++)f(b,n);for(int r=0,g=0;r<60&&g<25;r++){beg();for(long i=0;i<k;i++){f(b,n);__asm__ volatile("":::"memory");}R x=end();if(!x.ok)continue;g++;if(x.ns<mn)mn=x.ns;if(x.cy<mc)mc=x.cy;}
 printf("  %-14s %7.1f B/cyc %7.1f GB/s\n",nm,n*k/mc,n*k/mn);fflush(stdout);}
/* branch mispredict */
static uint64_t br(uint8_t*p,long n){uint64_t s=0;__asm__ volatile("1:\nldrb w9,[%1],#1\ncbz w9,2f\nadd %0,%0,#1\n2:\nadd %0,%0,#3\nsubs %2,%2,#1\nb.ne 1b":"+r"(s),"+r"(p),"+r"(n)::"x9","cc","memory");return s;}
static uint64_t sel(uint8_t*p,long n){uint64_t s=0;__asm__ volatile("1:\nldrb w9,[%1],#1\ncmp w9,#0\ncinc %0,%0,ne\nadd %0,%0,#3\nsubs %2,%2,#1\nb.ne 1b":"+r"(s),"+r"(p),"+r"(n)::"x9","cc","memory");return s;}
static double minc(uint64_t(*f)(uint8_t*,long),uint8_t*p,long n){double m=1e18;for(int r=0;r<60;r++){beg();f(p,n);R x=end();if(x.ok&&x.cy<m)m=x.cy;}return m/n;}

static int NE=4,PC=6; // E cores come first in cpu numbering, then P clusters
#define CL(c) ((int)(c)<NE?0:1+((int)(c)-NE)/PC)
static char*fs;static _Atomic int ep,rdy,okk,done;static size_t OF[2];static int KD,WANT;static double NS[2];static _Atomic int cpu_[2];
static void body(int id){char*p=fs+OF[id];long n=20000;size_t c;uint64_t t=cnt();
 if(KD==0)__asm__ volatile("1: ldadd x9,x10,[%1]\nsubs %0,%0,#1\nb.ne 1b":"+r"(n):"r"(p):"x9","x10","cc","memory");
 else __asm__ volatile("1: ldr x9,[%1]\nadd x9,x9,#1\nstr x9,[%1]\nsubs %0,%0,#1\nb.ne 1b":"+r"(n):"r"(p):"x9","cc","memory");
 NS[id]=(cnt()-t)/20000.0;pthread_cpu_number_np(&c);atomic_store(&cpu_[id],(int)c);}
static void*T2(void*u){pthread_set_qos_class_self_np(QOS_CLASS_USER_INTERACTIVE,0);int e=0;while(1){while(atomic_load(&ep)==e)if(done)return 0;e++;size_t c;pthread_cpu_number_np(&c);atomic_store(&cpu_[1],(int)c);atomic_store(&rdy,e);while(atomic_load(&okk)/2!=e);if(okk&1)body(1);atomic_store(&rdy,-e);}}
static int cmpd(const double*a,const double*b){return *a<*b?-1:*a>*b;}
int main(int c,char**v){if(c!=3||(strcmp(v[1],"P")&&strcmp(v[1],"E"))||strspn(v[2],"ltbmfi")!=strlen(v[2])){puts("usage: membench P|E modes (l latency, t TLB, b bandwidth, m mispredict, f sharing, i load-use)");return 2;}size_t zz=4;sysctlbyname("hw.perflevel1.logicalcpu",&NE,&zz,0,0);zz=4;sysctlbyname("hw.perflevel0.cpusperl2",&PC,&zz,0,0);LV=v[1][0]=='E';pthread_set_qos_class_self_np(LV?QOS_CLASS_BACKGROUND:QOS_CLASS_USER_INTERACTIVE,0);const char*w=v[2];
 size_t S=(size_t)(LV?256:1024)<<20;char*b=mmap(0,S,3,MAP_ANON|MAP_PRIVATE,-1,0);
 if(strchr(w,'l')){size_t mx=LV?128<<10:512<<10;puts("latency, random cycle, 128B stride");size_t ks[]={32,64,96,128,160,256,1024,3072,4096,6144,8192,12288,16384,20480,32768,49152,65536,131072,262144,524288};for(int q=0;q<20&&ks[q]<=mx;q++){size_t k=ks[q];lat("chase",b,k*1024/128,128,0);}}
 if(strchr(w,'t')){puts("TLB: one line per 16K page, line jittered");size_t ps[]={16,64,96,128,160,192,224,256,320,512,1024,2048,3072,3584,4096,5120,8192,16384};for(int i=0;i<(LV?15:18);i++)lat("pages",b,ps[i],16384,1);
   puts("same line count, packed 128B");for(int i=1;i<(LV?15:18);i+=2)lat("packed",b,ps[i],128,0);}
 int sme=0;size_t sz_=4;if(strchr(w,'b')&&(sysctlbyname("hw.optional.arm.FEAT_SME2",&sme,&sz_,0,0)||!sme))puts("no SME2 here: SME rows skipped");
 if(strchr(w,'b')){size_t sz[]={32<<10,96<<10,1<<20,8<<20,32<<20,(size_t)(LV?128:512)<<20};for(int i=0;i<6;i++){printf("bandwidth size %zuK\n",sz[i]>>10);bw("ldp q read",rd_q,b,sz[i]);bw("stp q write",wr_q,b,sz[i]);bw("stnp q write",wr_np,b,sz[i]);bw("dc zva",zva,b,sz[i]);bw("memset",do_ms,b,sz[i]);bw("memcpy(half)",do_mc,b,sz[i]);if(!sme)continue;bw("sme ld1b x4",rd_sme,b,sz[i]);bw("sme ldr z",rd_sme1,b,sz[i]);bw("sme ldr za",rd_za,b,sz[i]);bw("sme st1b x4",wr_sme,b,sz[i]);}}
 if(strchr(w,'m')){long n=200000;uint8_t*p=malloc(n);long ones=0;memset(p,0,n);double z=minc(br,p,n);memset(p,1,n);double o=minc(br,p,n);for(long i=0;i<n;i++)ones+=p[i]=rnd()>>33&1;double r=minc(br,p,n),s=minc(sel,p,n);
  printf("branch all0 %.3f all1 %.3f random %.3f csel-random %.3f cyc/iter; mispredict cost ~ %.1f cyc (assuming 50%% missed)\n",z,o,r,s,(r-(z+o)/2)/.5);
  for(int per=16;per<=65536;per*=4){for(long i=0;i<n;i++)p[i]=i<per?(rnd()>>33&1):p[i-per];printf("  random pattern repeated with period %d: %.3f cyc/iter\n",per,minc(br,p,n));}}


 if(strchr(w,'f')){fs=b+(1<<20);pthread_t t;pthread_create(&t,0,T2,0);int e=0;struct{int a,d;}ds[]={{0,0},{0,8},{0,56},{0,64},{64,64},{0,128},{0,192},{0,256},{0,16384}};
  for(KD=0;KD<2;KD++)for(int d=0;d<9;d++){OF[0]=ds[d].a;OF[1]=ds[d].a+ds[d].d;static double v_[2][5000];int n[2]={0,0};uint64_t T0=cnt();
   while((n[0]<150||n[1]<150)&&cnt()-T0<6000000000ull){usleep(20);e++;atomic_store(&ep,e);while(atomic_load(&rdy)!=e);size_t c;pthread_cpu_number_np(&c);int a=CL(c),z=CL(cpu_[1]),oc=cpu_[1];int q=a!=z;int ok=a&&z&&n[q]<5000&&(int)c!=oc&&n[q]<150;atomic_store(&okk,e*2+ok);if(ok)body(0);while(atomic_load(&rdy)!=-e);if(ok&&cpu_[0]==(int)c&&cpu_[1]==oc)v_[q][n[q]++]=(NS[0]+NS[1])/2;}
   for(int q=0;q<2;q++){qsort(v_[q],n[q],8,(int(*)(const void*,const void*))cmpd);printf("sharing %-11s off %2d dist %5d %s: n %3d p10 %.2f median %.2f ns/op\n",KD?"ldr+add+str":"ldadd",ds[d].a,ds[d].d,q?"cross-cluster":"same-cluster ",n[q],n[q]?v_[q][n[q]/10]:0,n[q]?v_[q][n[q]/2]:0);}fflush(stdout);}done=1;pthread_join(t,0);}
 if(strchr(w,'i')){ /* indexed chase: offsets */ long n=512;uint64_t*o=(uint64_t*)b;uint32_t pm[512];for(int i=0;i<n;i++)pm[i]=i;for(long i=n-1;i>0;i--){long j=rnd()%i;uint32_t t=pm[i];pm[i]=pm[j];pm[j]=t;}
  #define CH(nm,init,insn,per) {for(int i=0;i<n;i++){init;}uint64_t x=0;double m=1e18;for(int r=0;r<80;r++){beg();long k=4000;__asm__ volatile("1:\n.rept 8\n" insn "\n.endr\nsubs %1,%1,#8\nb.gt 1b":"+r"(x),"+r"(k):"r"(b):"cc","x9","v0","v1","memory");R z=end();if(z.ok&&z.cy<m)m=z.cy;}printf("%-34s %.2f cyc\n",nm,(m-400)/4000);}
  CH("ldr x,[b,x]",o[i*16]=pm[i]*128,"ldr %0,[%2,%0]",1) CH("ldr x,[b,x,lsl#3]",o[i*16]=pm[i]*16,"ldr %0,[%2,%0,lsl #3]",1) CH("ldr w,[b,w,uxtw #2]",o[i*16]=pm[i]*32,"ldr %w0,[%2,%w0,uxtw #2]",1)
  CH("ldrb+lsl",((uint8_t*)b)[i*128]=pm[i],"ldrb %w0,[%2,%0,lsl #0]\nlsl %0,%0,#7",1) CH("ldr d,[b,x]+fmov x,d",o[i*16]=pm[i]*128,"ldr d0,[%2,%0]\nfmov %0,d0",1) CH("ldr q,[b,x]+fmov x,d",o[i*16]=pm[i]*128,"ldr q0,[%2,%0]\nfmov %0,d0",1) CH("ldr x then add (same line)",o[i*16]=pm[i]*128,"add x9,%2,%0\nldr %0,[x9]",1) CH("ldur x crossing 64B",*(uint64_t*)(b+i*128+60)=pm[i]*128,"add x9,%0,#60\nldr %0,[%2,x9]",1) CH("same, not crossing",*(uint64_t*)(b+i*128+32)=pm[i]*128,"add x9,%0,#32\nldr %0,[%2,x9]",1) CH("ldp x,x",o[i*16]=pm[i]*128,"add x9,%2,%0\nldp %0,x9,[x9]",1)
 }
}
