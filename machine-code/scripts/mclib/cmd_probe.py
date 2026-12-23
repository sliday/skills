"""mc probe: what this machine is, measured where it can be measured."""
import argparse
import json
import os
import platform
import re
import tempfile
from . import crt
from .common import cache_dir, die, find_tool, host, sh

HELP = "host facts: cpu, ISA features, caches, vector widths, measured GHz, toolchain, traps"

TOOLS = ["clang", "gcc", "as", "ld", "ld.lld", "lld", "objdump", "llvm-objdump", "llvm-mc", "llvm-mca", "gdb", "lldb",
         "codesign", "otool", "nasm", "xctrace", "container", "docker", "qemu-aarch64", "qemu-x86_64"]


def sysctl():
    out = {}
    for line in sh(["sysctl", "-a"]).stdout.splitlines():
        k, _, v = line.partition(": ")
        if v:
            out[k] = v.strip()
    return out


def _cpuinfo():
    try:
        with open("/proc/cpuinfo") as f:
            return f.read()
    except OSError:
        return ""


def cpu_name():
    o = host()["os"]
    if o == "darwin":
        return sh(["sysctl", "-n", "machdep.cpu.brand_string"]).stdout.strip() or "unknown cpu"
    if o == "linux":
        t = _cpuinfo()
        m = re.search(r"model name\s*:\s*(.*)", t)
        if m:
            return m.group(1).strip()
        i, p = re.search(r"CPU implementer\s*:\s*(\S+)", t), re.search(r"CPU part\s*:\s*(\S+)", t)
        return "arm64 implementer %s part %s" % (i.group(1), p.group(1)) if i and p else "unknown cpu"
    return os.environ.get("PROCESSOR_IDENTIFIER", "unknown cpu")


def os_name():
    o = host()["os"]
    if o == "darwin":
        return "macOS " + sh(["sysctl", "-n", "kern.osproductversion"]).stdout.strip()
    if o == "linux":
        try:
            with open("/etc/os-release") as f:
                m = re.search(r'PRETTY_NAME="?([^"\n]*)', f.read())
            return "%s, kernel %s" % (m.group(1) if m else "Linux", platform.release())
        except OSError:
            return "Linux " + platform.release()
    return platform.platform()


GHZ_C = r'''
__asm__(".text\n.p2align 6\n" NAME ":\n" LOOP);
extern uint64_t mc_chain(uint64_t n);
int main(void) {
  mc_init();
  double best = 0, cpi = 1e9, bn = 1e18;
  uint64_t t0 = mc_ns(); double run = 0; int k = 0;
  while (mc_ns() - t0 < 200000000ull) {   /* long enough for the clock governor to react */
    mc_t a, b, d; mc_read(&a); mc_chain(400); mc_read(&b); mc_sub(&d, &a, &b);
    double ns = d.ns / 40000.0; run += ns; k++;
    if (ns < bn) bn = ns;
    if (mc_pmc && !d.ecyc && d.cyc) { double c = d.cyc / 40000.0; if (c < cpi) cpi = c; }
  }
  best = 1 / bn;
  printf("%.3f %.3f %.3f %d\n", best, k / run, mc_pmc ? cpi : 0.0, mc_pmc);
  return 0;
}
'''
ARM_LOOP = '''"1:\\n.rept 100\\n add x1, x1, x2\\n.endr\\n sub x0, x0, #1\\n cbnz x0, 1b\\n ret\\n"'''
X86_LOOP = '''"1:\\n.rept 100\\n add %rcx, %rax\\n.endr\\n dec %rdi\\n jnz 1b\\n ret\\n"'''
SVL_C = '''#include <stdio.h>
int main(void){unsigned long v=0;__asm__ volatile(".arch_extension sme\\n rdsvl %0, #1":"=r"(v));printf("%lu\\n",v);return 0;}'''
VL_C = '''#include <stdio.h>
int main(void){unsigned long v=0;__asm__ volatile(".arch_extension sve\\n rdvl %0, #1":"=r"(v));printf("%lu\\n",v);return 0;}'''
CPUID_C = r'''#include <stdio.h>
#include <cpuid.h>
int main(void){unsigned a,b,c,d;
#define B(n,r,k) if((r>>k)&1)printf(n" ");
if(__get_cpuid(1,&a,&b,&c,&d)){B("sse3",c,0)B("pclmul",c,1)B("ssse3",c,9)B("fma",c,12)B("sse4_1",c,19)B("sse4_2",c,20)B("movbe",c,22)B("popcnt",c,23)B("aes",c,25)B("avx",c,28)B("f16c",c,29)B("sse2",d,26)}
if(__get_cpuid_count(7,0,&a,&b,&c,&d)){B("bmi1",b,3)B("avx2",b,5)B("bmi2",b,8)B("avx512f",b,16)B("avx512dq",b,17)B("adx",b,19)B("avx512ifma",b,21)B("avx512cd",b,28)B("sha_ni",b,29)B("avx512bw",b,30)B("avx512vl",b,31)B("avx512vbmi",c,1)B("avx512vbmi2",c,6)B("gfni",c,8)B("vaes",c,9)B("vpclmulqdq",c,10)B("avx512vnni",c,11)B("avx512bitalg",c,12)B("avx512vpopcntdq",c,14)B("fsrm",d,4)B("amx_bf16",d,22)B("avx512fp16",d,23)B("amx_tile",d,24)B("amx_int8",d,25)
if(__get_cpuid_count(7,1,&a,&b,&c,&d)){B("avx_vnni",a,4)B("avx512bf16",a,5)B("apx_f",d,21)}}
if(__get_cpuid(0x80000001,&a,&b,&c,&d)){B("lzcnt",c,5)B("sse4a",c,6)}
puts("");return 0;}'''


