"""Checks of `mc lint` that run after the dataflow: atoms, delayed loads, dropped results, contract proposals."""
import bisect
import collections
import re

from .cmd_lint import CSSET, imm

# results that say how much was done, or whether it was done at all
_N, _OK = "how many bytes it moved, often fewer than asked", "whether it worked"
COUNTS = {"write": _N, "pwrite": _N, "writev": _N, "read": _N, "pread": _N, "fwrite": "how many items went out", "fread": "how many items came in",
          "CFStringGetBytes": "how many UTF-16 units it converted: it stops at half a surrogate pair", "rename": _OK, "renamex_np": _OK,
          "ftruncate": _OK, "fsync": "whether the data is on the disk"}
SENDS = ("writeToFile:", "writeToURL:", "getBytes:maxLength:", "replaceItemAtURL:", "moveItemAt")


def successors(fl):
    succ = {}
    for a, b in fl.edges:
        succ.setdefault(a, []).append(b)
    return succ


def atoms(L, flows):
    """Fall-through, short branches, adr and literal loads carry no relocation: into another atom, ld cannot see the use."""
    P, starts = L.P, L.P.atoms
    if not starts:
        return

    def atom(a):
        s, k = P.sect(a), bisect.bisect_right(starts, a) - 1
        return max(s.addr if s else a, starts[k] if k >= 0 else 0)
    for fl in flows.values():
        edges = fl.edges
        for a in fl.full:
            i = P.insns[a]
            to = []
            if P.is_code(a + 4) and (i.kind in ("seq", "bcond") or i.kind in ("bl", "blr", "svc") and (a, a + 4) in edges):
                to.append((a, a + 4, "`%s` runs on" % i.text))
            near = i.target if i.target is not None else imm(i.ops[-1]) if i.ops and (i.mn == "adr" or i.mn[:2] == "ld" and i.mem is None) else None
            if near is not None and not i.rel and P.sect(near) is P.sect(a):
                to.append((a, near, "`%s` reaches" % i.mn))
            base = fl.full[a].v.get(i.mem[0]) if i.mem and isinstance(i.mem[1], int) and i.mem[1] else None
            if base and base[0] == "a" and base[2] and P.sect(base[1]) and P.sect(base[1]) is P.sect(base[1] + i.mem[1]):
                to.append((base[1], base[1] + i.mem[1], "`%s` goes" % i.text))         # data: t1 names an atom, [t1, #4] may be the next one
            for src, b, how in to:
                if atom(b) != atom(src):
                    n = P.fname(atom(b))
                    L.hit("error", "split-atom", a, "%s from the atom of %s into the atom of %s without a relocation: ld -dead_strip deletes %s when nothing else names it. "
                          "Delete the line .subsections_via_symbols (the file is then one piece), or put `.alt_entry %s` above that label"
                          % (how, P.fname(atom(src)), n, n, n), (a, b))


def delayed(L, flows):
    """ld -delay_framework replaces adrp x, sym@GOTPAGE by a call: `bl` when the atom has an stp x29, x30 before it, else a `b` that comes back."""
    P, mine = L.P, ("o", "x30")

    def used(succ, a):
        """x30 is read, or leaves the routine, before anything loads it again: a stack copy that nobody reads helps nobody."""
        todo, seen = list(succ.get(a, ())), set()
        while todo:
            b = todo.pop()
            if b in seen:
                continue
            seen.add(b)
            j = P.insns[b]
            if j.kind == "ret" or any(r == "x30" for r, _ in j.rd) or j.kind in ("b", "br") and not succ.get(b):
                return True
            if j.kind not in ("bl", "blr") and not any(r == "x30" for r, _ in j.wr):
                todo += succ.get(b, ())
        return False
    for fl in flows.values():
        succ = successors(fl)
        for a, st in fl.full.items():
            i = P.insns[a]
            if i.mn != "adrp" or not i.rel or i.rel[2] is not True or P.resolve(i.rel) is not None or st.v["x30"] != mine or not used(succ, a):
                continue
            k = bisect.bisect_right(P.atoms, a)
            lo = max(P.sect(a).addr, P.atoms[k - 1] if k else 0)
            if any(b in P.insns and P.insns[b].mn == "stp" and P.insns[b].ops[:2] == ["x29", "x30"] for b in range(lo, a, 4)):
                L.hit("error", "delay-load", a, "%s is loaded while x30 holds the return address that this routine still needs: -delay_framework puts a bl here. "
                      "Save x30 first, or give the routine an atom of its own" % i.rel[0], (a,))


