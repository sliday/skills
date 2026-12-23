#!/bin/sh
# Assembles and links. Nothing is compiled: clang only drives as and ld here.
# A fresh file each time: macOS keeps the old signature of an overwritten one.
set -e
cd "$(dirname "$0")"
[ "$(uname -sm)" = "Darwin arm64" ] || { echo "needs an Apple Silicon Mac" >&2; exit 1; }
rm -f plasma
clang -arch arm64 -mmacosx-version-min=14.0 plasma.s kernel.s -o plasma -lobjc -Wl,-dead_strip -Wl,-x \
  -framework AppKit -framework QuartzCore -framework IOSurface -framework CoreFoundation -framework Foundation
echo "built $(pwd)/plasma ($(stat -f %z plasma) bytes)"
