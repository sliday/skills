#!/usr/bin/env python3
"""glow.py in.mp4 out.mp4 cx cy "t:a,t:a,..." [radius=0.07] -- screen-blend a pale-green icon glow onto a plate.
cx, cy: icon centre as fractions of the frame; the keyframes give glow strength a (0..1) at plate time t (linear in between).
Layers: a tight halo on the icon, a wide spill falling down over the bed, and a slow 1.3 Hz pulse. Deterministic."""
import sys, json, subprocess, numpy as np
src, dst, cx, cy, keys = sys.argv[1], sys.argv[2], float(sys.argv[3]), float(sys.argv[4]), sys.argv[5]
R = float(sys.argv[6]) if len(sys.argv) > 6 else 0.07
K = sorted((float(a), float(b)) for a, b in (k.split(":") for k in keys.split(",")))
info = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate", "-of", "json", src], capture_output=True, text=True).stdout)["streams"][0]
W, H = info["width"], info["height"]; n, d = map(int, info["r_frame_rate"].split("/")); fps = n / d
y, x = np.mgrid[0:H, 0:W].astype(np.float32); x /= W; y /= H; ar = W / H
halo = np.exp(-(((x - cx) * ar) ** 2 + (y - cy) ** 2) / (2 * R ** 2))  # tight halo on the icon
spill = np.exp(-(((x - cx) * ar / 2.2) ** 2 + ((y - cy - 0.32) / 1.4) ** 2) / (2 * (R * 3.2) ** 2))  # light falling down onto the bed
layer = (0.85 * halo + 0.35 * spill)[..., None] * np.array([150, 255, 170], np.float32)[None, None, :] / 255.0
def amp(t):
    if t <= K[0][0]: return K[0][1]
    for (t0, a0), (t1, a1) in zip(K, K[1:]):
        if t <= t1: return a0 + (a1 - a0) * (t - t0) / (t1 - t0)
    return K[-1][1]
dec = subprocess.Popen(["ffmpeg", "-v", "error", "-i", src, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
                        "-c:v", "libx264", "-crf", "14", "-preset", "slow", "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
                        "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", dst], stdin=subprocess.PIPE)
i = 0
while True:
    buf = dec.stdout.read(W * H * 3)
    if len(buf) < W * H * 3: break
    f = np.frombuffer(buf, np.uint8).reshape(H, W, 3).astype(np.float32) / 255.0
    t = i / fps; a = amp(t) * (1 + 0.08 * np.sin(2 * np.pi * 1.3 * t))
    g = np.clip(layer * a, 0, 1)
    out = 1 - (1 - f) * (1 - g)
    enc.stdin.write((np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8).tobytes()); i += 1
enc.stdin.close(); enc.wait(); dec.wait(); print("glow", dst, i, "frames")
