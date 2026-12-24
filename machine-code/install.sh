#!/bin/sh
# Copy this skill to a place where the agent finds it, then check the machine. Usage: ./install.sh [DEST]
# ./install.sh --pack [FILE]: write one .skill file (a zip) for people without this folder, install nothing.
# Default DEST: ~/.claude/skills/machine-code. The copy it replaces moves to
# ~/.cache/machine-code/previous (not beside it: a second SKILL.md would load as a second skill).
set -e
src=$(cd "$(dirname "$0")" && pwd -P)
if [ "${1:-}" = --pack ]; then
  python3 - "$src" "${2:-machine-code.skill}" <<'P'
import os, sys, zipfile
src, out = sys.argv[1:]
n = 0
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for d, ds, fs in os.walk(src):
        ds[:] = sorted(x for x in ds if x != "__pycache__")
        for f in sorted(fs):
            p = os.path.join(d, f)
            if f not in (".DS_Store", "codedb.snapshot") and not f.endswith((".o", ".skill")):
                z.write(p, os.path.join("machine-code", os.path.relpath(p, src)))      # keeps the executable bits
                n += 1
print("%s: %d files, %d KB. Unzip it into ~/.claude/skills" % (out, n, os.path.getsize(out) >> 10))
P
  exit 0
fi
dest=${1:-"$HOME/.claude/skills/machine-code"}
command -v python3 >/dev/null || { echo "python3 (3.9 or newer) is needed" >&2; exit 2; }
python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' || { echo "python3 is older than 3.9" >&2; exit 2; }
python3 - "$src" "$dest" <<'P'
import os, shutil, sys
src, dest = sys.argv[1], os.path.abspath(sys.argv[2])
if os.path.realpath(dest) == src or (os.path.realpath(dest) + os.sep).startswith(src + os.sep):
    sys.exit("DEST is this folder")
if os.path.lexists(dest):
    if not os.path.isfile(os.path.join(dest, "SKILL.md")) or "name: machine-code" not in open(os.path.join(dest, "SKILL.md"), encoding="utf-8").read(400):
        sys.exit("%s exists and is not this skill: not touched" % dest)
    old = os.path.join(os.path.expanduser("~"), ".cache", "machine-code", "previous")
    if os.path.isdir(old):
        shutil.rmtree(old)
    os.makedirs(os.path.dirname(old), exist_ok=True)
    if os.path.islink(dest):
        os.unlink(dest)
    else:
        shutil.move(dest, old)
os.makedirs(os.path.dirname(dest), exist_ok=True)
shutil.copytree(src, dest, ignore=shutil.ignore_patterns("__pycache__", ".DS_Store", "*.o", "codedb.snapshot"))
P
echo "installed: $dest"
"$dest/scripts/mc" probe | grep -E "^(cpu|os|compiler|no tool)" || true
"$dest/scripts/mc" enc nop >/dev/null 2>&1 && {
  "$dest/scripts/mc" step -e nop >/dev/null 2>&1 || true      # compiles the tracer once, so the first real use is fast
  echo "ready: encode and check work"; } || {
  echo "no assembler found. Fix: xcode-select --install (macOS), apt install clang llvm binutils (Debian), winget install LLVM.LLVM (Windows)"; exit 1; }
