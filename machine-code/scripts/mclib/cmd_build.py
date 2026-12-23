"""mc build: assemble, link and sign with the host toolchain, echoing each command."""
import argparse
import hashlib
import os
import re
import shlex
import shutil
import sys
import time

from . import cmd_words
from .common import cache_dir, die, host, need_tool, norm_arch, sh

HELP = "assemble + link + sign .s/.words/.c/.m with the host toolchain, print the commands"

SRC = (".s", ".S", ".asm", ".c", ".m", ".mm", ".cc", ".cpp", ".o", ".a")
LISTING = (".words", ".lst", ".hex")
# (error text, source line, what to write instead): clang says what it refused, not what the encoding has
HINTS = [
    (r"floating-point constant$", r"\bfmov\b", "fmov holds +-(16..31)/16 * 2^(-3..4): 0.125 to 31 in steps of 1/16 of a power of two. "
     "Others: ldr from a table, movz + fmov, or movi #0"),
    (r"\[su\]xt\[bhw\]|'sxtx' 'uxtx' or 'lsl'", r"\b(add|sub|cmp|cmn)s?\b", "an extended register shifts by 0 to 4 only. "
     "Put the index in an x register (a w write clears the top half) and use lsl #n"),
    (r"'uxtw' or 'sxtw'|'lsl' or 'sxtx'", r"\b(ldr|str)", "a register index scales by the access size or not at all. Shift first: add x9, x1, x2, lsl #n"),
    (r"index must be a multiple of", r"\b(ldn?p|stn?p)", "pairs reach -64 to 63 times the register size. Move the base first: add x9, x9, #off"),
    (r"range \[-256, 255\]", r"\b(ldr|str)", "ldr/str reach 0 to 4095 times the access size, in multiples of it; ldur/stur and the [x], #n forms -256 to 255. "
     "Farther: add x9, x1, #hi, lsl #12"),
    (r"logical immediate", r"\b(and|orr|eor|tst|ands)\b", "a logical immediate is one run of ones, repeated and rotated. `mc imm N` prints the shortest build of any constant"),
    (r"logical immediate", r"\bmov\b", "mov takes one 16-bit piece or a bit pattern. `mc imm N` prints the shortest movz/movk build"),
    (r"integer in range \[0, 4095\]", r"\b(add|sub|cmp|cmn)s?\b", "add/sub hold 12 bits, or 12 bits with lsl #12: two adds reach 16 MB, else `mc imm N`"),
    (r"invalid operand", r"\b(fsub|fadd|fdiv|fmax|fmin|add|sub)\b.*\.[hsd]\[", "only mul, mla and mls forms take a lane (fmul, fmla, fmls, sqdmulh ...). "
     "dup the lane to a register first, or fmla with a register of -1"),
    (r"invalid operand", r"\.8h.*v(1[6-9]|2\d|3[01])\.h\[", "a halfword lane comes from v0 to v15 only"),
    (r"invalid operand", r"\b(mul|csel|csinc|madd|sdiv|udiv)\b.*#", "this instruction has no immediate. Multiply with add/sub and lsl, select with wzr, csinc, csinv or cset"),
    (r"constant #0\.0", r"\bfcmp", "fcmp compares with #0.0 only; fmov the constant first"),
    (r"ADR/ADRP relocations|fixup kind", r"\badrp?\b", "macOS wants adrp x0, sym@PAGE then add x0, x0, sym@PAGEOFF; imported data goes through sym@GOTPAGE"),
    (r"conditional branch requires", r"", "b.cond, cbz and tbz reach labels of this file only: jump over a `b sym`"),
    (r"", r"\\[A-Za-z_]\w*\(\)", "`\\()` fails inside .irp inside .macro: give the inner body its own macro and pass the number"),
]


def hints(err):
    """What to write in place of each refused line; each hint once."""
    out, L = [], err.splitlines()
    for k, x in enumerate(L):
        m = re.search(r"\berror: (.*)", x)
        if not m:
            continue
        src = next((re.sub(r"^\s*\d* *\| ?", "", y) for y in L[k + 1:k + 4] if y.strip() and "note:" not in y and "^" not in y), "")
        src = src.split("//")[0]
        for pat, ins, text in HINTS:
            if re.search(pat, m.group(1).rstrip(".")) and re.search(ins, src):
                if text not in out:
                    out.append(text)
                break
    return out


