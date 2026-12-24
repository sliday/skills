#!/usr/bin/env python3
"""drybrush.py -- dry-brush oil-painting simulator for video frames (BERLOGA 3).

Every frame is repainted as layered bristle strokes on one fixed sheet of coarse linen:
  canvas   procedural plain weave (irregular threads, slubs, hand-made distortion), the same for the whole film
  palette  a limited set of pigments (k-means over the film + forced signature paints), mixed on a mixing palette
           with Kubelka-Munk pigment mixing; each stroke loads its nearest mix and carries unmixed streaks of its two pigments
  brushes  large -> medium -> small -> fine layers; strokes follow the edge flow (structure tensor); the large brush covers,
           the smaller ones paint only where the picture still differs from the frame (soft, error-driven gate)
  dry      each stroke runs out of paint along its length; bristles deposit on weave peaks, the ground shows in the valleys
  light    paint thickness + canvas relief -> height -> normals -> raking top-left light, oil sheen, valley occlusion
  time     strokes live on a fixed jittered grid; orientation is smoothed and the chosen mix is held (hysteresis) within a shot;
           all stroke state resets at cuts, so static shots stay still and moving ones repaint like hand-painted animation

usage:
  drybrush.py palette <frames_dir> <palette.json>
  drybrush.py frames  <frames_dir> <out_dir> <palette.json> F [F ...]          # single frames, no temporal state
  drybrush.py video   <frames_dir> <out_dir> <palette.json> <cuts.json> [--workers N] [--range F0 F1]
"""
import os, sys, json, math, time
import numpy as np, cv2
# numba's disk cache breaks when __main__ and the spawned __mp_main__ share it: one folder for each
os.environ["NUMBA_CACHE_DIR"] = os.path.join(os.environ.get("NUMBA_CACHE_DIR") or os.path.expanduser("~/.cache/drybrush-numba"), __name__.strip("_"))
from numba import njit

W, H = map(int, os.environ.get("DRYBRUSH_SIZE", "1920x1080").split("x"))  # frame size (9:16: DRYBRUSH_SIZE=1080x1920)
HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- colour
def srgb_to_lin(c):
    c = np.asarray(c, np.float32); return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4).astype(np.float32)
def lin_to_srgb(c):
    c = np.clip(c, 0, 1); return np.where(c <= 0.0031308, 12.92 * c, 1.055 * np.power(c, 1 / 2.4) - 0.055).astype(np.float32)
_M1 = np.array([[0.4122214708, 0.5363325363, 0.0514459929], [0.2119034982, 0.6806995451, 0.1073969566], [0.0883024619, 0.2817188376, 0.6299787005]], np.float32)
_M2 = np.array([[0.2104542553, 0.7936177850, -0.0040720468], [1.9779984951, -2.4285922050, 0.4505937099], [0.0259040371, 0.7827717662, -0.8086757660]], np.float32)
def lin_to_oklab(c): return np.cbrt(np.maximum(c @ _M1.T, 0)) @ _M2.T
def oklab_to_lin(l):
    lms = l @ np.linalg.inv(_M2).T; return np.clip((lms ** 3) @ np.linalg.inv(_M1).T, 0, 1)
def ks(R): R = np.clip(R, 1e-3, 1.0); return (1 - R) ** 2 / (2 * R)
def km_inv(K): return 1 + K - np.sqrt(K * K + 2 * K)
def km_mix(A, B, r): r = np.asarray(r, np.float32)[..., None]; return km_inv((1 - r) * ks(A) + r * ks(B)).astype(np.float32)

# forced signature paints (sRGB): titanium white, ivory black, ultramarine, cadmium scarlet, Naples/gold, glow green, burnt umber
SIGNATURE = [(0.94, 0.92, 0.86), (0.04, 0.04, 0.05), (0.10, 0.16, 0.48), (0.86, 0.14, 0.07), (0.92, 0.70, 0.30), (0.45, 0.95, 0.35), (0.30, 0.17, 0.09)]
RATIOS = (0.2, 0.4, 0.6, 0.8)

