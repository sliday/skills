#!/usr/bin/env python3
"""plate.py c09 [...] -- Replicate minimax/h3, START FRAME ONLY (the BERLOGA v1 flow) + caption-grounded motion prompt (docs/motion.json).
prompt_lint.py checks every prompt before submit (negations, retired cast/props, camera verbs on LOCKED shots); --allow sends it anyway.
Replicate h3 takes 4-15 whole seconds, so plate.py rounds the fal grid's requests up (1 and 3 s become 4 s)."""
import json, sys, subprocess, pathlib, math
import prompt_lint
M = json.load(open("docs/motion.json"))
import os
SKIP = set(open("clips/SKIP").read().split()) if os.path.exists("clips/SKIP") else set()
for sid in [a for a in sys.argv[1:] if not a.startswith("--")]:
    if sid in SKIP: print('{"status": "succeeded", "skipped": true}'); continue
    if not prompt_lint.check(sid, M[sid]["prompt"], "--allow" in sys.argv): continue
    d = M[sid]["duration"]; rd = min(15, max(4, math.ceil(d)))  # Replicate h3 takes whole seconds 4-15; the fal grid's 1 and 3 s inserts fail here
    if rd != d: print(f"NOTE {sid}: Replicate h3 takes 4-15 whole seconds; requesting {rd} s for {d} s; trim it in the renderer", flush=True)
    inp = {"prompt": M[sid]["prompt"], "first_frame_image": f"keyframes/{sid}_start.jpg", "duration": rd, "ratio": "16:9", "resolution": "2K"}
    pathlib.Path(f"clips/{sid}.in.json").write_text(json.dumps(inp, ensure_ascii=False))
    r = subprocess.run(["python3", "tools/rep.py", "minimax/h3", f"clips/{sid}.in.json", f"clips/{sid}"], capture_output=True, text=True); print(r.stdout + r.stderr)
