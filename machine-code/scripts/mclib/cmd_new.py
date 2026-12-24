"""mc new: start from something that already runs."""
import argparse
import os
import re
import shlex
from .common import die, host

HELP = "start a kernel (stub, C oracle, race script), or a cli, window, doc, jit or threads program that already runs"
ASSETS = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "assets")


SME = """  stp d8, d9, [sp, #-64]!
  stp d10, d11, [sp, #16]
  stp d12, d13, [sp, #32]
  stp d14, d15, [sp, #48]
  smstart                     // SVE and ZA on. In and out costs about 30 cycles, a result back to the core 220. It zeroes every v/z/p register: set constants after this line
  cntb x9                     // bytes per vector: 64 on M4. Step by it, do not write 64
  ptrue p0.b
  // body. No NEON between smstart and smstop (SIGILL). Scalar loads and integer code still run on the core.
  // ZA is slow to read back: accumulate in it (fmopa, fmla za), read once at the end. 4 tiles hide the latency of 4.
  // Pays from about 16 KB for a sum. If the core reads the array next: only when all arrays together pass L1D (128 KB). `mc race` times that read for SME code.
  // Worked ones: assets/kernels/sgemm.s, examples/sme-sum
  smstop
  ldp d10, d11, [sp, #16]
  ldp d12, d13, [sp, #32]
  ldp d14, d15, [sp, #48]
  ldp d8, d9, [sp], #64
"""


def kernel(name, sig, d, words=False, sme=False):
    from .cmd_race import arg_regs, parse_sig
    ret, args = parse_sig(sig)
    ctype = {"u8": "uint8_t", "i8": "int8_t", "u16": "uint16_t", "i16": "int16_t", "u32": "uint32_t", "i32": "int32_t",
             "u64": "uint64_t", "i64": "int64_t", "f32": "float", "f64": "double", "void": "void", "ptr": "void *"}
    arch, mac = host()["arch"], host()["os"] == "darwin"
    cp = [("const " if a["dir"] == "in" else "") + ctype[a["type"]] + (" *" if a["buf"] else " ") + a["name"] for a in args]
    regs = ["%-4s %s%s" % (r, a["name"], "[%s] %s %s" % (a["len"], a["dir"], a["type"]) if a["buf"] else "") for r, a in zip(arg_regs(args), args)]
    if sum(a["buf"] for a in args) > 1 and any(a["buf"] and a["dir"] != "in" for a in args):        # race never overlaps buffers: give clang the same promise
        cp = [c.replace(" *", " *restrict ") for c in cp]
    proto = "%s%s%s(%s)" % (ctype[ret], "" if ctype[ret].endswith("*") else " ", name, ", ".join(cp) or "void")
    c = "#" if arch != "arm64" else "//"
    sym = ("_" if mac else "") + name
    head = [c + " " + proto, c + " in:"] + [c + "   " + r for r in regs]
    if ret != "void":
        head.append(c + " out: " + ({"f32": "s0", "f64": "d0"}.get(ret, "x0" if ret in ("u64", "i64", "ptr") else "w0") if arch == "arm64"
                                    else "xmm0" if ret[0] == "f" else "rax"))
    head += [c + " state, in bits:  ?", c + " the one instruction the loop turns into:  ?",
             c + " register map:  ?", c + " chain (latency bound) / count (width bound):  ?"]
    if sme and (words or arch != "arm64"):
        die("--sme stubs are arm64 assembly")
    if sme:
        head.append("// needs FEAT_SME2 (M4 and later): the caller checks sysctl hw.optional.arm.FEAT_SME2 == 1 and has a NEON path for the rest")
        head.append("// if a caller may hold live ZA: mrs x9, SVCR ; tbnz x9, #1, the NEON path. This stub does not save ZA")
        if ret[0] == "f":
            head.append("// smstop zeroes v0 too: carry the result out in a w/x register or memory, then fmov")
    if words:
        if arch != "arm64":
            die("--words stubs are arm64; on x86-64 write the listing by hand from references/encoding-x86_64.md")
        head, ext = [h.replace("//", "#", 1) for h in head], ".words"
        body = ["# each line: WORD ; intent. `mc enc` gives a word, `mc dis -f WORD` its fields, `mc words %s.words` the verdict" % name,
                sym + ":", "d65f03c0 ; ret"]
    else:
        ext, body = ".s", ([".intel_syntax noprefix"] if arch != "arm64" else []) + [".text", ".globl " + sym, ".p2align 6" if arch == "arm64" or mac else ".balign 64", sym + ":"] + ([".arch_extension sme2", SME.rstrip()] if sme else []) + ["  ret"]
    put(os.path.join(d, name + ext), "\n".join(head + body) + "\n")
    stub = "" if ret == "void" else "    return 0;\n"
    put(os.path.join(d, name + "_ref.c"), "#include <stdint.h>\n#include <stddef.h>\n/* The oracle: slow, obvious, right. Never shipped. */\n%s {\n%s}\n" % (proto, stub))
    mc = os.path.realpath(os.path.join(ASSETS, "..", "scripts", "mc"))
    put(os.path.join(d, "race.sh"), "#!/bin/sh\n# --no-time: correctness and ABI only. --must-win: fail unless faster at every size.\n# --steps: sizes where one more byte costs a jump. --dist 0-63:90,4096:10: your size mix.\ncd \"$(dirname \"$0\")\"\n"
        "exec \"${MC:-%s}\" race --asm %s%s --ref %s_ref.c --sym %s --sig %s \"$@\"\n" % (mc, name, ext, name, name, shlex.quote(sig)))
    os.chmod(os.path.join(d, "race.sh"), 0o755)
    print("%s/: %s%s (stub), %s_ref.c (write the oracle first), race.sh" % (d, name, ext, name))