def build_palette(frames_dir, out, k=11, samples=80):
    fs = sorted(f for f in os.listdir(frames_dir) if f.endswith(".jpg")); pick = fs[:: max(1, len(fs) // samples)]
    px = []
    for f in pick:
        im = cv2.cvtColor(cv2.imread(os.path.join(frames_dir, f)), cv2.COLOR_BGR2RGB)
        px.append(cv2.resize(im, (160, 90), interpolation=cv2.INTER_AREA).reshape(-1, 3))
    lab = lin_to_oklab(srgb_to_lin(np.concatenate(px).astype(np.float32) / 255)).astype(np.float32)
    _, _, centers = cv2.kmeans(lab, k, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 60, 1e-4), 4, cv2.KMEANS_PP_CENTERS)
    pig = np.concatenate([oklab_to_lin(centers), srgb_to_lin(np.array(SIGNATURE, np.float32))])
    json.dump({"pigments_srgb": lin_to_srgb(pig).round(4).tolist(), "k": k, "ratios": RATIOS}, open(out, "w"), indent=1)
    print("palette:", len(pig), "pigments ->", out)

class Palette:
    def __init__(self, path):
        P = json.load(open(path)); self.pig = srgb_to_lin(np.array(P["pigments_srgb"], np.float32)); n = len(self.pig)
        A, B, R = [], [], []
        for i in range(n):
            A.append(i); B.append(i); R.append(0.0)
            for j in range(i + 1, n):
                for r in P.get("ratios", RATIOS): A.append(i); B.append(j); R.append(r)
        self.A, self.B, self.R = np.array(A), np.array(B), np.array(R, np.float32)
        self.lin = km_mix(self.pig[self.A], self.pig[self.B], self.R)
        self.ok = lin_to_oklab(self.lin).astype(np.float32)
        pok = lin_to_oklab(self.pig); self.pairdist = np.linalg.norm(pok[self.A] - pok[self.B], axis=1).astype(np.float32)
        from scipy.spatial import cKDTree
        self.tree = cKDTree(self.ok)

# ---------------------------------------------------------------- canvas
def make_canvas(seed=7, P=4.3):
    path = os.path.join(HERE, f"canvas_{W}x{H}_{seed}_{P}.npy")
    if os.path.exists(path): return np.load(path)
    rng = np.random.default_rng(seed); y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    def low(scale, amp):
        n = rng.standard_normal((H // scale + 3, W // scale + 3)).astype(np.float32); return cv2.resize(n, (W, H), interpolation=cv2.INTER_CUBIC)[:H, :W] * amp
    u = (x + low(80, 1.6)) / P; v = (y + low(80, 1.6)) / P                       # hand-stretched, not machine-perfect
    i = np.floor(u); j = np.floor(v); fu = u - i; fv = v - j
    tw = (1 + 0.22 * rng.standard_normal(int(W / P) + 64)).astype(np.float32)    # per-thread thickness
    tf = (1 + 0.22 * rng.standard_normal(int(H / P) + 64)).astype(np.float32)
    ii = (i.astype(np.int64) % len(tw)); jj = (j.astype(np.int64) % len(tf))
    pu = np.sin(np.pi * fu) ** 0.65; pv = np.sin(np.pi * fv) ** 0.65
    warp = pu * (0.6 + 0.4 * np.cos(np.pi * (v - 0.5 + i))) * tw[ii]           # plain weave: warp over, weft under, alternating
    weft = pv * (0.6 - 0.4 * np.cos(np.pi * (u - 0.5 + j))) * tf[jj]
    slub = 1 + low(9, 0.10) + low(3, 0.05)
    h = np.maximum(warp, weft) * slub + rng.standard_normal((H, W)).astype(np.float32) * 0.03
    lo, hi = np.percentile(h, [1, 99]); h = np.clip((h - lo) / (hi - lo), 0, 1).astype(np.float32)
    np.save(path, h); return h

# ---------------------------------------------------------------- brushes
LAYERS = [  # spacing, half-length, half-width, colour blur sigma, flow sigma, load, dryness, thickness, base fraction always painted, error gate (lo, hi)
    dict(sp=18, a=26, b=11.0, sig=6.0, fs=14, load=1.05, dry=0.30, th=0.55, base=1.00, gate=(0, 0), pick=0.3),
    dict(sp=10, a=15, b=6.0, sig=3.0, fs=8, load=0.95, dry=0.45, th=0.45, base=0.45, gate=(0.012, 0.035), pick=0.2),
    dict(sp=5.5, a=8.5, b=3.1, sig=1.5, fs=5, load=0.88, dry=0.50, th=0.35, base=0.35, gate=(0.012, 0.035), pick=0.15),
    dict(sp=3.2, a=4.6, b=1.7, sig=0.8, fs=3, load=0.9, dry=0.35, th=0.25, base=0.05, gate=(0.018, 0.045), pick=0.1),
    dict(kind="line", sp=2.6, a=5.0, b=0.9, sig=0.9, fs=2.5, load=1.15, dry=0.12, th=0.12, base=0.0, gate=(0, 0), pick=0.0),     # thin dark drawing
    dict(kind="accent", sp=3.6, a=3.4, b=1.5, sig=0.7, fs=3, load=1.05, dry=0.18, th=0.55, base=0.0, gate=(0, 0), pick=0.0),  # bright touches
]
EYE_DOT = srgb_to_lin(np.array([0.86, 1.0, 0.96], np.float32))   # light white-teal catchlight on the zombie eyes
GROUND = srgb_to_lin(np.array([0.36, 0.25, 0.15], np.float32))   # warm umber imprimatura
NB = 18                                                           # bristles per stroke
GLAZE, GLAZE_SIGMA = 0.8, 22
LIGHT = np.array([-0.52, -0.62, 0.59], np.float32); LIGHT /= np.linalg.norm(LIGHT)

class Grid:
    """Fixed stroke positions + draw order per layer (the same for the whole film)."""
    def __init__(self, li, L):
        rng = np.random.default_rng(1000 + li); sp = L["sp"]
        nx, ny = int(W / sp) + 3, int(H / sp) + 3
        gx, gy = np.meshgrid(np.arange(nx), np.arange(ny))
        cx = ((gx - 1 + rng.random(gx.shape)) * sp).ravel(); cy = ((gy - 1 + rng.random(gy.shape)) * sp).ravel()
        keep = (cx > -L["a"]) & (cx < W + L["a"]) & (cy > -L["a"]) & (cy < H + L["a"])
        cx, cy = cx[keep], cy[keep]; order = rng.permutation(len(cx))
        self.cx, self.cy = cx[order].astype(np.float32), cy[order].astype(np.float32)
        self.ix = np.clip(self.cx.astype(np.int32), 0, W - 1); self.iy = np.clip(self.cy.astype(np.int32), 0, H - 1)
        n = len(self.cx); self.n = n
        self.seed = rng.integers(0, 1 << 30, n).astype(np.int64)
        self.isbase = rng.random(n) < L["base"]
        self.len_j = (0.8 + 0.4 * rng.random(n)).astype(np.float32); self.wid_j = (0.85 + 0.3 * rng.random(n)).astype(np.float32)
        self.bend = (rng.random(n) - 0.5).astype(np.float32)
        nf = rng.standard_normal((H // 90 + 3, W // 90 + 3)).astype(np.float32)   # fallback flow where the image has no edges
        ang = cv2.resize(nf, (W, H), interpolation=cv2.INTER_CUBIC)[:H, :W] * 1.4 + 0.35
        self.fvx, self.fvy = np.cos(2 * ang)[self.iy, self.ix], np.sin(2 * ang)[self.iy, self.ix]

@njit(fastmath=True, cache=True)
def _ss(e0, e1, x):
    t = (x - e0) / (e1 - e0)
    t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
    return t * t * (3.0 - 2.0 * t)

@njit(fastmath=True, cache=True)
def raster(alb, ph, canvas, T, cx, cy, ca, sa, ah, bh, c0, c1, gate, load, dry, thick, seed, nb, kap, pick):
    Hh, Ww = canvas.shape; NT = T.shape[0] - 1
    for k in range(cx.shape[0]):
        g = gate[k]
        if g < 0.02: continue
        a = ah[k]; b = bh[k]; c = ca[k]; s = sa[k]; sd = seed[k]
        kb = abs(kap[k]) * a * a * 0.5
        ex = abs(a * c) + abs(b * s) + kb + 1.0; ey = abs(a * s) + abs(b * c) + kb + 1.0
        x0 = max(int(cx[k] - ex), 0); x1 = min(int(cx[k] + ex) + 1, Ww)
        y0 = max(int(cy[k] - ey), 0); y1 = min(int(cy[k] + ey) + 1, Hh)
        for y in range(y0, y1):
            dy = y + 0.5 - cy[k]
            for x in range(x0, x1):
                dx = x + 0.5 - cx[k]
                u = dx * c + dy * s; v = -dx * s + dy * c - 0.5 * kap[k] * (dx * c + dy * s) ** 2   # stroke bends along the flow
                sn = u / a
                if sn <= -1.0 or sn >= 1.0: continue
                hw = b * (0.5 + 0.5 * math.sqrt(1.0 - sn * sn))
                qn = v / hw; aq = abs(qn)
                if aq >= 1.0: continue
                edge = _ss(1.0, 0.78, aq) * _ss(1.0, 0.82, abs(sn))
                bp = (qn * 0.5 + 0.5) * nb; bi = int(bp); bf = bp - bi
                t0 = T[(sd + bi * 7919) & NT]; t1 = T[(sd + (bi + 1) * 7919) & NT]
                br = t0 + (t1 - t0) * bf                                   # bristle density across the stroke
                sp_ = (sn * 0.5 + 0.5) * 3.0; si = int(sp_); sf = sp_ - si
                s0 = T[(sd * 3 + bi * 131 + si * 977) & NT]; s1 = T[(sd * 3 + bi * 131 + (si + 1) * 977) & NT]
                st = 0.72 + 0.28 * (s0 + (s1 - s0) * sf)                   # each bristle's streak varies along the stroke
                ta = sn * 0.5 + 0.5
                pl = load[k] * (1.0 - dry[k] * ta ** 1.4) * (0.35 + 0.65 * br) * st   # the brush runs dry toward the end
                dep = pl + 0.55 * (canvas[y, x] - 0.5)                       # weave peaks catch paint first
                cov = _ss(0.30, 0.47, dep) * edge * g
                if cov <= 0.003: continue
                m = T[(sd * 5 + bi * 613) & NT]                              # unmixed pigment streak per bristle
                vv = 0.96 + 0.08 * T[(sd * 11 + bi * 37) & NT]
                pu = pick[k] * ta ** 1.5                                       # the brush picks up the wet paint it drags through
                for ch in range(3):
                    col = (c0[k, ch] + (c1[k, ch] - c0[k, ch]) * m) * vv
                    col = col + (alb[y, x, ch] - col) * pu
                    alb[y, x, ch] = alb[y, x, ch] * (1.0 - cov) + col * cov
                rid = _ss(0.5, 0.9, aq) * (1.0 - _ss(0.9, 1.0, aq)) * 0.6       # paint pushed to the stroke's sides
                th = thick[k] * (pl * (0.6 + 0.4 * br) + rid)
                ph[y, x] = ph[y, x] * (1.0 - 0.45 * cov) + th * cov

def struct_flow(lum, sigma):
    gx = cv2.Sobel(lum, cv2.CV_32F, 1, 0, ksize=3); gy = cv2.Sobel(lum, cv2.CV_32F, 0, 1, ksize=3)
    k = (0, 0)
    Jxx = cv2.GaussianBlur(gx * gx, k, sigma); Jyy = cv2.GaussianBlur(gy * gy, k, sigma); Jxy = cv2.GaussianBlur(gx * gy, k, sigma)
    tr = Jxx + Jyy + 1e-6
    return -(Jxx - Jyy) / tr, -2 * Jxy / tr                                     # doubled-angle tangent, length = coherence

class Painter:
    def __init__(self, palette_path, ema=0.5, hyst=0.02, sheen=True):
        self.pal = Palette(palette_path); self.canvas = make_canvas(); self.grids = [Grid(i, L) for i, L in enumerate(LAYERS)]
        self.T = np.random.default_rng(99).random(1 << 16).astype(np.float32); self.ema, self.hyst = ema, hyst
        self.reset()
    def reset(self):
        self.vprev = [None] * len(LAYERS); self.mixprev = [None] * len(LAYERS)
    def paint(self, rgb8):
        src = srgb_to_lin(rgb8.astype(np.float32) / 255)
        alb = np.empty((H, W, 3), np.float32); alb[:] = GROUND * (0.8 + 0.4 * self.canvas[..., None])
        ph = np.zeros((H, W), np.float32)
        glazed = False; fine = None
        for li, L in enumerate(LAYERS):
            G = self.grids[li]
            blur = cv2.GaussianBlur(src, (0, 0), L["sig"]); lab = lin_to_oklab(blur[G.iy, G.ix])
            lum = cv2.GaussianBlur(np.cbrt(src @ _M1.T)[..., 0], (0, 0), max(1.0, L["sig"] * 0.7))
            struct_flow_full = struct_flow(lum, L["fs"]); vx, vy = struct_flow_full[0][G.iy, G.ix], struct_flow_full[1][G.iy, G.ix]
            coh = np.sqrt(vx * vx + vy * vy)
            vx = vx + (1 - coh) * 0.6 * G.fvx; vy = vy + (1 - coh) * 0.6 * G.fvy
            if self.vprev[li] is not None:
                px_, py_ = self.vprev[li]; vx = self.ema * px_ + (1 - self.ema) * vx; vy = self.ema * py_ + (1 - self.ema) * vy
            self.vprev[li] = (vx, vy)
            ang = 0.5 * np.arctan2(vy, vx) + G.bend * 0.25
            fx_, fy_ = struct_flow_full                                          # flow angle a little ahead/behind along the stroke
            reach = 0.7 * L["a"]
            def _ang_at(sign):
                xs = np.clip((G.cx + sign * reach * np.cos(ang)).astype(np.int32), 0, W - 1); ys = np.clip((G.cy + sign * reach * np.sin(ang)).astype(np.int32), 0, H - 1)
                return 0.5 * np.arctan2(fy_[ys, xs], fx_[ys, xs])
            dth = (_ang_at(1) - _ang_at(-1) + np.pi / 2) % np.pi - np.pi / 2
            kap = np.clip(dth / (2 * reach), -0.6 / L["a"], 0.6 / L["a"]).astype(np.float32) * np.clip(coh, 0, 1).astype(np.float32)
            # palette: nearest mix, held while still close enough (no colour flicker)
            dk, ik = self.pal.tree.query(lab, k=10)                         # painters mix neighbouring paints: penalise far pigment pairs
            cost = dk + 0.04 * self.pal.pairdist[ik]
            pick = np.argmin(cost, axis=1); idx = ik[np.arange(len(ik)), pick]; d = cost[np.arange(len(ik)), pick]
            if self.mixprev[li] is not None:
                prev = self.mixprev[li]; dp = np.linalg.norm(lab - self.pal.ok[prev], axis=1) + 0.04 * self.pal.pairdist[prev]
                idx = np.where(dp < d + self.hyst, prev, idx)
            self.mixprev[li] = idx
            A, B, R = self.pal.A[idx], self.pal.B[idx], self.pal.R[idx]
            cm = self.pal.lin[idx]
            c0 = km_mix(self.pal.pig[A], self.pal.pig[B], np.clip(R - 0.15, 0, 1)); c1 = km_mix(self.pal.pig[A], self.pal.pig[B], np.clip(R + 0.15, 0, 1))
            okm = self.pal.ok[idx]                                            # cap the streak contrast: unmixed, not speckled
            for c in (c0, c1):
                dd = np.linalg.norm(lin_to_oklab(c) - okm, axis=1, keepdims=True); f = np.minimum(1, 0.03 / np.maximum(dd, 1e-6)); c[:] = cm + (c - cm) * f
            kind = L.get("kind", "paint")
            if kind != "paint" and not glazed:
                alb = self.glaze(src, alb); glazed = True
            if kind == "line":                                                # dark drawing on the dark side of strong edges (DoG)
                if fine is None: fine = self.fine_maps(src)
                gate = (fine["line"][G.iy, G.ix] * 0.9).astype(np.float32)
                c0 = (blur[G.iy, G.ix] * 0.13).astype(np.float32); c1 = c0 * 0.8
            elif kind == "accent":                                            # bright, saturated touches where the frame sparkles
                if fine is None: fine = self.fine_maps(src)
                gate = (fine["accent"][G.iy, G.ix] * 0.95).astype(np.float32)
                t = lab.copy(); t[:, 0] = np.minimum(t[:, 0] + 0.03, 0.98); t[:, 1:] *= 1.22
                c0 = oklab_to_lin(t).astype(np.float32); c1 = c0 * 1.04
            elif L["gate"][1] > 0:                                            # refine only where the painting still differs
                cur = lin_to_oklab(cv2.GaussianBlur(alb, (0, 0), L["sig"])[G.iy, G.ix])
                err = np.linalg.norm(cur - lab, axis=1)
                gate = np.maximum(_ssv(L["gate"][0], L["gate"][1], err), np.where(G.isbase, 1.0, 0.0)).astype(np.float32)
            else:
                gate = np.ones(G.n, np.float32)
            a = (L["a"] * G.len_j * (0.55 + 0.45 * np.clip(coh, 0, 1))).astype(np.float32)   # dabs where flat, strokes along edges
            b = (L["b"] * G.wid_j).astype(np.float32)
            n = G.n
            raster(alb, ph, self.canvas, self.T, G.cx, G.cy, np.cos(ang).astype(np.float32), np.sin(ang).astype(np.float32), a, b,
                   np.ascontiguousarray(c0), np.ascontiguousarray(c1), gate, np.full(n, L["load"], np.float32), np.full(n, L["dry"], np.float32),
                   np.full(n, L["th"], np.float32), G.seed, NB, kap, np.full(n, L.get("pick", 0.25), np.float32))
        if not glazed: alb = self.glaze(src, alb)
        self.eye_dots(src, alb, ph)
        return self.shade(alb, ph)
    def glaze(self, src, alb):                                                # a thin glaze evens tone and colour to the frame
        g = cv2.GaussianBlur(src, (0, 0), GLAZE_SIGMA) + 1e-4; ga = cv2.GaussianBlur(alb, (0, 0), GLAZE_SIGMA) + 1e-4
        return (alb * np.clip(g / ga, 0.6, 1.8) ** GLAZE).astype(np.float32)
    def fine_maps(self, src):
        ok = lin_to_oklab(cv2.GaussianBlur(src, (0, 0), 0.7)); Lf = ok[..., 0]
        g1 = cv2.GaussianBlur(Lf, (0, 0), 1.0); g2 = cv2.GaussianBlur(Lf, (0, 0), 1.7)
        dog = g1 - g2
        gm = np.hypot(cv2.Sobel(g1, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(g1, cv2.CV_32F, 0, 1, ksize=3)) / 8
        line = np.clip(-(dog + 0.006) * 45, 0, 1) * _ssv(0.012, 0.035, gm)
        line = cv2.GaussianBlur(line.astype(np.float32), (0, 0), 0.7)
        okm = lin_to_oklab(cv2.GaussianBlur(src, (0, 0), 5.0))
        Cf = np.hypot(ok[..., 1], ok[..., 2]); Cm = np.hypot(okm[..., 1], okm[..., 2])
        acc = np.maximum(_ssv(0.05, 0.13, Lf - okm[..., 0]), _ssv(0.03, 0.08, Cf - Cm) * _ssv(0.10, 0.17, Cf))
        return {"line": line.astype(np.float32), "accent": cv2.GaussianBlur(acc.astype(np.float32), (0, 0), 0.6), "ok": ok}
    def eye_dots(self, src, alb, ph):
        ok = lin_to_oklab(cv2.GaussianBlur(src, (0, 0), 0.7)); halo = lin_to_oklab(cv2.GaussianBlur(src, (0, 0), 4.0))[..., 1]
        core = ((ok[..., 0] > 0.80) & (ok[..., 1] < -0.012) & (ok[..., 2] > 0.0) & (ok[..., 2] < 0.14) & (halo < -0.012)).astype(np.uint8)
        n, _, st, cen = cv2.connectedComponentsWithStats(core, 8)
        for i in range(1, n):
            area = st[i][4]
            if not (3 <= area <= 500): continue
            r = math.sqrt(area / math.pi); cx, cy = cen[i][0] - 0.3 * r, cen[i][1] - 0.35 * r; rd = max(1.4, 0.42 * r)
            x0, x1 = int(max(cx - rd - 2, 0)), int(min(cx + rd + 3, W)); y0, y1 = int(max(cy - rd - 2, 0)), int(min(cy + rd + 3, H))
            yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32); d = np.hypot(xx + 0.5 - cx, yy + 0.5 - cy)
            a = _ssv(rd, rd * 0.55, d)[..., None]
            alb[y0:y1, x0:x1] = alb[y0:y1, x0:x1] * (1 - a) + EYE_DOT * a
            ph[y0:y1, x0:x1] += a[..., 0] * 0.55                               # a raised drop of paint catches the light
    def shade(self, alb, ph):
        Z = self.canvas * 0.9 * np.exp(-ph * 1.6) + ph * 1.4                    # thick paint buries the weave
        gx = cv2.Sobel(Z, cv2.CV_32F, 1, 0, ksize=3) / 8; gy = cv2.Sobel(Z, cv2.CV_32F, 0, 1, ksize=3) / 8
        s = 2.2; nx, ny, nz = -gx * s, -gy * s, np.ones_like(Z); ln = np.sqrt(nx * nx + ny * ny + 1); nx /= ln; ny /= ln; nz /= ln
        ndl = nx * LIGHT[0] + ny * LIGHT[1] + nz * LIGHT[2]
        diff = 1 + 0.55 * (ndl / LIGHT[2] - 1)
        ao = 1 - 0.35 * np.clip(cv2.GaussianBlur(Z, (0, 0), 1.6) - Z, 0, 1)
        hv = LIGHT + np.array([0, 0, 1], np.float32); hv /= np.linalg.norm(hv)
        spec = 0.10 * np.clip(nx * hv[0] + ny * hv[1] + nz * hv[2], 0, 1) ** 36 * np.clip(ph * 3, 0, 1)
        out = alb * (diff * ao)[..., None] + spec[..., None] * np.array([1.0, 0.96, 0.88], np.float32)
        return (lin_to_srgb(out) * 255 + 0.5).astype(np.uint8)

def _ssv(e0, e1, x): t = np.clip((x - e0) / (e1 - e0), 0, 1); return t * t * (3 - 2 * t)

# ---------------------------------------------------------------- drivers
def _read(frames_dir, f): return cv2.cvtColor(cv2.imread(os.path.join(frames_dir, f"{f:05d}.jpg")), cv2.COLOR_BGR2RGB)
def _write(out_dir, f, rgb): cv2.imwrite(os.path.join(out_dir, f"{f:05d}.jpg.tmp.jpg"), cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 93]); os.replace(os.path.join(out_dir, f"{f:05d}.jpg.tmp.jpg"), os.path.join(out_dir, f"{f:05d}.jpg"))

_P = None
def _init(palette):
    global _P
    cv2.setNumThreads(1); _P = Painter(palette)
def _segment(job):
    frames_dir, out_dir, f0, f1 = job; _P.reset(); t = time.time()
    for f in range(f0, f1 + 1): _write(out_dir, f, _P.paint(_read(frames_dir, f)))
    return f0, f1, time.time() - t

def main():
    cmd = sys.argv[1]
    if cmd == "palette": build_palette(sys.argv[2], sys.argv[3]); return
    frames_dir, out_dir, palette = sys.argv[2], sys.argv[3], sys.argv[4]; os.makedirs(out_dir, exist_ok=True)
    if cmd == "frames":
        P = Painter(palette)
        for f in map(int, sys.argv[5:]):
            P.reset(); t = time.time(); _write(out_dir, f, P.paint(_read(frames_dir, f))); print(f, f"{time.time() - t:.2f}s", flush=True)
        return
    if cmd == "video":
        cuts = json.load(open(sys.argv[5])); args = sys.argv[6:]
        workers = int(args[args.index("--workers") + 1]) if "--workers" in args else max(1, os.cpu_count() - 2)
        n = len([x for x in os.listdir(frames_dir) if x.endswith(".jpg")])
        r0, r1 = (int(args[args.index("--range") + 1]), int(args[args.index("--range") + 2])) if "--range" in args else (0, n - 1)
        b = sorted(set([0] + [c for c in cuts if 0 < c < n] + [n]))
        jobs = [(frames_dir, out_dir, max(a, r0), min(c - 1, r1)) for a, c in zip(b, b[1:]) if c - 1 >= r0 and a <= r1]
        jobs.sort(key=lambda j: -(j[3] - j[2]))
        import multiprocessing as mp
        t = time.time(); done = 0
        with mp.get_context("spawn").Pool(workers, initializer=_init, initargs=(palette,)) as pool:
            for f0, f1, dt in pool.imap_unordered(_segment, jobs):
                done += f1 - f0 + 1; print(f"segment {f0}-{f1} {dt:.0f}s | {done} frames, {time.time() - t:.0f}s elapsed", flush=True)
        return

if __name__ == "__main__":
    main()
