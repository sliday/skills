"""`mc race --mutate`: break one instruction at a time, run the same fuzz on each broken copy, name what no case notices."""
import os
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor
from .common import disassemble, host, need_tool, sh

NOP, TRAP = 0xd503201f, 0xd4200000
EDGE = {8: 2, 2: 8, 9: 3, 3: 9, 10: 12, 12: 10, 11: 13, 13: 11}       # hi/hs, ls/lo, ge/gt, lt/le: the same test, one off
JUMP = re.compile(r"(b|bl|b\.\w+|bc\.\w+|cbn?z|tbn?z|j\w+|call|loop\w*)\s.*?(0x[0-9a-f]+)$")
STOP = re.compile(r"(b|br|braa\w*|ret\w*|udf|brk|jmp|ud2|int3|hlt)\b(?!\.)")
IDLE = re.compile(r"(nop|ret\w*|prfm|prefetch\w*|hint|bti|yield|endbr64|int3|brk|udf|ud2|\.\w+)\b")


def walk(o, start):
    """Follow the code of a read object from the entry -> ({address: (bytes, text)}, [blocks: lists of addresses], [indirect jumps])."""
    rows = {a: (b, t) for a, b, t in disassemble(o["text"], host()["arch"])}
    calls = {r: o["syms"].get(s) for r, s in o["relocs"]}         # a call the linker fills in shows its own address, not the target
    todo, seen, heads, blind = [start], set(), {start}, []
    while todo:
        a = todo.pop()
        while a in rows and a not in seen:
            seen.add(a)
            b, t = rows[a]
            m = JUMP.match(t)
            if m:
                r = next((r for r in range(a, a + len(b)) if r in calls), None)
                to = int(m.group(2), 16) if r is None else calls[r]
                if to is not None:
                    heads.add(to)
                    todo.append(to)
                heads.add(a + len(b))
            elif re.match(r"(br|braa\w*|blr\w*|jmp|call)\s", t):
                blind.append(a)
            if STOP.match(t):
                break
            a += len(b)
    blocks = []
    for a in sorted(seen):
        if a in heads or not blocks or blocks[-1][-1] + len(rows[blocks[-1][-1]][0]) != a:
            blocks.append([])
        blocks[-1].append(a)
    return {a: rows[a] for a in seen}, blocks, blind


def breaks(b, t):
    """[(what was done, new bytes)] for one instruction. Few kinds, chosen so that a survivor means something."""
    if IDLE.match(t):
        return []
    if host()["arch"] != "arm64":
        return [("deleted", b"\x90" * len(b))]
    w, out = int.from_bytes(b, "little"), [("deleted", NOP)]
    if w & 0xff000010 == 0x54000000 and w & 15 in EDGE:                       # b.cond
        out.append(("condition one off", w & ~15 | EDGE[w & 15]))
    elif w & 0x1fe00800 in (0x1a800000, 0x1a400800, 0x1a400000) and w >> 12 & 15 in EDGE:      # csel family, ccmp
        out.append(("condition one off", w & ~0xf000 | EDGE[w >> 12 & 15] << 12))
    elif w & 0x9f20f400 == 0x0e203400:                                        # vector cmhi/cmhs, cmgt/cmge
        out.append(("compare one off", w ^ 0x800))
    elif w & 0x1f800000 == 0x11000000 and w >> 10 & 4095 < 4095 and not (w & 31 == 31 and w & 1 << 29):      # add/sub #imm, not cmp: its branch is moved above
        out.append(("constant + 1", w + (1 << 10)))
    elif w & 0x7f800000 == 0x52800000 and w >> 5 & 0xffff < 0xffff:           # movz
        out.append(("constant + 1", w + (1 << 5)))
    elif w & 0x3b000000 == 0x39000000 and w >> 10 & 4095 < 4095 and w & 0xffc00000 != 0xf9800000:            # load, store with an offset
        out.append(("offset + 1 item", w + (1 << 10)))
    return [(k, v.to_bytes(4, "little")) for k, v in out]