def crun(src):
    """Compile and run a C snippet; None when there is no compiler or it crashes."""
    cc = find_tool("clang") or find_tool("gcc") or find_tool("cc")
    if not cc or host()["os"] == "windows":
        return None
    with tempfile.TemporaryDirectory(prefix="mc-probe-") as d:
        with open(d + "/p.c", "w") as f:
            f.write(src)
        r = sh([cc] + crt.cc_flags() + ["-O2", "-w", d + "/p.c", "-o", d + "/p"])
        if r.returncode:
            return None
        r = sh([d + "/p"], timeout=60)
        return r.stdout.strip() if r.returncode == 0 else None


def ghz():
    loop = ARM_LOOP if host()["arch"] == "arm64" else X86_LOOP
    r = crun(crt.RT + '#define NAME "%s"\n#define LOOP %s\n' % (crt.sym("mc_chain"), loop) + GHZ_C)
    if not r:
        return {"error": "no compiler, or the run failed"}
    b, avg, cpi, pmc = r.split()
    return {"max_seen": float(b), "mean_200ms": float(avg), "add_chain_cycles": float(cpi) if pmc == "1" else None,
            "cycle_counter": pmc == "1"}


def darwin(R):
    from concurrent.futures import ThreadPoolExecutor
    pool = ThreadPoolExecutor(2)            # the two slow questions run while the rest is asked
    prof = pool.submit(sh, ["system_profiler", "SPDisplaysDataType", "-json"], timeout=30)
    hz = pool.submit(sh, ["osascript", "-l", "JavaScript", "-e", 'ObjC.import("AppKit"); var o=[]; var s=$.NSScreen.screens; '
                          'for(var i=0;i<s.count;i++){o.push(s.objectAtIndex(i).maximumFramesPerSecond)}; o.join(" ")'], timeout=15)
    s = sysctl()
    R["model"] = s.get("hw.model")
    R["translated"] = platform.machine() == "arm64" and host()["arch"] == "x86_64"
    R["features"] = sorted(re.sub(r"^hw\.optional\.(arm\.)?", "", k) for k, v in s.items()
                           if k.startswith("hw.optional.arm.FEAT_") and v == "1")
    if host()["arch"] == "arm64":
        R["features_missing"] = sorted(k.rsplit(".", 1)[1] for k, v in s.items() if k.startswith("hw.optional.arm.FEAT_") and v == "0")
    R["cores"] = []
    for i in range(int(s.get("hw.nperflevels", "0"))):
        p = "hw.perflevel%d." % i
        R["cores"].append({"type": s.get(p + "name", "?"), "count": int(s.get(p + "physicalcpu", 0)),
                           "l1i": int(s.get(p + "l1icachesize", 0)), "l1d": int(s.get(p + "l1dcachesize", 0)),
                           "l2": int(s.get(p + "l2cachesize", 0)), "cores_per_l2": int(s.get(p + "cpusperl2", 0))})
    R["line"] = int(s.get("hw.cachelinesize", 0))
    R["page"] = int(sh(["sysctl", "-n", "hw.pagesize"]).stdout or 0)
    R["ram_gb"] = int(s.get("hw.memsize", 0)) >> 30
    R["low_power_mode"] = bool(re.search(r"lowpowermode\s+1", sh(["pmset", "-g"]).stdout))
    try:
        j = json.loads(prof.result().stdout)["SPDisplaysDataType"]
        R["gpu"] = [{"name": g.get("sppci_model"), "cores": g.get("sppci_cores"),
                     "metal": (g.get("spdisplays_mtlgpufamilysupport") or "").replace("spdisplays_", "")} for g in j]
        R["displays"] = [{"name": d.get("_name"), "pixels": d.get("_spdisplays_pixels"),
                          "mode": d.get("_spdisplays_resolution")} for g in j for d in g.get("spdisplays_ndrvs", [])]
    except (ValueError, KeyError, TypeError):
        pass
    r = hz.result()
    if r.returncode == 0 and r.stdout.strip():
        R["display_max_hz"] = [int(x) for x in r.stdout.split()]


