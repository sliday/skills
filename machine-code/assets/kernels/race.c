// Race harness for the kernels in this folder: fuzz against the C rival with guard pages on both sides,
// ABI canary, then interleaved timing with a 95% bootstrap interval. Build and run: ./run.sh [fuzz|time|all] [kernel]
#include <math.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/qos.h>
#include <sys/sysctl.h>
#include <unistd.h>
#ifdef ACCEL
#include <Accelerate/Accelerate.h>
#endif
typedef uint64_t u64; typedef uint8_t u8;
size_t json_scan(const u8*,size_t), json_scan_ref(const u8*,size_t), json_scan_intrin(const u8*,size_t);
size_t b64enc(char*,const u8*,size_t), b64enc_ref(char*,const u8*,size_t);
float dot_f32(const float*,const float*,size_t), dot_f32_sme(const float*,const float*,size_t), dot_f32_ref(const float*,const float*,size_t), dot_f32_fast(const float*,const float*,size_t);
int line_clear(uint16_t*,const uint16_t*), line_clear_ref(uint16_t*,const uint16_t*), line_clear_branchy(uint16_t*,const uint16_t*);
void sgemm_sq(float*,const float*,const float*,size_t), sgemm_sq_ref(float*,const float*,const float*,size_t);
u64 abi_call(void*f,u64 a,u64 b,u64 c,u64 d,u64*broken,float*fret);
int thread_selfcounts(uint32_t,void*,size_t);
static inline u64 tick(void){u64 v;__asm__ volatile("isb\nmrs %0,cntvct_el0":"=r"(v));return v;}
static double TICK_NS;
static u64 cycles(void){u64 c[2];thread_selfcounts(1,c,16);return c[1];}
static u64 rs=0x9E3779B97F4A7C15ull; static u64 rnd(void){rs^=rs<<13;rs^=rs>>7;rs^=rs<<17;return rs;}
static int fails,cases; extern int abi_sme;             // abi_sme: host has SME2; without it only the NEON kernels run
#define PG 16384
typedef struct{u8*lo;size_t cap;}G;                     // usable [lo, lo+cap), PROT_NONE page on each side
static G guard(size_t cap){cap=(cap+PG-1)&~(size_t)(PG-1);u8*m=mmap(0,cap+2*PG,3,MAP_ANON|MAP_PRIVATE,-1,0);mprotect(m,PG,0);mprotect(m+PG+cap,PG,0);return(G){m+PG,cap};}
static void*flush(G g,size_t n,int end){return end?g.lo+g.cap-n:g.lo;}
static void bad(const char*k,const char*w,size_t n){if(fails++<20)printf("FAIL %s: %s (n=%zu)\n",k,w,n);}
static const char*curk;static size_t curn;
static void on_trap(int sg){if(abi_sme)__asm__ volatile(".inst 0xd503467f"); // smstop: macOS enters handlers with streaming mode still on, and libc then traps forever
  char m[160];int l=snprintf(m,160,"FAIL %s: signal %d, outside its buffers or a wrecked stack (n=%zu)\n",curk?curk:"rival",sg,curn);write(1,m,l);_exit(1);}
static void traps(void){static char st[65536];stack_t a={st,sizeof st,0};sigaltstack(&a,0);struct sigaction x={.sa_handler=on_trap,.sa_flags=SA_ONSTACK|SA_RESETHAND};int g[]={SIGSEGV,SIGBUS,SIGILL,SIGTRAP};for(int i=0;i<4;i++)sigaction(g[i],&x,0);}
static u64 call(const char*k,void*f,u64 a,u64 b,u64 c,u64 d,size_t n,float*fr){u64 br=0;float t;curk=k;curn=n;u64 r=abi_call(f,a,b,c,d,&br,fr?fr:&t);curk=0;cases++;
  if(br){char m[256]="callee-saved state broken:";static const char*nm[]={"sp","x29","SVCR (smstop missing)","FPCR"};for(int i=0;i<23;i++)if(br>>i&1){size_t l=strlen(m);if(i>18)snprintf(m+l,256-l," %s",nm[i-19]);else snprintf(m+l,256-l," %c%d",i<11?'x':'d',i<11?18+i:i-3);}bad(k,m,n);}return r;}
