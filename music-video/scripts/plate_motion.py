#!/usr/bin/env python3
"""plate_motion.py -> docs/plate_motion.json : per-frame motion energy of frames/<id>/ (24 fps), for active-window trimming in the renderer.
Then docs/plate_plan.json: offset past the static head (0 with "keep_head": true in docs/motion_extra.json, for a plate that continues the previous
plate's last frame or whose slow start is the action), k = 1.0 (set RETIME in the renderer within 0.9-1.1x by hand), and when the end state lands:
where a frozen tail of 0.5 s or more starts (measured), else at end_at in docs/motion.json (scripted by motion.py). need = the speed that lands the
end state on the cut; regen = it would need more than 1.1x, or the plate is shorter than 0.9x its slot. A plate that moves to its last frame is fine."""
import json, os, numpy as np
from PIL import Image
out = {}
for sid in sorted(d for d in os.listdir("frames") if os.path.isdir(f"frames/{d}")):  # skips .DS_Store
    fs = sorted(f for f in os.listdir(f"frames/{sid}") if f.endswith(".jpg"))
    if not fs: continue
    prev, e = None, [0.0]
    for f in fs:
        a = np.asarray(Image.open(f"frames/{sid}/{f}").convert("L").resize((160, 90)), dtype=float)
        if prev is not None: e.append(float(np.abs(a - prev).mean()))
        prev = a
    out[sid] = [round(x, 3) for x in e]
json.dump(out, open("docs/plate_motion.json", "w")); print(len(out), "plates profiled")
# ---- plan: play from the plate's head at 1.0x, past a measured static head; retime only within 0.9-1.1x; flag plates whose end state misses the cut ----
S = json.load(open("docs/shots.json")); plan = {}
M = json.load(open("docs/motion.json")) if os.path.exists("docs/motion.json") else {}
X = json.load(open("docs/motion_extra.json")) if os.path.exists("docs/motion_extra.json") else {}
for s in S:
    e = out.get(s["id"]); slot = s["t1"] - s["t0"]
    if not e: continue
    e = np.array(e); n = len(e)
    sm = np.convolve(e, np.ones(6) / 6, mode="same")
    thr = max(0.25, 0.35 * np.percentile(sm, 80))
    act = np.where(sm > thr)[0]
    a0, a1 = (int(act[0]), int(act[-1])) if len(act) else (0, n - 1)
    k = 1.0 if n >= slot * 24 else max(0.9, n / (slot * 24))  # 1.0x; only a plate shorter than its slot stretches, to 0.9x at most
    W = min(n, int(round(slot * k * 24)))
    o = 0 if X.get(s["id"], {}).get("keep_head") else max(0, min(a0, n - W))  # skip the static head, keep a full window
    end = (a1 + 1) / 24 if (n - 1 - a1) / 24 >= 0.5 else M.get(s["id"], {}).get("end_at")  # measured settle, else the scripted end
    need = (end - o / 24) / slot if end is not None else None  # the speed that lands the end state on the cut
    plan[s["id"]] = {"k": round(k, 3), "offset": round(o / 24, 3), "active": [round(a0 / 24, 2), round(a1 / 24, 2)], "plate": round(n / 24, 2), "slot": round(slot, 2),
                     "end": None if end is None else round(end, 2), "need": None if need is None else round(need, 2),
                     "regen": bool((need is not None and need > 1.1) or n < slot * 0.9 * 24)}
json.dump(plan, open("docs/plate_plan.json", "w"), indent=1)
for k, v in plan.items():
    if v["regen"]: print(k, "REGENERATE: the end state lands after the cut even at 1.1x, or the plate is short; re-run motion.py so the beats end before the cut", v)
    elif v["need"] is None: print(k, "no end_at in docs/motion.json and no frozen tail: check the end state on the frame at the cut", v)
    elif v["need"] > 1.0: print(k, "the end state lands after the cut at 1.0x: RETIME to", v["need"], v)
    elif v["offset"] > 0.2 or abs(v["k"] - 1) > 0.05: print(k, v)
