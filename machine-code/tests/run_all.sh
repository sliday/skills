#!/bin/sh
# Every suite, one line each. Logs of failed suites are printed.
# Suites that measure no time run together, then the timing ones one at a time: those want an idle machine.
# run_all.sh quick: only the first group (one to two minutes on a busy Mac).
cd "$(dirname "$0")" || exit 2
free=" test_b.sh test_c.sh test_d.sh test_docs.sh test_idioms.sh test_idioms_x86.sh test_lint.sh test_mutate.sh test_step.sh "
d=$(mktemp -d); bad=0
run() { sh -c "\"./$1\"" > "$d/$1" 2>&1 || { [ ! -x "$1" ] && sh "$1" > "$d/$1" 2>&1; }; echo $? > "$d/$1.rc"; }
show() {
  if [ "$(cat "$d/$1.rc" 2>/dev/null)" = 0 ]; then echo "PASS $1  $(tail -1 "$d/$1" | cut -c1-100)"
  else bad=1; echo "FAIL $1"; tail -25 "$d/$1" | sed 's/^/    /'; fi
}
for s in $free; do run "$s" & done; wait
for s in $free; do show "$s"; done
[ "${1:-}" = quick ] || for s in test_*.sh; do
  case "$free" in *" $s "*) ;; *) run "$s"; show "$s";; esac
done
rm -f "$d"/test_*; rmdir "$d"; exit $bad
