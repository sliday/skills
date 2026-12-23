#!/bin/sh
# wcl.words -> wcl, 253 bytes, on any machine with Python. SRC=wcl191.words: the 191-byte layout, which crashes on a
# write error and prints its counts on a read error (PARTIAL=1 for test.sh). Run ./test.sh ./wcl on x86-64 Linux, or from a Mac:
#   ../../scripts/x86-vm.sh 'sh /w/test.sh /w/wcl' wcl test.sh      a real x86-64 kernel, 1 minute
#   container run --rm --platform linux/amd64 -v "$PWD:/w" alpine sh /w/test.sh /w/wcl
set -e
cd "$(dirname "$0")"
"${MC:-../../scripts/mc}" words "${SRC:-wcl.words}" -o "${1:-wcl}"
chmod +x "${1:-wcl}"