static size_t pick(int i,size_t mx){return i<200?(size_t)i/2:rnd()%mx;}
static int on(const char*f,const char*k){return !f||!strcmp(k,f);}
static void fuzz(const char*f){
  G a=guard(1<<20),b=guard(1<<20),c=guard(1<<20),d=guard(1<<20);
  if(on(f,"jsonscan"))for(int i=0;i<40000;i++){size_t n=pick(i,700);u8*p=flush(a,n,i&1);for(size_t j=0;j<n;j++){do p[j]=rnd();while(p[j]<0x20||p[j]=='"'||p[j]=='\\');}
    int h=rnd()%4;while(n&&h--)p[rnd()%n]="\"\\\x1f\x00\x20\x21\x23\x5d\x5b\x80\xff\x0a"[rnd()%12];
    if(call("jsonscan",json_scan,(u64)p,n,0,0,n,0)!=json_scan_ref(p,n))bad("jsonscan","wrong index",n);
    if(json_scan_intrin(p,n)!=json_scan_ref(p,n))bad("jsonscan_intrin","wrong index",n);}
  if(on(f,"b64enc"))for(int i=0;i<20000;i++){size_t n=pick(i,500),o=(n+2)/3*4;u8*s=flush(a,n,i&1);char*x=flush(b,o,i&1),*y=(char*)c.lo;for(size_t j=0;j<n;j++)s[j]=rnd();
    if(call("b64enc",b64enc,(u64)x,(u64)s,n,0,n,0)!=b64enc_ref(y,s,n)||memcmp(x,y,o))bad("b64enc","wrong output",n);}
  if(on(f,"dotf32"))for(int i=0;i<20000;i++){size_t n=pick(i,1200);float*x=flush(a,n*4,i&1),*y=flush(b,n*4,i&1);double s=0,m=0;for(size_t j=0;j<n;j++){x[j]=(int)(rnd()%2001)-1000;y[j]=(int)(rnd()%7)-3;s+=x[j]*y[j];}(void)m; // integers: exact in any order
    float r;call("dotf32",dot_f32,(u64)x,(u64)y,n,0,n,&r);if(r!=(float)s)bad("dotf32","wrong sum",n);
    if(!abi_sme)continue;
    call("dotf32_sme",dot_f32_sme,(u64)x,(u64)y,n,0,n,&r);if(r!=(float)s)bad("dotf32_sme","wrong sum",n);}
  if(on(f,"lineclear"))for(int i=0;i<60000;i++){uint16_t*s=flush(a,48,i&1),*x=flush(b,48,i&1),y[24],z[24];int p=rnd()%9;for(int j=0;j<24;j++)s[j]=(int)(rnd()%8)<p?0x3ff:rnd()&0x3ff;
    int r=(int)call("lineclear",line_clear,(u64)x,(u64)s,0,0,24,0);if(r!=line_clear_ref(y,s)||memcmp(x,y,48))bad("lineclear","wrong board",24);
    if(r!=line_clear_branchy(z,s)||memcmp(y,z,48))bad("lineclear","rivals disagree",24);}
  if(abi_sme&&on(f,"sgemm"))for(int i=0;i<400;i++){size_t n=i<150?i/2:rnd()%130,o=n*n*4;float*x=flush(a,o,i&1),*y=flush(b,o,i&1),*z=flush(c,o,i&1),*w=(float*)d.lo;for(size_t j=0;j<n*n;j++){x[j]=(int)(rnd()%201)-100;y[j]=(int)(rnd()%201)-100;z[j]=NAN;}
    call("sgemm",sgemm_sq,(u64)z,(u64)x,(u64)y,n,n,0);sgemm_sq_ref(w,x,y,n);if(memcmp(z,w,o)){int dd=0;for(size_t j=0;j<n*n;j++)dd|=z[j]!=w[j];if(dd)bad("sgemm","wrong product",n);}}
  printf("fuzz: %d calls, %d failures\n",cases,fails);}
