#!/bin/sh
# Usage: ./run.sh [fuzz|time|all] [jsonscan|b64enc|dotf32|lineclear|sgemm]   Apple silicon Mac.
# Without SME2 (M1 to M3) only the NEON kernels run. NOSME=1 forces that. OUT=dir keeps the binary.
# time runs RUNS=5 processes and prints the median ratio and its range. A verdict needs all of them to agree, else MIXED:
# the same binary can settle in a different branch-predictor-like state per process and shift a short rival up to 4x.
# Exit 0 ok, 1 wrong result, ABI break or guard-page hit, 2 usage or missing tool.
set -e
[ "$(uname -s) $(uname -m)" = "Darwin arm64" ] || { echo "kernels and racer are macOS arm64 only" >&2; exit 2; }
here=$(cd "$(dirname "$0")" && pwd)
if [ -n "$OUT" ]; then mkdir -p "$OUT"; out=$(cd "$OUT" && pwd); else out=$(mktemp -d); trap 'rm -f "$out"/*; rmdir "$out"' EXIT; fi
cc=${CC:-clang}; cpu=${CPU:-native}
cd "$here"
$cc -O3 -mcpu=$cpu -c dotf32_ref.c -o "$out/dot_o3.o"
$cc -Ofast -Wno-deprecated-ofast -mcpu=$cpu -Ddot_f32_ref=dot_f32_fast -c dotf32_ref.c -o "$out/dot_fast.o"
$cc -O3 -mcpu=$cpu -DACCEL -DACCELERATE_NEW_LAPACK race.c abi.s jsonscan.s b64enc.s dotf32.s lineclear.s sgemm.s \
  jsonscan_ref.c jsonscan_intrin.c b64enc_ref.c lineclear_ref.c sgemm_ref.c "$out/dot_o3.o" "$out/dot_fast.o" -framework Accelerate -o "$out/race"
mode=${1:-all}; [ $# -gt 0 ] && shift
[ "$mode" = time ] || "$out/race" "$([ "$mode" = all ] && echo fuzz || echo "$mode")" "$@"
case $mode in time|all) ;; *) exit 0;; esac
i=0; : >"$out/log"
while [ $i -lt "${RUNS:-5}" ]; do "$out/race" time "$@" >"$out/one" || { rc=$?; cat "$out/one"; exit $rc; }; cat "$out/one" >>"$out/log"; i=$((i+1)); done
awk -v runs="${RUNS:-5}" '
!/ rival /{ if(!seen[$0]++) print; next }
{ n=$0; sub(/ +hand .*/,"",n); for(f=1;f<=NF;f++){ if($f ~ /^x[0-9.]+$/) r=substr($f,2)+0; if($f ~ /^(WIN|LOSS|TIE)$/){ v=$f; h=$(f+1); c=$(f+3); u=$(f+4) } }
  if(!(n in k)){ k[n]=0; order[++m]=n; verd[n]=v; unit[n]=u } else if(verd[n]!=v) verd[n]="MIXED"
  k[n]++; R[n,k[n]]=r; H[n,k[n]]=h; C[n,k[n]]=c }
function med(A,n,q,  i,j,t,a){ for(i=1;i<=q;i++)a[i]=A[n,i]+0; for(i=2;i<=q;i++){t=a[i];for(j=i-1;j>0&&a[j]>t;j--)a[j+1]=a[j];a[j+1]=t} lo=a[1];hi=a[q]; return a[int((q+1)/2)] }
END{ for(i=1;i<=m;i++){ n=order[i]; q=k[n]; h=med(H,n,q); c=med(C,n,q); clo=lo; chi=hi; x=med(R,n,q)
  printf "%-42s x%-6.2f (%.2f to %.2f, %d runs) %-5s  %.3g vs %.3g (%.3g to %.3g) %s\n",n,x,lo,hi,q,verd[n],h,c,clo,chi,unit[n] } }' "$out/log"
