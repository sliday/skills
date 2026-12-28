#!/usr/bin/env python3
"""grade.py still <in.png> <out.jpg> | video <in.mp4> <out.mp4> -- the user's grade for the painted master (BERLOGA 3):
1. tone curve (RGB master curve read from a curve screenshot; it lowers the gamma: mids 0.53 -> 0.39, steeper highlights)
2. clarity: high-radius, low-amount unsharp on luminance (Gaussian sigma CLAR_SIGMA, amount CLAR_AMT)
3. soft sharpening: small-radius, low-amount unsharp on luminance (sigma SHARP_SIGMA, amount SHARP_AMT)
Monotone cubic interpolation of the curve; luminance-only unsharp, so colours don't fringe. Video: decode -> grade -> encode, song copied."""
import sys, subprocess, json, numpy as np, cv2
from scipy.interpolate import PchipInterpolator

CURVE = [(0.0, 0.0), (0.07, 0.02), (0.16, 0.13), (0.53, 0.39), (0.69, 0.57), (0.85, 0.86), (1.0, 1.0)]
GAMMA = 1.0                      # extra gamma on top of the curve (out = in ** GAMMA); the curve already lowers the mids
CLAR_SIGMA, CLAR_AMT = 28.0, 0.22
SHARP_SIGMA, SHARP_AMT = 1.1, 0.35

xs, ys = zip(*CURVE); f = PchipInterpolator(xs, ys)
LUT = np.clip(f(np.linspace(0, 1, 256)) ** GAMMA * 255 + 0.5, 0, 255).astype(np.uint8)

def grade(bgr):
    im = cv2.LUT(bgr, LUT)
    ycc = cv2.cvtColor(im, cv2.COLOR_BGR2YCrCb).astype(np.float32); y = ycc[..., 0]
    y = y + CLAR_AMT * (y - cv2.GaussianBlur(y, (0, 0), CLAR_SIGMA))
    y = y + SHARP_AMT * (y - cv2.GaussianBlur(y, (0, 0), SHARP_SIGMA))
    ycc[..., 0] = np.clip(y, 0, 255)
    return cv2.cvtColor(ycc.astype(np.uint8), cv2.COLOR_YCrCb2BGR)

def main():
    cmd = sys.argv[1]
    if cmd == "still":
        cv2.imwrite(sys.argv[3], grade(cv2.imread(sys.argv[2])), [cv2.IMWRITE_JPEG_QUALITY, 95]); return
    src, dst = sys.argv[2], sys.argv[3]
    p = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "json", src], capture_output=True, text=True).stdout)["streams"][0]
    W, H = p["width"], p["height"]
    dec = subprocess.Popen(["ffmpeg", "-v", "error", "-i", src, "-vf", "scale=in_range=tv:out_range=pc,format=bgr24", "-f", "rawvideo", "-"], stdout=subprocess.PIPE)
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", "24", "-i", "-", "-i", src, "-map", "0:v", "-map", "1:a",
                            "-c:v", "libx264", "-preset", "slow", "-crf", "17", "-profile:v", "high", "-vf", "scale=in_range=pc:out_range=tv,format=yuv420p,setsar=1",
                            "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-c:a", "copy", "-movflags", "+faststart", dst], stdin=subprocess.PIPE)
    n = 0; fs = W * H * 3
    while True:
        buf = dec.stdout.read(fs)
        if len(buf) < fs: break
        enc.stdin.write(grade(np.frombuffer(buf, np.uint8).reshape(H, W, 3)).tobytes()); n += 1
    enc.stdin.close(); enc.wait(); dec.wait(); print("graded", n, "frames ->", dst)

if __name__ == "__main__":
    main()