def linux(R):
    t = _cpuinfo()
    m = re.search(r"(?m)^(?:flags|Features)\s*:\s*(.*)$", t)
    R["features"] = sorted(m.group(1).split()) if m else []
    R["translated"] = host()["arch"] == "x86_64" and "VirtualApple" in t
    rd = lambda p: open(p).read().strip() if os.path.exists(p) else None
    b, cores = "/sys/devices/system/cpu/", {}
    for c in sorted(int(x[3:]) for x in os.listdir(b) if re.fullmatch(r"cpu\d+", x)):
        v = {}
        for i in range(5):
            d = b + "cpu%d/cache/index%d/" % (c, i)
            try:
                v[("l%s%s" % (rd(d + "level"), {"Data": "d", "Instruction": "i"}.get(rd(d + "type"), ""))).lower()] = rd(d + "size")
                R["line"] = int(rd(d + "coherency_line_size") or 0) or R.get("line")
            except (OSError, TypeError, ValueError):
                break
            if not rd(d + "level"):
                v.pop("lnone", None)
                break
        key = (rd(b + "cpu%d/cpu_capacity" % c), rd(b + "cpu%d/cpufreq/cpuinfo_max_freq" % c), json.dumps(v, sort_keys=True))
        cores.setdefault(key, []).append(c)
    R["cores"] = [{"cpus": v, "capacity": k[0], "max_khz": k[1], **json.loads(k[2])} for k, v in cores.items()]
    R["page"] = os.sysconf("SC_PAGESIZE")
    R["perf_event_paranoid"] = rd("/proc/sys/kernel/perf_event_paranoid")


def vectors(R):
    f = set(x.lower() for x in R.get("features", []))
    if host()["arch"] == "arm64":
        v = {"neon_bits": 128}
        if "feat_sme" in f or "sme" in f:
            s = crun(SVL_C)
            v["streaming_svl_bits"] = int(s) * 8 if s else None
        if "feat_sve" in f or "sve" in f:
            s = crun(VL_C)
            v["sve_bits"] = int(s) * 8 if s else None
        else:
            v["sve_bits"] = 0
        return v
    return {"max_bits": 512 if "avx512f" in f else 256 if "avx2" in f or "avx" in f else 128}


