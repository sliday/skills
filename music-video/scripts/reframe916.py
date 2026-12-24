#!/usr/bin/env python3
"""reframe916.py plan | prep N | run N | conform N | all -- 9:16 that keeps composition: vision-guided wide crop + Luma Reframe outpaint.
- Each frame keeps a WIN-wide window (62.5% of the 16:9 width, vs 31.6% for a plain 9:16 crop), centred on the faces/action from
  docs/vertical_plan.json (eased within each edit segment).
- Chunks of <= 9.5 s that start and end on hard cuts go to luma/reframe-video (Replicate, $0.06/s of output), which places the 10:9
  window full-width in a 720x1280 frame and generates the sky above and the ground below.
- conform: each result is resampled to its chunk's exact frame count, upscaled to 1080x1920, written as render/vframes_reframe/<frame>.jpg."""
import sys, os, json, subprocess, pathlib, math
import numpy as np, cv2
B = os.path.expanduser("~/Playground/slopcore/berloga3"); HO = os.path.expanduser("~/Playground/slopcore/berloga3_parent_handoff"); os.chdir(HO)
SRC = B + "/render/frames_clean"; OUT = B + "/render/vframes_reframe"; R = pathlib.Path("reframe"); R.mkdir(exist_ok=True)
FPS, SW, SH = 24, 1920, 1080; WIN = 0.625; CW = int(round(SW * WIN / 2)) * 2   # 1200 px window
MAXF = int(9.5 * FPS)
PROMPT = ("A naive nocturne surrealist oil painting on canvas, one continuous shot. Extend the scene above and below in the same painting style: "   # never name the moon: Luma paints one in
          "above, more of the same dark sky with the same clouds, smoke and glow; below, more of the same ground, mud, grass, water and floor, "
          "with the same light and colours. Keep every character, face, object and motion exactly as it is.")

def segments(): return json.load(open(B + "/docs/vertical_plan.json"))["segments"]

def plan():
    segs = segments(); chunks = []; cur = None
    for s in segs:
        pieces = []; f0, f1 = s["f0"], s["f1"]
        while f1 - f0 + 1 > MAXF: pieces.append((f0, f0 + MAXF - 1)); f0 += MAXF
        pieces.append((f0, f1))
        for a, b in pieces:
            if cur and (b - cur[0] + 1) <= MAXF: cur[1] = b
            else:
                if cur: chunks.append(cur)
                cur = [a, b]
    chunks.append(cur)
    # Luma needs a few seconds: merge a too-short chunk into its neighbour when that stays <= 10 s
    fixed = []
    for c in chunks:
        if fixed and (c[1] - c[0] + 1) < 2 * FPS and (c[1] - fixed[-1][0] + 1) <= 10 * FPS: fixed[-1][1] = c[1]
        else: fixed.append(c)
    if len(fixed) > 1 and (fixed[0][1] - fixed[0][0] + 1) < 2 * FPS and (fixed[1][1] - fixed[0][0] + 1) <= 10 * FPS: fixed[0:2] = [[fixed[0][0], fixed[1][1]]]   # the first has only a next one
    out = [{"n": i, "f0": a, "f1": b, "dur": round((b - a + 1) / FPS, 3)} for i, (a, b) in enumerate(fixed)]
    json.dump(out, open(R / "chunks.json", "w"), indent=1)
    print(len(out), "chunks;", "min %.2f s max %.2f s" % (min(c["dur"] for c in out), max(c["dur"] for c in out)), "total %.1f s" % sum(c["dur"] for c in out))

def centre(f, segs):
    s = next((g for g in segs if g["f0"] <= f <= g["f1"]), segs[-1])
    k = (f - s["f0"]) / max(1, s["f1"] - s["f0"]); k = k * k * (3 - 2 * k)
    x = s["x0"] + (s["x1"] - s["x0"]) * k
    return min(1 - WIN / 2, max(WIN / 2, x))

def prep(n):
    c = json.load(open(R / "chunks.json"))[n]; segs = segments(); d = R / f"c{n:02d}"; d.mkdir(exist_ok=True)
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{CW}x{SH}", "-r", str(FPS), "-i", "-", "-map_metadata", "-1",
                            "-c:v", "libx264", "-preset", "slow", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(d / "in.mp4")], stdin=subprocess.PIPE)
    for f in range(c["f0"], c["f1"] + 1):
        im = cv2.imread(f"{SRC}/{f:05d}.jpg"); x0 = int(round(centre(f, segs) * SW - CW / 2)); x0 = min(SW - CW, max(0, x0))
        enc.stdin.write(np.ascontiguousarray(im[:, x0:x0 + CW]).tobytes())
    enc.stdin.close(); enc.wait()
    h = int(round(720 * SH / CW))                                                 # 10:9 window placed full-width in 720x1280
    inp = {"video": str(d / "in.mp4"), "prompt": PROMPT, "aspect_ratio": "9:16",
           "x_start": 0, "x_end": 720, "y_start": (1280 - h) // 2, "y_end": (1280 - h) // 2 + h}
    json.dump(inp, open(d / "in_reframe.json", "w")); print(f"chunk {n}: frames {c['f0']}-{c['f1']} ({c['dur']} s), {os.path.getsize(d / 'in.mp4') / 1e6:.1f} MB")

def run(n):
    d = R / f"c{n:02d}"
    if any(p.suffix == ".mp4" and p.stem == "out" for p in d.iterdir()): print(f"chunk {n}: already done"); return
    r = subprocess.run(["python3", "tools/rep.py", "luma/reframe-video", str(d / "in_reframe.json"), str(d / "out")], capture_output=True, text=True)
    print(f"chunk {n}:", (r.stdout.strip() or r.stderr.strip())[-300:], flush=True)

def conform(n):
    c = json.load(open(R / "chunks.json"))[n]; d = R / f"c{n:02d}"; src = d / "out.mp4"; nf = c["f1"] - c["f0"] + 1
    os.makedirs(OUT, exist_ok=True)
    dur = float(json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(src)], capture_output=True, text=True).stdout)["format"]["duration"])
    tmp = d / "frames"; tmp.mkdir(exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vf", f"setpts=PTS*{nf / FPS / dur:.6f},fps={FPS},scale=1080:1920:flags=lanczos",
                    "-frames:v", str(nf), "-q:v", "2", str(tmp / "%05d.jpg")], check=True)
    got = sorted(tmp.glob("*.jpg"))
    for i in range(nf): os.replace(got[min(i, len(got) - 1)], f"{OUT}/{c['f0'] + i:05d}.jpg") if i < len(got) else __import__("shutil").copy(f"{OUT}/{c['f0'] + i - 1:05d}.jpg", f"{OUT}/{c['f0'] + i:05d}.jpg")
    print(f"chunk {n}: {dur:.2f} s result -> {nf} frames")

if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "plan": plan()
    elif cmd == "all":
        import concurrent.futures as cf
        C = json.load(open(R / "chunks.json")); todo = [c["n"] for c in C]
        for n in todo:
            if not (R / f"c{n:02d}" / "in_reframe.json").exists(): prep(n)
        with cf.ThreadPoolExecutor(int(sys.argv[2]) if len(sys.argv) > 2 else 6) as ex: list(ex.map(run, todo))
        for n in todo: conform(n)
    else: {"prep": prep, "run": run, "conform": conform}[cmd](int(sys.argv[2]))
