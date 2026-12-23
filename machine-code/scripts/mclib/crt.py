"""C runtime shared by probe, insn and race: core pinning and a cycle source.

Cycle source, best first:
  macOS   thread_selfcounts(2): this thread's cycles and instructions per core type, no root needed
  Linux   perf_event_open cycles:u + instructions:u (needs perf_event_paranoid <= 2)
  else    the clock, converted by the caller with a dependent add chain timed next to each sample
MC_NO_PMC=1 forces the clock path (used by the tests to cross-check both)."""
import os
import tempfile
from .common import die, host, need_tool, sh

RT = r'''
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <signal.h>
#include <sys/mman.h>
typedef struct { uint64_t ns, cyc, ins, ecyc; } mc_t;
static int mc_pmc;
#ifdef __APPLE__
#include <pthread.h>
#include <pthread/qos.h>
#include <sys/sysctl.h>
extern int thread_selfcounts(int, void *, size_t);
static int mc_lv = 1, mc_eco;
static inline uint64_t mc_ns(void) { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }
static inline void mc_read(mc_t *t) {
  uint64_t b[16];
  t->cyc = t->ins = t->ecyc = 0;
  if (mc_pmc && !thread_selfcounts(2, b, 16 * mc_lv)) {
    int e = mc_eco && mc_lv > 1;                 /* on the efficiency cores the other counter is the foreign one */
    t->ins = b[2 * e]; t->cyc = b[2 * e + 1];
    if (mc_lv > 1) t->ecyc = b[3 - 2 * e];
  }
  t->ns = mc_ns();
}
/* Wait until the scheduler runs us on a performance core. A busy machine starts short-lived
   processes on efficiency cores; spinning at user-interactive QoS moves us up. */
static int mc_settle(void) {
  if (!mc_pmc || mc_lv < 2) return 1;
  uint64_t t0 = mc_ns(); mc_t a, b;
  for (int good = 0; mc_ns() - t0 < 3000000000ull;) {
    mc_read(&a); while (mc_ns() - a.ns < 100000) ; mc_read(&b);
    if (b.ecyc != a.ecyc) good = 0; else if (++good == 10) return 1;
  }
  return 0;
}
static void mc_init(void) {
  size_t n = sizeof mc_lv; uint64_t b[16] = {0};
  mc_eco = getenv("MC_ECORE") != 0;
  pthread_set_qos_class_self_np(mc_eco ? QOS_CLASS_BACKGROUND : QOS_CLASS_USER_INTERACTIVE, 0);
  if (sysctlbyname("hw.nperflevels", &mc_lv, &n, 0, 0) || mc_lv < 1 || mc_lv > 8) mc_lv = 1;
  mc_pmc = !getenv("MC_NO_PMC") && !thread_selfcounts(2, b, 16 * mc_lv) && b[0] + b[2] > 0;
  mc_settle();
}
#else
static int mc_settle(void) { return 1; }
#include <sched.h>
#include <sys/syscall.h>
#include <sys/ioctl.h>
#include <linux/perf_event.h>
static int mc_fd = -1;
static inline uint64_t mc_ns(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC_RAW, &t); return t.tv_sec * 1000000000ull + t.tv_nsec; }
static inline void mc_read(mc_t *t) {
  uint64_t b[3];
  t->cyc = t->ins = t->ecyc = 0;
  if (mc_pmc && read(mc_fd, b, 24) == 24) { t->cyc = b[1]; t->ins = b[2]; }
  t->ns = mc_ns();
}
static int mc_evt(int cfg, int grp) {
  struct perf_event_attr a; memset(&a, 0, sizeof a);
  a.type = PERF_TYPE_HARDWARE; a.size = sizeof a; a.config = cfg; a.exclude_kernel = 1; a.exclude_hv = 1;
  a.read_format = PERF_FORMAT_GROUP;
  return (int)syscall(SYS_perf_event_open, &a, 0, -1, grp, 0);
}
static void mc_init(void) {
  /* pin to the fastest allowed core type, and inside it to the core that is free right now */
  cpu_set_t all, one; long best = -1; uint64_t bt = ~0ull; int pick = -1;
  if (!sched_getaffinity(0, sizeof all, &all)) {
    for (int pass = 0; pass < 2; pass++) for (int c = 0; c < CPU_SETSIZE; c++) if (CPU_ISSET(c, &all)) {
      char p[128]; long v = 0; FILE *f;
      snprintf(p, sizeof p, "/sys/devices/system/cpu/cpu%d/cpu_capacity", c);
      if ((f = fopen(p, "r"))) { if (fscanf(f, "%ld", &v) != 1) v = 0; fclose(f); }
      snprintf(p, sizeof p, "/sys/devices/system/cpu/cpu%d/cpufreq/cpuinfo_max_freq", c);
      if (!v && (f = fopen(p, "r"))) { if (fscanf(f, "%ld", &v) != 1) v = 0; fclose(f); }
      if (!pass) { if (v > best) best = v; continue; }
      if (v < best - best / 10) continue;
      CPU_ZERO(&one); CPU_SET(c, &one); if (sched_setaffinity(0, sizeof one, &one)) continue;
      uint64_t s = mc_ns(); for (volatile int i = 0; i < 100000; i++); s = mc_ns() - s;
      if (s < bt) { bt = s; pick = c; }
    }
    if (pick >= 0) { CPU_ZERO(&one); CPU_SET(pick, &one); sched_setaffinity(0, sizeof one, &one); }
  }
  if (!getenv("MC_NO_PMC")) {
    mc_t t0, t1; mc_fd = mc_evt(PERF_COUNT_HW_CPU_CYCLES, -1);
    if (mc_fd >= 0 && mc_evt(PERF_COUNT_HW_INSTRUCTIONS, mc_fd) >= 0) {
      mc_pmc = 1; mc_read(&t0); for (volatile int i = 0; i < 1000; i++); mc_read(&t1);
      mc_pmc = t1.cyc > t0.cyc;
    }
  }
}
#endif
static inline void mc_sub(mc_t *d, const mc_t *a, const mc_t *b) {
  d->ns = b->ns - a->ns; d->cyc = b->cyc - a->cyc; d->ins = b->ins - a->ins; d->ecyc = b->ecyc - a->ecyc;
}
'''


def posix_only(cmd):
    if host()["os"] == "windows":
        die("mc %s needs POSIX signals and guard pages. Fix: run it inside WSL (same CPU, same cycles)" % cmd)


def sym(name):
    return ("_" if host()["os"] == "darwin" else "") + name


def cc():
    return need_tool("clang", "gcc", "cc")


def cc_flags():
    """Target flag for a python running under another arch than the compiler default (Rosetta)."""
    return ["-arch", host()["arch"]] if host()["os"] == "darwin" else []


def native_flag():
    """The flag that makes the rival compiler tune for this very chip."""
    fl = "-mcpu=native" if host()["arch"] == "arm64" else "-march=native"
    with tempfile.TemporaryDirectory(prefix="mc-cc-") as d:
        with open(d + "/t.c", "w") as f:
            f.write("int x;\n")
        ok = sh([cc()] + cc_flags() + [fl, "-c", d + "/t.c", "-o", d + "/t.o"]).returncode == 0
    return [fl] if ok else []


def run_env():
    return dict(os.environ)
