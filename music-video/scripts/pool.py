#!/usr/bin/env python3
"""pool.py N cmd... -- run 'cmd ID' for each ID on stdin, rolling pool of N, up to 3 attempts each.
Preflight before the batch: the API keys the command needs must be set, Replicate auth must pass (GET /v1/account), and the
first ID runs alone until it is past submission (PREFLIGHT_WAIT s, default 45), so a dead key or an empty balance costs one call.
The pool stops on 401/402/403, auth and balance errors instead of retrying (BERLOGA 2 burned 45 retries on an empty fal balance).
A prompt-lint refusal is never retried."""
import sys, subprocess, concurrent.futures as cf, time, os, re, threading, urllib.request
n = int(sys.argv[1]); cmd = sys.argv[2:]; ids = [l.strip() for l in sys.stdin if l.strip()]
FATAL = re.compile(r"HTTP 40[123]\b|Unauthori[sz]ed|Unauthenticated|Forbidden|Exhausted balance|insufficient (?:credit|balance|funds)|User is locked|invalid (?:api )?(?:key|token)", re.I)
STOP = threading.Event(); WHY = []
def preflight():
    c = " ".join(cmd); need = []
    if any(k in c for k in ("fal.py", "plate_refs", "plate_fal")): need.append(("FAL_KEY", "FAL_KEY_ID"))
    if any(k in c for k in ("rep.py", "plate.py", "kf.py", "fix.py", "trike_edit")): need.append(("REPLICATE_API_TOKEN",))
    if any(k in c for k in ("caption", "shot_audit", "style_audit")): need.append(("OPENROUTER_API_KEY",))
    for keys in need:
        if not any(os.environ.get(k) for k in keys): print(f"PREFLIGHT: {' or '.join(keys)} is not set; nothing submitted"); return False
    if os.environ.get("REPLICATE_API_TOKEN") and ("REPLICATE_API_TOKEN",) in need:
        r = urllib.request.Request("https://api.replicate.com/v1/account", headers={"Authorization": "Bearer " + os.environ["REPLICATE_API_TOKEN"], "User-Agent": "gsb-pipeline/1.0 (python)"})  # rep.py's agent: Replicate answers 403 (Cloudflare 1010) to Python-urllib
        try: urllib.request.urlopen(r, timeout=20)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403): print(f"PREFLIGHT: Replicate auth failed (HTTP {e.code}); nothing submitted"); return False
        except Exception as e: print(f"PREFLIGHT: Replicate auth check skipped ({type(e).__name__})")
    return True
def run(i):
    out = ""
    for k in range(3):
        if STOP.is_set(): return f"{i} SKIPPED: pool stopped ({WHY[0]})"
        r = subprocess.run(cmd + [i], capture_output=True, text=True); out = r.stdout + r.stderr
        if '"succeeded"' in out: return f"{i} ok (try {k+1})"
        if '"lint_refused"' in out: return f"{i} REFUSED by the prompt lint: fix the prompt, add lint_allow, or pass --allow"
        m = FATAL.search(out)
        if m: WHY.append(m.group(0)); STOP.set(); return f"{i} FATAL ({m.group(0)}), pool stopped: {out[-300:]}"
        time.sleep(20)
    return f"{i} FAILED: {out[-200:]}"
if not preflight(): sys.exit(2)
with cf.ThreadPoolExecutor(n) as ex:
    futs = {}
    if ids:  # canary: auth and balance errors surface at submission, within seconds
        futs[ids[0]] = ex.submit(run, ids[0])
        try: futs[ids[0]].result(timeout=float(os.environ.get("PREFLIGHT_WAIT", 45)))
        except cf.TimeoutError: pass
    if not STOP.is_set():
        for i in ids[1:]: futs[i] = ex.submit(run, i)
    bad = 0
    for i in ids: r = futs[i].result() if i in futs else f"{i} SKIPPED: pool stopped ({WHY[0]})"; bad += f"{i} ok" not in r; print(r, flush=True)
sys.exit(2 if STOP.is_set() else 1 if bad else 0)
