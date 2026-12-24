#!/usr/bin/env python3
"""vertical_plan.py frames_dir out.json -- 9:16 pan-and-scan plan for a finished 16:9 cut.
Segments = the edit as rendered: montage cuts (docs/montage.json) override shots (docs/shots.json).
For each segment, Gemini 2.5 Flash (OpenRouter) gets the first and last rendered frame and returns the horizontal span of the
subjects that carry the shot. The 9:16 window (0.316 of the width) then
  - follows the subject centre from start to end (smoothstep), when the subject fits the window;
  - sweeps across the subject span in the direction the action moves, when it is wider.
x values are window centres as fractions of the 16:9 width, clamped so the window stays inside the frame."""
import sys, os, json, base64, urllib.request, concurrent.futures as cf
B = os.path.expanduser("~/Playground/slopcore/berloga3"); FR, OUT = sys.argv[1], sys.argv[2]; FPS = 24; WIN = (1080 * 9 / 16) / 1920
S = json.load(open(B + "/docs/shots.json")); MF = B + "/docs/montage.json"; M = json.load(open(MF))["cuts"] if os.path.exists(MF) else []
NF = len([f for f in os.listdir(FR) if f.endswith(".jpg")])
def seg_at(f):
    t = f / FPS; m = next((c for c in M if c["t0"] <= t < c["t1"]), None)
    return ("m:" + m["id"]) if m else ("s:" + next((s["id"] for s in S if s["t0"] <= t < s["t1"]), S[-1]["id"]))
segs = []
for f in range(NF):
    k = seg_at(f)
    if segs and segs[-1]["key"] == k: segs[-1]["f1"] = f
    else: segs.append({"key": k, "f0": f, "f1": f})
Q = ("Two frames (first and last) of one shot of a painted music video, 16:9. A vertical 9:16 phone version will show only a narrow vertical strip "
     "about 32% of the width. Find what the viewer must see: the characters, the vehicle, the key action or object (ignore empty sky, plain ground, distant scenery). "
     "Answer ONLY JSON: {\"first\": [left, right], \"last\": [left, right], \"focus_first\": x, \"focus_last\": x, \"direction\": \"left\"|\"right\"|\"none\", \"what\": \"<max 8 words>\"} "
     "where left/right are the horizontal extent of that subject as fractions 0..1 of the frame width in each frame; focus_first/focus_last are the single best centre (0..1) "
     "for a narrow vertical crop in each frame: the faces of the characters first (as many faces as fit), else the key action or object; direction is where the main action moves.")
def ask(sg):
    imgs = []
    for f in (sg["f0"] + min(2, sg["f1"] - sg["f0"]), max(sg["f0"], sg["f1"] - 2)):
        imgs.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(open(f"{FR}/{f:05d}.jpg", "rb").read()).decode()}})
    body = {"model": "google/gemini-2.5-flash", "messages": [{"role": "user", "content": [{"type": "text", "text": Q}] + imgs}], "max_tokens": 300, "response_format": {"type": "json_object"}}
    r = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", data=json.dumps(body).encode(),
                               headers={"Authorization": "Bearer " + os.environ["OPENROUTER_API_KEY"], "Content-Type": "application/json"})
    for _ in range(3):
        try:
            t = json.load(urllib.request.urlopen(r, timeout=120))["choices"][0]["message"]["content"]; d = json.loads(t[t.find("{"):t.rfind("}") + 1])
            assert len(d["first"]) == 2 and len(d["last"]) == 2; return d
        except Exception as e: err = str(e)
    return {"first": [0.34, 0.66], "last": [0.34, 0.66], "direction": "none", "what": "fallback centre: " + err[:60]}
with cf.ThreadPoolExecutor(8) as ex: res = list(ex.map(ask, segs))
clamp = lambda x: min(1 - WIN / 2, max(WIN / 2, x))
for sg, d in zip(segs, res):
    (a0, b0), (a1, b1) = sorted(d["first"]), sorted(d["last"])
    span = max(b0, b1) - min(a0, a1)
    if max(b0 - a0, b1 - a1) <= WIN * 1.1:          # subject fits: follow its centre
        x0, x1 = (a0 + b0) / 2, (a1 + b1) / 2
    else:                                           # wider than the window: follow the focus point (faces first), never sweep blindly
        x0, x1 = float(d.get("focus_first", (a0 + b0) / 2)), float(d.get("focus_last", (a1 + b1) / 2))
    sg.update(x0=round(clamp(x0), 3), x1=round(clamp(x1), 3), what=d.get("what", ""), span=round(span, 2))
json.dump({"win": WIN, "segments": segs}, open(OUT, "w"), indent=1, ensure_ascii=False)
for sg in segs: print(f'{sg["key"]:16s} {sg["f0"]/FPS:6.1f}-{(sg["f1"]+1)/FPS:6.1f}s x {sg["x0"]:.2f}->{sg["x1"]:.2f} span {sg["span"]:.2f} {sg["what"]}')
bad = sum(str(sg["what"]).startswith("fallback centre") for sg in segs)
if bad: sys.exit(f"{bad} of {len(segs)} segments got no vision answer and sit at the centre: re-run before you pay for the outpaint")