def main(argv):
    extra = []
    if "--" in argv:
        i = argv.index("--")
        argv, extra = argv[:i], argv[i + 1:]
    p = argparse.ArgumentParser(
        prog="mc build", description=HELP,
        epilog="A .words listing is checked like `mc words`, then linked as data-exact .inst lines; its labels "
               "become global symbols (on macOS name them _foo for C); with .globl lines only those do. adrp and absolute .equ addresses are refused, linked code moves. Arguments after -- go to the link step.")
    p.add_argument("src", nargs="+")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--framework", action="append", default=[])
    p.add_argument("-l", dest="libs", action="append", default=[], help="library, e.g. -l objc")
    p.add_argument("--arch", help="arm64 or x86_64 (macOS can build both)")
    p.add_argument("--entry", help="entry symbol instead of main/_start")
    p.add_argument("--static", action="store_true", help="Linux: no libc, no loader, _start is yours")
    p.add_argument("--min-os", metavar="V", help="macOS: oldest version that may run it, e.g. 14.0 (default: the SDK's own)")
    p.add_argument("--no-native", action="store_true", help="do not tune for or allow this CPU's extensions")
    p.add_argument("-n", "--dry-run", action="store_true", help="print the commands, run nothing")
    a = p.parse_args(argv)
    h = host()
    arch = norm_arch(a.arch)
    if h["os"] != "darwin":
        if a.framework:
            die("--framework is macOS only")
        if arch != h["arch"]:
            die("cross building needs a sysroot; use `mc words` + `mc emit --format elf-...` for a static program")
    elif a.static:
        die("--static is Linux only: the arm64 macOS kernel kills binaries that do not load dyld")
    for s in a.src:
        if not s.endswith(SRC + LISTING):
            die("%s: want %s" % (s, " ".join(SRC + LISTING)))
        if not os.path.exists(s):
            die("no such file: %s" % s)
    cmd_words.out_path(a.out, a.src)
    cc = need_tool("clang", "gcc", "cc")
    if a.min_os and h["os"] != "darwin":
        die("--min-os is macOS only")
    archf = ["-arch", arch] + (["-mmacosx-version-min=" + a.min_os] if a.min_os else []) if h["os"] == "darwin" else []
    native = []
    if not a.no_native and arch == h["arch"]:
        native = ["-mcpu=native" if arch == "arm64" else "-march=native"]
    key = hashlib.sha256("\0".join([os.path.abspath(a.out), arch] + [os.path.abspath(s) for s in a.src]).encode()).hexdigest()[:10]
    work = os.path.join(cache_dir(), "build", key)
    os.makedirs(work, exist_ok=True)
    old = time.time() - 7 * 86400
    for f in os.scandir(os.path.dirname(work)):          # objects of programs nobody built for a week
        if f.stat(follow_symlinks=False).st_mtime < old and re.fullmatch(r"[0-9a-f]{10}", f.name) and f.name != key:
            shutil.rmtree(f.path, ignore_errors=True)
    os.utime(work)

    def run(cmd):
        print("+ " + " ".join(shlex.quote(c) for c in cmd), flush=True)
        if a.dry_run:
            return
        r = sh(cmd)
        if r.stderr.strip():
            print(r.stderr.strip(), file=sys.stderr)
        if r.returncode:
            if "ndefined symbol" in r.stderr and h["os"] == "darwin":
                print("mc build: macOS C symbols start with an underscore: write _main, _write in asm", file=sys.stderr)
            for x in hints(r.stderr) if "-c" in cmd else ():
                print("hint: " + x, file=sys.stderr)
            raise SystemExit(1)

    if not a.dry_run and os.path.lexists(a.out):
        os.unlink(a.out)        # fresh inode (macOS caches signatures per vnode), and no stale binary after a failure
    objs = []
    for i, s in enumerate(a.src):
        if s.endswith((".o", ".a")):
            objs.append(s)
            continue
        src = s
        if s.endswith(LISTING):
            r = cmd_words.load(s, a.arch)
            if not r["errors"] and all(x.status != "bad" for x in r["items"]):
                r["errors"] += cmd_words.immovable(r)
            lines, bad = cmd_words.failures(r, s)
            for x in lines:
                print(x)
            if bad:
                return 1
            if r["arch"] != arch:
                die("%s is %s, building %s" % (s, r["arch"], arch))
            src = os.path.join(work, "%d.s" % i)
            with open(src, "w") as f:
                f.write(cmd_words.to_asm(r["items"], r["syms"], r["arch"], r["base"]))
            print("+ mc words %s --s %s" % (shlex.quote(s), shlex.quote(src)))
        obj = os.path.join(work, "%d.o" % i)
        is_asm = src.endswith((".s", ".S", ".asm"))
        run([cc] + archf + native + ([] if is_asm else ["-O3"]) + (["-x", "assembler"] if src.endswith(".asm") else [])
            + ["-I", os.path.dirname(os.path.abspath(s)), "-c", src, "-o", obj])
        objs.append(obj)
    link = [cc] + archf + objs + ["-o", a.out]
    for f in a.framework:
        link += ["-framework", f]
    link += ["-l" + x for x in a.libs]
    if a.entry:
        link += ["-Wl,-e," + a.entry]
    if a.static:
        link += ["-static", "-nostdlib"]
    run(link + extra)
    if h["os"] == "darwin":
        run(["codesign", "-f", "-s", "-", a.out])
    return 0