def deaf(L, j):
    """This call does not look at x0."""
    t, ext = L.callee(j)
    if t is not None:
        s = L.sum.get(t)
        return bool(s and s.out and "x0" not in s.need)
    return ext in ("___error", "_getpid", "_fork", "_pthread_self", "_mach_absolute_time", "_objc_autoreleasePoolPush")


def dropped(L, flows):
    """A call that reports in x0 how much it did, and no path that reads x0 before it is overwritten."""
    P = L.P
    for fl in flows.values():
        succ = successors(fl)
        for a, st in fl.full.items():
            i = P.insns[a]
            if i.kind != "bl":
                continue
            t, ext = L.callee(i)
            bare = (ext or "").lstrip("_")
            what = COUNTS.get(bare)
            if bare.startswith("objc_msgSend$") and bare[13:].startswith(SENDS):
                bare, what = bare[13:], _OK
            if t is not None or not what or bare == "write" and st.v["x0"] == ("c", 2) \
                    or bare == "fwrite" and any(b in P.insns and P.insns[b].rel and P.insns[b].rel[0] == "___stderrp" for b in range(a - 40, a, 4)):
                continue
            todo, seen, read, lost = list(succ.get(a, ())), set(), False, False
            while todo and not read:
                b = todo.pop()
                if b in seen:
                    continue
                seen.add(b)
                j = P.insns[b]
                if j.kind == "bl" and deaf(L, j):
                    lost = True
                elif any(r == "x0" for r, _ in j.rd) or j.kind in ("ret", "bl", "blr", "br") or j.kind == "b" and not succ.get(b):
                    read = True                     # tested, returned, or an argument
                elif any(r == "x0" for r, _ in j.wr):
                    lost = True
                else:
                    todo += succ.get(b, ())
            if lost and not read:
                L.hit("warn", "dropped-result", a, "%s says in x0 %s, and no path reads it: compare it, then go on with the rest or report the failure" % (bare, what), (a,))


def spell(regs):
    """{"x19", "x20", "nzcv"} -> "x19-x20, flags"."""
    out = []
    for k in "xv":
        n = sorted({int(r[1:].rstrip("h")) for r in regs if r[0] == k})
        while n:
            e = 1
            while e < len(n) and n[e] == n[0] + e:
                e += 1
            out.append("%s%d" % (k, n[0]) + ("-%s%d" % (k, n[e - 1]) if e > 1 else ""))
            n = n[e:]
    return ", ".join(out + ["flags"] * ("nzcv" in regs))


def proposals(L):
    """Contract lines that allow what the code does now, for somebody to confirm."""
    P, by, out = L.P, {}, []
    for t, regs in L.wish.items():
        by.setdefault(t >> 28, {})[t] = regs - L.allowed(t)
    for f, wish in sorted(by.items()):
        n = collections.Counter(r for regs in wish.values() for r in regs if r in CSSET)
        shared = {r for r, k in n.items() if k > 1}
        if shared:
            out.append("%s, near the top:   // lint: global %s" % (P.files[f - 1], spell(shared)))
        for t, regs in sorted(wish.items()):
            rest, s, c = regs - shared, L.sum.get(t), P.contract.get(t)
            if rest:
                if c and c.returns:
                    rest |= c.returns
                elif s and s.out:                   # a returns line is the full list: keep the ABI results that this routine writes
                    rest |= {r for r in ("x0", "x1") if s.out[r] == "set"}
                w = P.where(t)
                out.append("%s:%s above %s:   // lint: returns %s" % (w[0], w[1], P.fname(t), spell(rest)))
    return out