// ---- timing
static volatile u64 sink; static u8*A,*B,*C; static size_t N; static uint16_t(*bd)[24];
typedef u64(*Fn)(void);
#define W(nm,e) static u64 nm(void){return (u64)(e);}
W(js_h,json_scan(A,N)) W(js_r,json_scan_ref(A,N)) W(js_i,json_scan_intrin(A,N)) W(b_h,b64enc((char*)B,A,N)) W(b_r,b64enc_ref((char*)B,A,N))
W(d_h,dot_f32((float*)A,(float*)B,N)) W(d_s,dot_f32_sme((float*)A,(float*)B,N)) W(d_r,dot_f32_ref((float*)A,(float*)B,N)) W(d_f,dot_f32_fast((float*)A,(float*)B,N))
static u64 l_(int(*f)(uint16_t*,const uint16_t*)){u64 t=0;uint16_t o[24];for(int i=0;i<1024;i++)t+=f(o,bd[i])+o[23];return t;}
W(l_h,l_(line_clear)) W(l_r,l_(line_clear_ref)) W(l_b,l_(line_clear_branchy))
W(g_h,(sgemm_sq((float*)C,(float*)A,(float*)B,N),0)) W(g_r,(sgemm_sq_ref((float*)C,(float*)A,(float*)B,N),0))
#ifdef ACCEL
W(g_a,(cblas_sgemm(CblasRowMajor,CblasNoTrans,CblasNoTrans,(int)N,(int)N,(int)N,1,(float*)A,(int)N,(float*)B,(int)N,0,(float*)C,(int)N),0))
static u64 d_a(void){float r;vDSP_dotpr((float*)A,1,(float*)B,1,&r,N);return (u64)r;}
#endif
static int cmp(const void*a,const void*b){double x=*(double*)a,y=*(double*)b;return x<y?-1:x>y;}
static double med(double*v,int n){static double t[4096];memcpy(t,v,n*8);qsort(t,n,8,cmp);return t[n/2];}
static void race(const char*nm,Fn h,Fn r,double units,const char*un){enum{K=151};static double a[K],b[K],ca[K],cb[K],bs[500];
  double one=1e18,o2=1e18;for(int i=0;i<9;i++){u64 t=tick();sink+=h();double e=(tick()-t)*TICK_NS;if(e<one)one=e;t=tick();sink+=r();e=(tick()-t)*TICK_NS;if(e<o2)o2=e;if(one>1e7)break;} // warm minimum: a cold call would set the loop count too low
  int la=one<20000?20000/(one+1)+1:1,lb=o2<20000?20000/(o2+1)+1:1;double ov=1e18;for(int i=0;i<99;i++){u64 c0=cycles(),c1=cycles();if(c1-c0<ov)ov=c1-c0;}int k=(one*la+o2*lb)>3e6?61:K;
  for(int i=-3;i<k;i++)for(int s=0;s<2;s++){int isH=(i&1)^s;Fn f=isH?h:r;int l=isH?la:lb;u64 c0=cycles(),t0=tick();for(int j=0;j<l;j++)sink+=f();double ns=(tick()-t0)*TICK_NS/l,cy=((double)(cycles()-c0)-ov)/l;if(i<0)continue;if(isH){a[i]=ns;ca[i]=cy;}else{b[i]=ns;cb[i]=cy;}}
  double ratio=med(b,k)/med(a,k);for(int q=0;q<500;q++){static double x[K],y[K];for(int i=0;i<k;i++){int j=rnd()%k;x[i]=a[j];y[i]=b[j];}bs[q]=med(y,k)/med(x,k);}qsort(bs,500,8,cmp);
  qsort(ca,k,8,cmp);qsort(cb,k,8,cmp);double lo=one<o2?one:o2,z=lo<10?.25:lo<100?.05:.01; // dead band from A/A races (same code on both sides): up to 25% off under 10 ns, 6% under 25 ns
  const char*v=bs[12]>1+z?"WIN":bs[487]<1-z?"LOSS":"TIE";
  printf("%-38s hand %9.1f ns  rival %9.1f ns  x%.2f [%.2f, %.2f] %-4s  %.3g vs %.3g cyc/%s\n",nm,med(a,k),med(b,k),ratio,bs[12],bs[487],v,ca[k/10]/units,cb[k/10]/units,un);fflush(stdout);}