def traps(R):
    o, a = host()["os"], host()["arch"]
    f = set(x.lower() for x in R.get("features", []))
    T = []
    if R.get("page", 4096) != 4096:
        T.append("pages are %dK, not 4K: segment alignment, mmap and guard-page code must use %d" % (R["page"] >> 10, R["page"]))
    if R.get("line") and R["line"] != 64:
        T.append("cache line is %d bytes: pad shared data to %d, and `dc zva` size must be read from DCZID_EL0" % (R["line"], R["line"]))
    if a == "arm64" and o in ("darwin", "windows"):
        T.append("x18 belongs to the OS: never write it, never expect it to survive")
    if o == "darwin" and a == "arm64":
        T += ["a static (no dyld) executable is killed at exec: link libSystem, enter through LC_MAIN",
              "every executable page must be signed: patch bytes, then `codesign -f -s -`, and write a new file rather than in place",
              "W+X memory is refused: use MAP_JIT + pthread_jit_write_protect_np, then sys_icache_invalidate",
              "variadic arguments go on the stack, not in x1-x7 (printf): differs from Linux arm64",
              "stack arguments pack to their natural size; Linux uses 8-byte slots",
              "raw svc numbers are private and change: call libSystem"]
        T.append("the assembler treats ';' as a comment start; on Linux arm64 it separates statements")
    if o == "darwin" and a == "x86_64":
        T.append("syscall numbers need 0x2000000 added, and they are private: call libSystem")
    if "feat_sme" in f and "feat_sve" not in f:
        T.append("SVE exists only in streaming mode: outside smstart..smstop every z/p instruction is SIGILL")
        T.append("smstart and smstop zero the v registers, and most NEON is illegal while streaming")
    if a == "x86_64" and "avx" in f:
        T.append("end AVX code with vzeroupper before returning to SSE code")
    if o == "linux" and a == "x86_64":
        T.append("a missing .note.GNU-stack section makes the linker warn and the stack executable")
    if o == "windows" and a == "x86_64":
        T += ["rdi, rsi and xmm6-xmm15 are callee-saved; there is no red zone; callers leave 32 bytes of shadow space"]
    if R.get("translated"):
        T.append("this process runs under Rosetta: results are right, timings are worthless")
    if len(R.get("cores", [])) > 1:
        T.append("two core types with different pipelines: an unpinned benchmark mixes them (mc insn/race drop foreign samples)")
    g = R.get("ghz", {})
    if g.get("max_seen") and not g.get("cycle_counter"):
        T.append("no user cycle counter: timings are clock / add chain, so expect wider intervals"
                 + (" (sysctl kernel.perf_event_paranoid=2 enables it)" if o == "linux" else ""))
    if R.get("low_power_mode"):
        T.append("Low Power Mode is on: the clock is capped (measured %.2f GHz). Cycles stay valid, nanoseconds do not" % g.get("max_seen", 0))
    if g.get("max_seen"):
        T.append("GHz is a measurement under the current load and power state, not a constant: reason in cycles")
    if o != "windows" and os.cpu_count():
        l = os.getloadavg()[0]
        if l > os.cpu_count():
            T.append("load average %.0f on %d cpus: wall-clock benchmarks lie now" % (l, os.cpu_count()))
    return T


def probe():
    R = {"host": host(), "cpu": cpu_name(), "os": os_name()}
    o = host()["os"]
    if o == "darwin":
        darwin(R)
    elif o == "linux":
        linux(R)
    if host()["arch"] == "x86_64":
        c = crun(CPUID_C)
        if c is not None:
            R["features"] = sorted(c.split())
    R["vector"] = vectors(R)
    R["ghz"] = ghz()
    R["tools"] = {t: find_tool(t) for t in TOOLS}
    c = R["tools"].get("clang") or R["tools"].get("gcc")
    R["compiler"] = sh([c, "--version"]).stdout.splitlines()[0] if c else None
    R["traps"] = traps(R)
    return R


def kb(n):
    return n if isinstance(n, str) else "%dM" % (n >> 20) if n >= 1 << 20 else "%dK" % (n >> 10)