def window(name, d):
    if (host()["os"], host()["arch"]) != ("darwin", "arm64"):
        die("the window template is macOS arm64 only. Elsewhere start from references/linux.md or windows-x64.md")
    with open(os.path.join(ASSETS, "templates", "window.s"), encoding="utf-8") as f:
        put(os.path.join(d, name + ".s"), f.read().replace("L_TITLE", "\0").replace("TITLE", name).replace("\0", "L_TITLE"))
    build_sh(name, d, "-lobjc -framework AppKit -framework QuartzCore -framework IOSurface -framework CoreFoundation -framework Foundation")
    print("%s/: %s.s, build.sh. Then ./%s | ./%s --shot out.bmp 800 600 60 | ./%s --live" % (d, name, name, name, name))


PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>TITLE</string>
  <key>CFBundleExecutable</key><string>TITLE</string>
  <key>CFBundleIdentifier</key><string>local.TITLE_ID</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>14.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSPrincipalClass</key><string>NSApplication</string>
  <key>CFBundleDocumentTypes</key><array><dict>
    <key>CFBundleTypeName</key><string>Text</string>
    <key>CFBundleTypeRole</key><string>Editor</string>
    <key>LSHandlerRank</key><string>Alternate</string>
    <key>LSItemContentTypes</key><array><string>public.plain-text</string></array>
  </dict></array>
</dict></plist>
"""


def doc(name, d):
    if (host()["os"], host()["arch"]) != ("darwin", "arm64"):
        die("the doc template is macOS arm64 only")
    for src, dst in (("doc.s", name + ".s"), ("doc-test.sh", "test.sh")):
        with open(os.path.join(ASSETS, "templates", src), encoding="utf-8") as f:
            put(os.path.join(d, dst), f.read().replace("TITLE", name))
    put(os.path.join(d, "Info.plist"), PLIST.replace("TITLE_ID", name.replace("_", "-")).replace("TITLE", name))
    put(os.path.join(d, "build.sh"), """#!/bin/sh