static void timing(const char*f){pthread_set_qos_class_self_np(QOS_CLASS_USER_INTERACTIVE,0);for(u64 t=tick();(tick()-t)*TICK_NS<2e8;)sink+=rnd(); // let the clock ramp up
  char nm[80];size_t S=(size_t)256<<20;A=mmap(0,S,3,MAP_ANON|MAP_PRIVATE,-1,0);B=mmap(0,S,3,MAP_ANON|MAP_PRIVATE,-1,0);C=mmap(0,S,3,MAP_ANON|MAP_PRIVATE,-1,0);
  if(on(f,"jsonscan")){memset(A,'a',S);size_t ns[]={8,24,64,1024,65536};for(int i=0;i<5;i++){N=ns[i];A[N-1]='"';snprintf(nm,80,"jsonscan n=%zu vs -O3",N);race(nm,js_h,js_r,N,"B");snprintf(nm,80,"jsonscan n=%zu vs intrinsics",N);race(nm,js_h,js_i,N,"B");A[N-1]='a';}}
  if(on(f,"b64enc")){for(size_t i=0;i<1<<20;i++)A[i]=rnd();size_t ns[]={12,47,192,3072,786432};for(int i=0;i<5;i++){N=ns[i];snprintf(nm,80,"b64enc n=%zu vs -O3",N);race(nm,b_h,b_r,N,"B in");}}
  if(on(f,"dotf32")){for(size_t i=0;i<S/4;i++){((float*)A)[i]=1+(i&7);((float*)B)[i]=1;}size_t ns[]={16,64,256,1024,4096,16384,262144,1048576,S/4};for(int i=0;i<9;i++){N=ns[i];
    snprintf(nm,80,"dot neon n=%zu vs -O3",N);race(nm,d_h,d_r,N,"elt");snprintf(nm,80,"dot neon n=%zu vs -Ofast",N);race(nm,d_h,d_f,N,"elt");if(!abi_sme)continue;
    snprintf(nm,80,"dot sme  n=%zu vs -Ofast",N);race(nm,d_s,d_f,N,"elt");
#ifdef ACCEL
    snprintf(nm,80,"dot sme  n=%zu vs vDSP",N);race(nm,d_s,d_a,N,"elt");
#endif
  }}
  if(on(f,"lineclear")){bd=(void*)A;for(int p=0;p<3;p++){for(int i=0;i<1024;i++)for(int j=0;j<24;j++)bd[i][j]=(p==0?rnd()%64==0:p==1?rnd()%6==0:0)?0x3ff:rnd()%0x3ff;const char*d[]={"1/64 rows full","1/6 rows full","none full"};
    snprintf(nm,80,"lineclear %s vs branchless C",d[p]);race(nm,l_h,l_r,1024,"board");snprintf(nm,80,"lineclear %s vs branchy C",d[p]);race(nm,l_h,l_b,1024,"board");}}
  if(abi_sme&&on(f,"sgemm")){size_t ns[]={4,8,16,32,64,256,1000};for(int i=0;i<7;i++){N=ns[i];for(size_t j=0;j<N*N;j++)((float*)A)[j]=((float*)B)[j]=1+(j&3);snprintf(nm,80,"sgemm n=%zu vs -O3",N);race(nm,g_h,g_r,(double)N*N*N,"fma");
#ifdef ACCEL
    snprintf(nm,80,"sgemm n=%zu vs Accelerate",N);race(nm,g_h,g_a,(double)N*N*N,"fma");
#endif
  }}}
int main(int c,char**v){u64 fq;__asm__("mrs %0,cntfrq_el0":"=r"(fq));TICK_NS=1e9/fq;const char*m=c>1?v[1]:"all",*f=c>2?v[2]:0;size_t z=4;
  if(sysctlbyname("hw.optional.arm.FEAT_SME2",&abi_sme,&z,0,0))abi_sme=0;if(getenv("NOSME"))abi_sme=0;
  static const char*ks[]={"jsonscan","b64enc","dotf32","lineclear","sgemm"};int ok=!f;for(int i=0;f&&i<5;i++)ok|=!strcmp(f,ks[i]);
  if(c>3||!ok||(strcmp(m,"fuzz")&&strcmp(m,"time")&&strcmp(m,"all"))){fprintf(stderr,"usage: run.sh [fuzz|time|all] [jsonscan|b64enc|dotf32|lineclear|sgemm]\n");return 2;}
  if(!abi_sme){puts("no SME2 here: the sgemm and dotf32_sme kernels are skipped");if(f&&!strcmp(f,"sgemm"))return 2;}traps();if(strcmp(m,"time"))fuzz(f);if(!fails&&strcmp(m,"fuzz"))timing(f);return fails!=0;}