def main(argv):
    p = argparse.ArgumentParser(prog="mc probe", description=HELP)
    p.add_argument("--json", action="store_true")
    p.add_argument("--brief", action="store_true", help="10 lines: what changes the code you write")
    p.add_argument("--diff", metavar="FILE", help="compare this machine with a `mc probe --json` file from another one")
    p.add_argument("--save", action="store_true", help="also write host.json into the cache directory")
    a = p.parse_args(argv)
    R = probe()
    if a.diff:
        try:
            with open(a.diff) as f:
                T = json.load(f)
            fa, fb = set(R["features"]), set(T["features"])
        except (OSError, ValueError, KeyError, TypeError) as e:
            die("%s is not the output of `mc probe --json` (%s)" % (a.diff, e))
        print("here %s, %s-%s    there %s, %s-%s" % (R["cpu"], R["host"]["os"], R["host"]["arch"], T.get("cpu"), T["host"]["os"], T["host"]["arch"]))
        if T["host"]["arch"] != R["host"]["arch"]:
            print("another instruction set: nothing here carries over except the layout")
            return 0
        for k in ("page", "line", "vector"):
            if R.get(k) != T.get(k):
                print("%-8s here %s, there %s%s" % (k, R.get(k), T.get(k), ": check each read past the end of a buffer" if k == "page" else ""))
        print("only here (do not ship without a run-time test): " + (" ".join(sorted(fa - fb)) or "none"))
        print("only there (room to win): " + (" ".join(sorted(fb - fa)) or "none"))
        if R["cpu"] != T.get("cpu"):
            print("cycles differ: run `mc insn` and `mc race` there, no timing from here holds")
        return 0
    if a.save:
        path = os.path.join(cache_dir(), "host.json")
        with open(path, "w") as f:
            json.dump(R, f, indent=1)
        R["saved"] = path
    if a.json:
        print(json.dumps(R, indent=1))
        return 0
    if a.brief:
        f = {re.sub("^FEAT_", "", x) for x in R.get("features", [])}
        want = ["CSSC", "LSE", "AES", "PMULL", "SHA3", "DotProd", "I8MM", "BF16", "FP16", "SME", "SME2", "SVE", "SVE2"] if R["host"]["arch"] == "arm64" else []
        print("cpu       %s, %s, page %s, line %s" % (R["cpu"], R["os"], R.get("page") or "?", R.get("line") or "?"))
        for c in R.get("cores", []):
            if "type" in c:
                print("cores     %d x %s, L1D %s, L2 %s" % (c["count"], c["type"], kb(c["l1d"]), kb(c["l2"])))
        print("vector    " + "  ".join("%s %s" % kv for kv in R["vector"].items()))
        print("use       " + " ".join(x for x in want if x in f) if want else "features  " + " ".join(sorted(f)))
        if want:
            print("not here  " + " ".join(x for x in want if x not in f))
        print("compiler  %s" % R["compiler"])
        print("traps     %d, read them once: mc probe | grep trap" % len(R.get("traps", [])))
        return 0
    print("cpu       %s  (%s-%s%s)" % (R["cpu"], R["host"]["os"], R["host"]["arch"], ", translated" if R.get("translated") else ""))
    print("os        %s%s" % (R["os"], "  RAM %d GB" % R["ram_gb"] if R.get("ram_gb") else ""))
    for c in R.get("cores", []):
        if "type" in c:
            print("cores     %d x %s  L1I %s  L1D %s  L2 %s per %d cores" % (c["count"], c["type"], kb(c["l1i"]), kb(c["l1d"]), kb(c["l2"]), c["cores_per_l2"]))
        else:
            print("cores     %d x  %s" % (len(c["cpus"]), "  ".join("%s %s" % (k, v) for k, v in c.items() if k != "cpus" and v)))
    print("memory    line %s  page %s" % (R.get("line") or "?", R.get("page") or "?"))
    print("vector    " + "  ".join("%s %s" % kv for kv in R["vector"].items()))
    g = R["ghz"]
    if "error" in g:
        print("ghz       unknown: " + g["error"])
    else:
        print("ghz       %.2f best, %.2f mean over 200 ms (dependent add chain%s)" % (
            g["max_seen"], g["mean_200ms"], ", %.2f cycles per add by the cycle counter" % g["add_chain_cycles"] if g["cycle_counter"] else ""))
    print("features  " + " ".join(re.sub("^FEAT_", "", x) for x in R.get("features", [])))
    if R.get("features_missing"):
        print("missing   " + " ".join(re.sub("^FEAT_", "", x) for x in R["features_missing"]))
    for d in R.get("gpu", []):
        print("gpu       %s  %s cores  %s" % (d["name"], d["cores"], d["metal"]))
    for i, d in enumerate(R.get("displays", [])):
        print("display   %s  %s" % (d["name"], d["mode"] or d["pixels"]))
    if R.get("display_max_hz"):
        print("refresh   max %s Hz" % " / ".join(map(str, R["display_max_hz"])))
    print("compiler  %s" % R["compiler"])
    print("tools     " + " ".join(k for k, v in R["tools"].items() if v))
    print("no tool   " + " ".join(k for k, v in R["tools"].items() if not v))
    for t in R["traps"]:
        print("trap      " + t)
    if a.save:
        print("saved     " + R["saved"])
    return 0
