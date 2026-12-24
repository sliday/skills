#!/usr/bin/env python3
"""shot_audit.py -- classify every shot of the v3 render (frame at 30% and 70% of the slot) for shot size, camera height, viewing angle, subject.
Gemini 2.5 Flash via OpenRouter, 8 threads -> docs/shot_audit.json"""
import json, os, base64, urllib.request, concurrent.futures as cf
B = os.path.expanduser("~/Playground/slopcore/berloga3"); S = json.load(open(B + "/docs/shots.json"))
Q = ("Two frames from one shot of an animated painting. Answer ONLY compact JSON with keys: size (one of: extreme_wide, wide, medium_wide, medium, close_up, extreme_close_up), "
     "height (one of: birds_eye, high, eye_level, low, worms_eye), view (one of: frontal, three_quarter, profile, from_behind, over_shoulder, top_down), "
     "subject (max 8 words), camera_move (one of: static, push_in, pull_out, pan, track, tilt, unclear: compare frame 1 and 2), dutch (true/false).")
def ask(s):
    imgs = []
    for frac in (0.3, 0.7):
        f = int((s["t0"] + (s["t1"] - s["t0"]) * frac) * 24)
        imgs.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(open(f"{B}/render/frames_v3/{f:05d}.jpg", "rb").read()).decode()}})
    body = {"model": "google/gemini-2.5-flash", "messages": [{"role": "user", "content": [{"type": "text", "text": Q}] + imgs}], "max_tokens": 300, "response_format": {"type": "json_object"}}
    r = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", data=json.dumps(body).encode(), headers={"Authorization": "Bearer " + os.environ["OPENROUTER_API_KEY"], "Content-Type": "application/json"})
    for i in range(3):
        try:
            t = json.load(urllib.request.urlopen(r, timeout=120))["choices"][0]["message"]["content"]
            t = t[t.find("{"):t.rfind("}") + 1]; d = json.loads(t); d.update(id=s["id"], t0=s["t0"], t1=s["t1"]); return d
        except Exception as e: err = str(e)
    return {"id": s["id"], "t0": s["t0"], "t1": s["t1"], "error": err}
with cf.ThreadPoolExecutor(8) as ex: out = list(ex.map(ask, S))
json.dump(out, open("docs/shot_audit.json", "w"), indent=1, ensure_ascii=False)
for d in out: print(f'{d["id"]:5s} {d["t0"]:6.1f} {d.get("size","?"):16s} {d.get("height","?"):9s} {d.get("view","?"):13s} {d.get("camera_move","?"):9s} {"DUTCH" if d.get("dutch") else ""} {d.get("subject", d.get("error",""))}')
