#!/usr/bin/env python3
"""kf.py <start|mid|end> <shot_id> -- keyframe via gpt-image-2.5-sunburst. mid/end are edits of keyframes/<id>_start.jpg.
storyboard.py emits mid/end prompts only for end_state_change shots. After an end frame, kf.py prints the mean start/end grayscale
difference at 256x144 as a record, not a verdict: on BERLOGA 2 it did not separate morphing plates from good ones (the hard fail c08 scored 12.4,
16 of the 23 shots the critique passed scored below 13, c16 scored 38.6). Judge the pair on a contact sheet: the end frame must show the state change."""
import json, sys, subprocess, pathlib
kind, sid = sys.argv[1], sys.argv[2]
s = next(x for x in json.load(open("docs/shots.json")) if x["id"] == sid)
prompt = s[f"kf_{kind}"]
if not prompt: print('{"status": "succeeded", "skipped": true}'); sys.exit()
imgs = ([f"keyframes/{sid}_start.jpg"] if kind != "start" else []) + s["refs"]
inp = {"prompt": prompt, "input_images": imgs, "aspect_ratio": "2048x1152", "quality": "high", "output_format": "jpeg", "moderation": "low"}
pathlib.Path(f"keyframes/in_{sid}_{kind}.json").write_text(json.dumps(inp, ensure_ascii=False))
r = subprocess.run(["python3", "tools/rep.py", "openai/gpt-image-2.5-sunburst", f"keyframes/in_{sid}_{kind}.json", f"keyframes/{sid}_{kind}"], capture_output=True, text=True); out = r.stdout + r.stderr  # pool.py reads HTTP 401/402/403 from stderr
import os
if os.path.exists(f"keyframes/{sid}_{kind}.jpeg"): os.replace(f"keyframes/{sid}_{kind}.jpeg", f"keyframes/{sid}_{kind}.jpg")
print(out)
if '"succeeded"' not in out: sys.exit(1)
if kind == "end" and os.path.exists(f"keyframes/{sid}_end.jpg"):
    import numpy as np; from PIL import Image
    g = lambda f: np.asarray(Image.open(f).convert("L").resize((256, 144)), dtype=float)
    d = float(np.abs(g(f"keyframes/{sid}_start.jpg") - g(f"keyframes/{sid}_end.jpg")).mean())
    print(f"{sid} start/end difference {d:.1f} (a record, not a verdict): put start and end on a contact sheet and pin the end frame only if it shows the state change")