# assembles, links, makes the bundle, signs. Nothing is compiled
set -e
cd "$(dirname "$0")"
B=TITLE.app/Contents
mkdir -p $B/MacOS
cp Info.plist $B/
clang -arch arm64 -mmacosx-version-min=14.0 TITLE.s -o TITLE.new -lobjc -framework AppKit -framework Foundation -framework CoreFoundation
mv -f TITLE.new $B/MacOS/TITLE    # a new file each time: macOS keeps the old signature of one that is written over
codesign -s - -f TITLE.app
""".replace("TITLE", name))
    for x in ("build.sh", "test.sh"):
        os.chmod(os.path.join(d, x), 0o755)
    print("%s/: %s.s, Info.plist, build.sh, test.sh. Then ./build.sh ; ./test.sh ; open %s.app" % (d, name, name))


def build_sh(name, d, libs=""):
    """A build script that runs on a Mac without this skill: clang assembles and links, ld signs."""
    put(os.path.join(d, "build.sh"), "#!/bin/sh\n# assembles and links, nothing is compiled. A fresh file each time: macOS keeps the old signature of an overwritten one\n"
        "set -e\ncd \"$(dirname \"$0\")\"\nrm -f %s\nclang -arch arm64 -mmacosx-version-min=14.0 %s.s -o %s %s\n" % (name, name, name, libs))
    os.chmod(os.path.join(d, "build.sh"), 0o755)


def cli(name, d, kind="cli"):
    if (host()["os"], host()["arch"]) != ("darwin", "arm64"):
        die("the %s template is macOS arm64 only. Elsewhere start from references/linux.md or windows-x64.md" % kind)
    with open(os.path.join(ASSETS, "templates", kind + ".s"), encoding="utf-8") as f:
        put(os.path.join(d, name + ".s"), f.read().replace("TITLE", name))
    build_sh(name, d)
    print("%s/: %s.s, build.sh. %s" % (d, name, "It counts lines and bytes now: replace _work and the print" if kind == "cli" else
                                       "Run ./%s: one P-core against all. Then replace _work and ROWS" % name if kind == "threads" else
                                       "Try ./%s 3 2 0 5 (2*3*3 + 5), then replace L_gen" % name))


def cli_words(name, d):
    if (host()["os"], host()["arch"]) != ("darwin", "arm64"):
        die("the cli listing is macOS arm64 only. Elsewhere start from assets/hello-elf-x86_64.words")
    with open(os.path.join(ASSETS, "templates", "cli.words"), encoding="utf-8") as f:
        put(os.path.join(d, name + ".words"), f.read().replace("TITLE", name))
    put(os.path.join(d, "build.sh"), "#!/bin/sh\n# checks each word against its intent, then writes the executable: no assembler output and no linker in it\n"
        "cd \"$(dirname \"$0\")\"\nexec \"${MC:-%s}\" emit %s.words -o %s --format macho-arm64 --import libSystem:_read --import libSystem:_write --bss 65536\n" % (
            os.path.realpath(os.path.join(ASSETS, "..", "scripts", "mc")), name, name))
    os.chmod(os.path.join(d, "build.sh"), 0o755)
    print("%s/: %s.words, build.sh. A filter, stdin to stdout, that makes a-z upper case now: replace `work`" % (d, name))


def put(path, text):
    if os.path.exists(path):
        die("%s exists, not overwritten" % path)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def main(argv):
    p = argparse.ArgumentParser(prog="mc new", description=HELP)
    p.add_argument("kind", choices=("kernel", "cli", "window", "doc", "jit", "threads"))
    p.add_argument("name", help="C identifier: function or program name")
    p.add_argument("sig", nargs="?", help='kernel only, the `mc race` signature: "u64 (in u8 s[n], size n)"')
    p.add_argument("--words", action="store_true", help="kernel, cli: start a hex listing in place of assembly")
    p.add_argument("--sme", action="store_true", help="kernel: a stub that enters and leaves SME streaming mode and keeps the ABI")
    p.add_argument("-d", "--dir", help="folder (default: ./NAME)")
    a = p.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z_]\w*", a.name):
        die("%r is not a C identifier" % a.name)
    if a.words and a.kind not in ("kernel", "cli"):
        die("--words is for kernels and cli")
    if a.sme and a.kind != "kernel":
        die("--sme is for kernels")
    if (a.kind == "kernel") != bool(a.sig):
        die('a kernel needs a signature, the others have none: mc new kernel %s "u64 (in u8 s[n], size n)"' % a.name)
    d = a.dir or a.name
    made = not os.path.isdir(d)
    os.makedirs(d, exist_ok=True)
    try:
        kernel(a.name, a.sig, d, a.words, a.sme) if a.kind == "kernel" else window(a.name, d) if a.kind == "window" else doc(a.name, d) if a.kind == "doc" else cli_words(a.name, d) if a.words else cli(a.name, d, a.kind)
    except SystemExit:
        if made and not os.listdir(d):
            os.rmdir(d)
        raise
    return 0