def run(o, R, d, hinfo, start, hsym, L0, link_rest, times, explain, sme):
    """L0: the "library|symbol" list of the unbroken run. sme: the code enters streaming mode. link_rest: link line parts for the driver."""
    mac = host()["os"] == "darwin"
    code, blocks, blind = walk(hinfo, start)
    fixed = {a for a in code for r, _ in hinfo["relocs"] if a <= r < a + len(code[a][0])}       # the linker writes into these
    if any(re.match(r"(svc|syscall|sysenter|int\s)", t) for _, t in code.values()):
        R["mutate"] = {"refused": "the code makes system calls: a broken copy could ask the kernel for anything"}
        return
    with open(d + "/hand.o", "rb") as f:
        whole = f.read()
    base = hinfo["at"]
    trap = lambda b: TRAP.to_bytes(4, "little") if host()["arch"] == "arm64" else b"\xcc" + b[1:]
    jobs = [("control", None, b"")]
    for n, bl in enumerate(blocks):
        a = next((a for a in bl if a not in fixed), None)
        if a is not None:
            jobs.append(("trap", n, (a, trap(code[a][0]))))
    first = len(jobs)
    for n, bl in enumerate(blocks):
        for a in bl:
            jobs += [(k, n, (a, v)) for k, v in ([] if a in fixed else breaks(*code[a]))]

    def make(i):
        kind, _, p = jobs[i]
        u, obj = "mc_m%d" % i, d + "/m%d.o" % i
        new = whole if kind == "control" else whole[:base + p[0]] + p[1] + whole[base + p[0] + len(p[1]):]
        with open(obj, "wb") as f:
            f.write(new)
        cmd = ([need_tool("ld"), "-r", "-arch", host()["arch"], obj, "-alias", hsym, "_" + u, "-exported_symbol", "_" + u, "-o", d + "/%s.o" % u] if mac
               else [link_rest[0], "-shared", obj, "-o", d + "/%s.so" % u, "-lm"])
        r = sh(cmd)
        return None if r.returncode else "|" + u if mac else d + "/%s.so|%s" % (u, o.sym)

    env = {k: v for k, v in os.environ.items() if k not in ("MC_DUMP", "MC_ALARM")}
    with ThreadPoolExecutor(min(8, max(2, (os.cpu_count() or 4) // 2))) as ex:
        syms = list(ex.map(make, range(len(jobs))))
        drv = d + "/drv"
        if mac:             # one program for all copies: macOS scans each new binary
            drv = d + "/drvm"
            r = sh(link_rest + [d + "/%s.o" % s[1:] for s in syms if s] + ["-Wl,-export_dynamic", "-o", drv])
            if r.returncode:
                R["mutate"] = {"refused": "the broken copies do not link: " + r.stderr.strip()[-300:]}
                return

        def test(i):
            if not syms[i]:
                return "unclear"
            if i and time.time() > end:
                return "not tried"
            r = sh([drv, "fuzz", str(o.seed)] + L0[:-1] + [syms[i], str(o.cases), ",".join(map(str, times))], timeout=max(1, end - time.time()) if i else 300, env=env)
            if r.returncode == 124:
                return "not tried" if i else "unclear"
            if r.returncode == 0 and "OKFUZZ" in r.stdout:
                return "passed"
            kinds = {k for k, _ in explain(r.stdout, hinfo, start)[0]}
            return "noticed" if kinds & {"crash", "abi", "bounds", "result"} else "unclear"

    # one SME unit serves a whole cluster of cores: eight copies at once are slower than one after the other
    t = time.time()
    got = [test(0)]             # the unbroken copy, with the limit of the race: its time sets the limit for the others
    env["MC_ALARM"] = str(min(10, max(3, int(3 * (time.time() - t)) + 1)))
    end = time.time() + o.mutate
    with ThreadPoolExecutor(1 if sme else min(8, max(2, (os.cpu_count() or 4) // 2))) as ex:
        got += ex.map(test, range(1, first))
        dark = {jobs[i][1] for i in range(1, first) if got[i] == "passed"}
        todo = [i for i in range(first, len(jobs)) if jobs[i][1] not in dark]
        random.Random(1).shuffle(todo)          # if the time runs out, what is left is spread over the code
        res = dict(sorted(zip(todo, ex.map(test, todo))))
        todo.sort()
    if got[0] != "passed":
        R["mutate"] = {"refused": "the unbroken copy does not pass in this harness (%s), so no result counts" % got[0]}
        return
    row = lambda i: {"at": jobs[i][2][0] - start, "asm": code[jobs[i][2][0]][1], "break": jobs[i][0]}
    runs = []
    for n in sorted(dark):                          # neighbours are one finding
        if runs and runs[-1][-1] + len(code[runs[-1][-1]][0]) == blocks[n][0]:
            runs[-1] += blocks[n]
        else:
            runs.append(list(blocks[n]))
    left = sum(v == "not tried" for v in res.values())
    blocks_left = got.count("not tried")
    R["mutate"] = {
        "copies": len(todo) - left, "not_tried": left, "blocks_not_tried": blocks_left, "noticed": sum(v == "noticed" for v in res.values()),
        "unclear": [row(i) for i in todo if res[i] == "unclear"],
        "not_seen": [row(i) for i in todo if res[i] == "passed"],
        "not_run": [{"from": b[0] - start, "to": b[-1] - start, "count": len(b), "asm": code[b[0]][1]} for b in runs],
        "linker": len(fixed), "blind": [a - start for a in blind if not a in fixed]}


def show(M):
    if "refused" in M:
        print("  mutate: not done. " + M["refused"])
        return
    print("  mutate: %d broken copies, one instruction each, same fuzz: %d noticed, %d not seen, %d unclear" % (M["copies"], M["noticed"], len(M["not_seen"]), len(M["unclear"])))
    for b in M["not_run"]:
        print("    NOT RUN   +0x%x to +0x%x, %d instructions, from `%s`: no case gets there, so the PASS says nothing about them" % (b["from"], b["to"], b["count"], b["asm"]))
    ways = [m for m in M["not_seen"] if m["break"] == "condition one off"]
    for name, L in (("NOT SEEN", [m for m in M["not_seen"] if m not in ways]), ("UNCLEAR ", M["unclear"])):
        for m in L[:24]:
            print("    %s  +0x%-4x %-42s %s" % (name, m["at"], m["asm"], m["break"]))
        if len(L) > 24:
            print("    %s  and %d more: --json has all" % (name, len(L) - 24))
    if ways:
        print("    NOT SEEN  %d conditions one off (hi for hs, lo for ls): %s" % (len(ways), ", ".join("+0x%x" % m["at"] for m in ways)))
        print("              usual where both ways are right at the limit, a mistake where only one is")
    if M["not_tried"] or M["blocks_not_tried"]:
        print("    NOT TRIED %d copies%s, the time was up: --mutate SECONDS gives more" % (M["not_tried"], ", and %d blocks not checked for NOT RUN" % M["blocks_not_tried"] if M["blocks_not_tried"] else ""))
    if M["not_run"]:
        print("    fix NOT RUN: a size, a range or --gen that enters the path (--n 3073,4099), or delete the path")
    if M["not_seen"]:
        print("    each NOT SEEN is one of three: a missing test (add the input), an instruction you can delete, or a choice that changes only speed")
    if M["linker"] or M["blind"]:
        print("    left out: %d instructions that the linker fills in%s" % (M["linker"], ", and code behind an indirect jump at " + ", ".join("+0x%x" % a for a in M["blind"]) if M["blind"] else ""))
