#!/usr/bin/env python3
"""drybrush_v5.py -- dry-brush oil-painting simulator for video frames (BERLOGA 3), v5.

Every frame is repainted as layered bristle strokes on one fixed, hand-made ground:
  ground   fine linen (3.1 px) under a coat of gesso: pebbly orange-peel bumps, faint crossing brush marks, pinholes,
           grit and about 700 incised sgraffito scratches; a tooth map (where a dry brush catches) and a relief map
           (raking light), the same for the whole film (cached as ground_v5_<W>x<H>_11.npy)
  palette  a limited set of pigments (k-means over the film + forced signature paints), mixed on a mixing palette
           with Kubelka-Munk pigment mixing; each stroke loads its nearest mix and carries unmixed streaks of its two pigments
  wash     the broad colours go down first as a thin toned wash over the umber imprimatura (no orange flecks in night skies)
  brushes  large -> medium -> small -> fine layers; strokes follow the edge flow (structure tensor); the large brush lays a wet,
           blended base (long soft strokes, melted together, lights laid in darker); the smaller ones paint only where the
           picture still differs from the frame (soft, error-driven gate)
  scumble  a smaller-brush stroke that lightens what is under it turns into a dry, broken scumble that only reaches the
           tooth (the Rozh white over teal); strokes that darken or match stay wet and smooth. Saturated colours
           (Khokhloma red-gold) and light sources never scumble; there the paint stays wet and flat
  detail   a detail mask (local contrast) marks faces, eyes, mouths, hat stars, ornament: the fine brush paints there at
           full strength with smaller strokes, small careful dabs follow the true colour (pupils, teeth, mouth lines),
           and the tooth and relief are calmed so faces carry no dark pits
  drawing  thin dark lines on the dark side of strong edges, placed pixel-exact by the line map (weaker on saturated
           ornament and next to light sources), plus bright accent touches and white-teal eye dots
  glaze    a thin glaze evens tone and colour to the frame; warm light sources in the night get a soft glazed halo
  light    paint thickness + ground relief -> height -> normals -> raking top-left light, oil sheen, valley occlusion;
           wet paint levels the ground, scratches stay incised
  time     strokes live on a fixed jittered grid; every stroke keeps its own flow and mix (with a validity flag) within a
           shot; all stroke state resets at cuts (and before every frame in 'frames' mode)

usage:
  drybrush_v5.py palette <frames_dir> <palette.json>
  drybrush_v5.py frames  <frames_dir> <out_dir> <palette.json> F [F ...]          # single frames, no temporal state
  drybrush_v5.py video   <frames_dir> <out_dir> <palette.json> <cuts.json> [--workers N] [--range F0 F1]
"""
import os, sys, json, math, time
import numpy as np, cv2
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
def gblur(img, s):                                                   # wide Gaussian on a 2x/4x area-downsampled copy (same look, a fraction of the cost)
    if s < 3.5: return cv2.GaussianBlur(img, (0, 0), s)
    f = 4 if s >= 10 else 2; h, w = img.shape[:2]
    sm = cv2.resize(img, (w // f, h // f), interpolation=cv2.INTER_AREA)
    sm = cv2.GaussianBlur(sm, (0, 0), math.sqrt(max(s * s - 0.25 * f * f, 0.25)) / f)
    return cv2.resize(sm, (w, h), interpolation=cv2.INTER_LINEAR)
def _ssv(e0, e1, x): t = np.clip((x - e0) / (e1 - e0), 0, 1); return t * t * (3 - 2 * t)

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

# ---------------------------------------------------------------- ground
def _save(path, a):                                                   # atomic: parallel workers never read a half-written cache
    tmp = f"{path}.{os.getpid()}.tmp.npy"; np.save(tmp, a); os.replace(tmp, path)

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
    _save(path, h); return h

def _oriented(noise, theta, sa, sc, nb=12):
    """Noise smeared along a direction field theta (mod pi): anisotropic Gaussian per angle bin, blended between bins."""
    r = int(math.ceil(3 * sa)); yy, xx = np.mgrid[-r:r + 1, -r:r + 1].astype(np.float32)
    out = np.zeros_like(noise); wsum = np.zeros_like(noise)
    for k in range(nb):
        a = k * np.pi / nb; u = xx * math.cos(a) + yy * math.sin(a); v = -xx * math.sin(a) + yy * math.cos(a)
        ker = np.exp(-0.5 * (u * u / (sa * sa) + v * v / (sc * sc))); ker /= np.sqrt((ker * ker).sum())
        d = np.abs((theta - a + np.pi / 2) % np.pi - np.pi / 2); w = np.clip(1 - d / (np.pi / nb), 0, 1)
        out += w * cv2.filter2D(noise, -1, ker.astype(np.float32), borderType=cv2.BORDER_REFLECT); wsum += w * w
    return out / np.sqrt(np.maximum(wsum, 1e-6))

def ground_components(seed=11):
    """The gesso ground's ingredients (same recipe and seed as the 'gesso' variant), each normalised to zero mean, unit std."""
    rng = np.random.default_rng(seed)
    def low(scale, amp=1.0):
        n = rng.standard_normal((H // scale + 3, W // scale + 3)).astype(np.float32); return cv2.resize(n, (W, H), interpolation=cv2.INTER_CUBIC)[:H, :W] * amp
    def wn(): return rng.standard_normal((H, W)).astype(np.float32)
    def nrm(a): return ((a - a.mean()) / (a.std() + 1e-6)).astype(np.float32)
    weave = nrm(make_canvas(seed=7, P=3.1))                                         # fine linen, mostly buried under gesso
    th1 = 0.12 + 0.55 * low(320); th2 = np.pi / 2 + 0.25 + 0.55 * low(320)           # two crossing gesso coats
    top = _ssv(-0.35, 0.35, low(260))                                                # which coat lies on top
    def coat(sa, sc):
        a = _oriented(wn(), th1, sa, sc); b = _oriented(wn(), th2, sa, sc)
        return nrm(a * (1 - top) + b * top)
    ridges = coat(34, 2.6)                                                           # broad brush ridges of the gesso
    grooves = coat(16, 0.85)                                                         # bristle tracks inside each swath
    def peb(sa, sc, hp):                                                             # pebbly orange-peel bumps along the marks
        bp = coat(sa, sc); return nrm(bp - cv2.GaussianBlur(bp, (0, 0), hp))
    bp = 0.75 * peb(2.1, 1.4, 4.0) + 0.55 * peb(4.2, 2.6, 8.0) * (0.6 + 0.4 * _ssv(-1, 1, low(90)))
    bumps = nrm(np.maximum(nrm(bp) + 0.35, 0) ** 0.8)
    pits = np.zeros((H, W), np.float32); m = rng.random((H, W)) < 1.0 / 260
    pits[m] = (0.5 + rng.random(int(m.sum()))).astype(np.float32); pits = cv2.GaussianBlur(pits, (0, 0), 1.1); pits /= pits.max() / 2.0
    scr = np.zeros((H, W), np.float32)                                               # sgraffito: thin incised scratches
    for _ in range(700):
        x0, y0 = rng.random() * W, rng.random() * H; a = rng.random() * np.pi; L = 12 + 70 * rng.random() ** 2; bend = (rng.random() - 0.5) * 0.04
        pts = []
        for t in np.linspace(0, L, 8):
            aa = a + bend * t; pts.append((x0 + t * math.cos(aa), y0 + t * math.sin(aa)))
        cv2.polylines(scr, [np.round(np.array(pts) * 16).astype(np.int32)], False, float(0.4 + 0.6 * rng.random()), 1, cv2.LINE_AA, 4)
    scr = cv2.GaussianBlur(scr, (0, 0), 0.6); scr /= max(scr.max(), 1e-6)
    grit = nrm(cv2.GaussianBlur(wn(), (0, 0), 0.6)); undul = nrm(low(150))
    return dict(weave=weave, ridges=ridges, grooves=grooves, bumps=bumps, pits=pits, scr=scr.astype(np.float32), grit=grit, undul=undul)

# tooth: pebbly gesso + fine linen, only a whisper of the directional brush marks (no hatching in dark skies)
TOOTH_MIX = dict(bumps=0.50, weave=0.34, grooves=0.12, ridges=0.04, grit=0.10, undul=0.08, pits=-0.30)
RELIEF_MIX = dict(bumps=0.34, weave=0.40, ridges=0.12, grooves=0.10, grit=0.12, pits=-0.45)
def make_ground(seed=11):
    """(tooth, relief, scratches), HxW float32: tooth and relief in [0, 1] around 0.5, scratches in [0, 1]."""
    path = os.path.join(HERE, f"ground_v5_{W}x{H}_{seed}.npy")
    if os.path.exists(path): g = np.load(path); return g[0], g[1], g[2]
    c = ground_components(seed)
    def unit(mix):
        a = sum(w * c[k] for k, w in mix.items())
        lo, hi = np.percentile(a, [0.5, 99.5]); return np.clip((a - lo) / (hi - lo), 0, 1).astype(np.float32)
    g = np.stack([unit(TOOTH_MIX), unit(RELIEF_MIX), c["scr"]]).astype(np.float32)
    _save(path, g); return g[0], g[1], g[2]

# ---------------------------------------------------------------- brushes
LAYERS = [  # spacing, half-length, half-width, colour blur sigma, flow sigma, load, dryness, thickness, base fraction always painted, error gate (lo, hi)
    # wet = wetness of strokes that darken/match what is under them; *_s = the same stroke as a dry scumble when it lightens (scum = how much)
    dict(sp=18, a=34, b=14.0, sig=6.0, fs=14, load=1.15, dry=0.06, th=0.22, base=1.00, gate=(0, 0), pick=0.15, wet=1.0, scum=0.0, lean=0.70, tint=0.45, merge=0.5, merge_r=4.5),   # lean: lights laid in darker, left for the scumble
    dict(sp=10, a=20, b=7.5, sig=3.0, fs=8, load=1.05, dry=0.10, th=0.20, base=0.20, gate=(0.015, 0.04), pick=0.3, wet=0.85, scum=1.0, tint=0.3, load_s=0.72, dry_s=0.62, th_s=0.50, tooth_s=0.50),
    dict(sp=5.5, a=10, b=3.4, sig=1.5, fs=5, load=0.98, dry=0.15, th=0.18, base=0.12, gate=(0.014, 0.04), pick=0.2, wet=0.65, scum=0.6, load_s=0.84, dry_s=0.55, th_s=0.42, tooth_s=0.30),
    dict(sp=3.2, a=4.6, b=1.7, sig=0.8, fs=3, load=0.92, dry=0.25, th=0.15, base=0.05, gate=(0.018, 0.045), pick=0.1, wet=0.35, scum=0.3, load_s=0.88, dry_s=0.40, th_s=0.30, tooth_s=0.20, dboost=1.0, shrink=0.4),
    dict(kind="line", sp=2.6, a=5.0, b=1.4, sig=0.9, fs=2.5, load=1.25, dry=0.08, th=0.12, base=0.0, gate=(0, 0), pick=0.0),     # thin dark drawing
    dict(kind="accent", sp=3.6, a=3.4, b=1.5, sig=0.7, fs=3, load=1.05, dry=0.18, th=0.55, base=0.0, gate=(0, 0), pick=0.0),  # bright touches
    dict(kind="detail", sp=2.2, a=3.0, b=1.15, sig=0.5, fs=2.5, load=1.0, dry=0.15, th=0.2, base=0.0, gate=(0, 0), pick=0.05, wet=0.4, seed=1006),  # careful small dabs on faces/eyes
]
ORDER = (0, 1, 2, 3, 6, 4, 5)                                     # paint order: brushes, detail dabs, drawing, accents (grid seeds stay 1000 + index)
EYE_DOT = srgb_to_lin(np.array([0.86, 1.0, 0.96], np.float32))   # light white-teal catchlight on the zombie eyes
GROUND = srgb_to_lin(np.array([0.36, 0.25, 0.15], np.float32))   # warm umber imprimatura
NB = 18                                                           # bristles per stroke
GLAZE, GLAZE_SIGMA, GLAZE_CLIP = 0.95, 22, (0.45, 1.8)
WASH = 0.8                                                        # toned ground: the broad colours go on as a thin wash before the strokes
HALO = 0.18                                                       # soft glazed glow around the frame's warm light sources
LIGHT = np.array([-0.52, -0.62, 0.59], np.float32); LIGHT /= np.linalg.norm(LIGHT)
RELIEF = 1.1                                                      # ground relief under the raking light
SCR_GROOVE, SCR_TOOTH = 0.30, 0.35                                # sgraffito: incised depth, and how much paint skips the scratch
DETAIL_LO, DETAIL_HI = 0.035, 0.09                                # local-contrast ramp of the detail mask
DET_TOOTH, DET_RELIEF = 0.5, 0.3                                  # faces/eyes: tooth and relief reduction (x detail mask)
WARM_C, WARM_TOOTH, WARM_RELIEF, WARM_WET, WARM_LINE = (0.10, 0.17), 0.4, 0.35, 0.5, 0.6   # saturated warm ornament (Khokhloma): flat, wet, few outlines
NEUTRAL_C = (0.08, 0.14)                                          # scumble only with low/mid-chroma paint (clouds, smoke, walls, rye), never red-gold
SCUM_DET = 0.6                                                    # ... and less of it on faces/eyes (x detail mask)
DETAIL_REAL, DETAIL_PIX = 0.5, 0.8                                # detail dabs: mix pulled to the true colour, and per pixel (x detail mask)
LINE_T, LINE_GAIN, LINE_GM, INK = 0.006, 45, (0.012, 0.035), 0.11   # drawing: DoG threshold, gain, edge-strength ramp, ink darkness

class Grid:
    """Fixed stroke positions + draw order per layer (the same for the whole film)."""
    def __init__(self, li, L):
        rng = np.random.default_rng(L.get("seed", 1000 + li)); sp = L["sp"]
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
def raster(alb, ph, wf, canvas, T, cx, cy, ca, sa, ah, bh, c0, c1, gate, load, dry, thick, wet, toothk, seed, nb, kap, pick, pm, usepm, pc, pcw, usepc):
    Hh, Ww = canvas.shape; NT = T.shape[0] - 1                        # pm: optional per-pixel coverage mask (usepm=1); pc/pcw: per-pixel true colour pull (usepc=1)
    for k in range(cx.shape[0]):
        g = gate[k]
        if g < 0.02: continue
        a = ah[k]; b = bh[k]; c = ca[k]; s = sa[k]; sd = seed[k]
        w = wet[k]                                                         # wet paint: feathered edges, even bristles, flows into the tooth
        ein = 0.78 - 0.36 * w; elen = 0.82 - 0.40 * w
        bc = 0.65 * (1.0 - 0.75 * w); sc = 0.28 * (1.0 - 0.7 * w); mc = 1.0 - 0.7 * w
        tooth = toothk[k]; clo = 0.30 - 0.08 * w; rc = 0.6 * (1.0 - 0.85 * w)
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
                edge = _ss(1.0, ein, aq) * _ss(1.0, elen, abs(sn))
                bp = (qn * 0.5 + 0.5) * nb; bi = int(bp); bf = bp - bi
                t0 = T[(sd + bi * 7919) & NT]; t1 = T[(sd + (bi + 1) * 7919) & NT]
                br = t0 + (t1 - t0) * bf                                   # bristle density across the stroke
                sp_ = (sn * 0.5 + 0.5) * 3.0; si = int(sp_); sf = sp_ - si
                s0 = T[(sd * 3 + bi * 131 + si * 977) & NT]; s1 = T[(sd * 3 + bi * 131 + (si + 1) * 977) & NT]
                st = 1.0 - sc * (1.0 - (s0 + (s1 - s0) * sf))              # each bristle's streak varies along the stroke
                ta = sn * 0.5 + 0.5
                pl = load[k] * (1.0 - dry[k] * ta ** 1.4) * (1.0 - bc * (1.0 - br)) * st   # the brush runs dry toward the end
                dep = pl + tooth * (canvas[y, x] - 0.5)                      # the tooth's peaks catch paint first
                cov = _ss(clo, 0.47, dep) * edge * g
                if usepm == 1: cov *= pm[y, x]
                if cov <= 0.003: continue
                m = 0.5 + (T[(sd * 5 + bi * 613) & NT] - 0.5) * mc           # unmixed pigment streak per bristle
                vv = 0.96 + 0.08 * T[(sd * 11 + bi * 37) & NT]
                pu = pick[k] * ta ** 1.5                                       # the brush picks up the wet paint it drags through
                for ch in range(3):
                    col = (c0[k, ch] + (c1[k, ch] - c0[k, ch]) * m) * vv
                    if usepc == 1: col = col + (pc[y, x, ch] - col) * pcw[k]
                    col = col + (alb[y, x, ch] - col) * pu
                    alb[y, x, ch] = alb[y, x, ch] * (1.0 - cov) + col * cov
                rid = _ss(0.5, 0.9, aq) * (1.0 - _ss(0.9, 1.0, aq)) * rc        # paint pushed to the stroke's sides
                th = thick[k] * (pl * (0.6 + 0.4 * br) + rid)
                ph[y, x] = ph[y, x] * (1.0 - 0.45 * cov) + th * cov
                wf[y, x] += (1.0 - wf[y, x]) * cov * w                        # wet paint levels the tooth's valleys

def struct_flow(lum, sigma):
    gx = cv2.Sobel(lum, cv2.CV_32F, 1, 0, ksize=3); gy = cv2.Sobel(lum, cv2.CV_32F, 0, 1, ksize=3)
    J = gblur(np.dstack([gx * gx, gy * gy, gx * gy]), sigma); Jxx, Jyy, Jxy = J[..., 0], J[..., 1], J[..., 2]
    tr = Jxx + Jyy + 1e-6
    return -(Jxx - Jyy) / tr, -2 * Jxy / tr                                     # doubled-angle tangent, length = coherence

def _maxpool4(a):
    h, w = a.shape[0] // 4, a.shape[1] // 4; a = a[:h * 4, :w * 4]
    return a.reshape(h, 4, w, 4, *a.shape[2:]).max(axis=(1, 3))

class Painter:
    def __init__(self, palette_path, ema=0.5, hyst=0.02, sheen=True):
        self.pal = Palette(palette_path); self.tooth, self.relief, self.scr = make_ground()
        self.grids = [Grid(i, L) for i, L in enumerate(LAYERS)]
        self.T = np.random.default_rng(99).random(1 << 16).astype(np.float32); self.ema, self.hyst = ema, hyst
        self.reset()
    def reset(self):
        self.state = [None] * len(LAYERS)                                    # per layer: flow, mix and validity of every grid stroke
    def paint(self, rgb8):
        src = srgb_to_lin(rgb8.astype(np.float32) / 255)
        fine = self.fine_maps(src); D, warm, lm = fine["detail"], fine["warm"], fine["light"]
        calm = 1 - DET_TOOTH * D - WARM_TOOTH * warm                          # faces and ornament: the paint fills the tooth
        cdep = np.ascontiguousarray(0.5 + (self.tooth - 0.5) * calm - SCR_TOOTH * self.scr * (1 - D), np.float32)
        alb = (GROUND * (0.76 + 0.48 * self.tooth[..., None])).astype(np.float32)   # imprimatura pools in the pits
        if WASH > 0: alb += (gblur(src, 12) * (0.85 + 0.3 * self.tooth[..., None]) - alb) * WASH   # thin toned wash of the broad colours
        ph = np.zeros((H, W), np.float32); wf = np.zeros((H, W), np.float32)
        glazed = False; nopm = np.ones((1, 1), np.float32); nopc = np.zeros((1, 1, 3), np.float32)
        lms0 = np.cbrt(np.maximum(src @ _M1[0], 0)).astype(np.float32)
        for li in ORDER:
            L = LAYERS[li]; G = self.grids[li]; kind = L.get("kind", "paint")
            if kind != "paint" and not glazed:
                alb = self.glaze(src, alb); glazed = True
            if kind == "paint": sel = np.arange(G.n)
            else:                                                             # sparse layers: only strokes that will touch the canvas
                sel = np.nonzero(fine[{"line": "line_g", "accent": "accent", "detail": "detail"}[kind]][G.iy, G.ix] > 0.02)[0]
            st = self.state[li]
            new = dict(vx=np.zeros(G.n, np.float32), vy=np.zeros(G.n, np.float32), mix=np.zeros(G.n, np.int64), valid=np.zeros(G.n, bool))
            self.state[li] = new
            if len(sel) == 0: continue
            ix, iy, cx, cy = G.ix[sel], G.iy[sel], G.cx[sel], G.cy[sel]; n = len(sel)
            Dk, Wk = D[iy, ix], warm[iy, ix]
            blur = gblur(src, L["sig"]); bk = blur[iy, ix]; lab = lin_to_oklab(bk); lab_t = lab
            lum = gblur(lms0, max(1.0, L["sig"] * 0.7))
            sfl = struct_flow(lum, L["fs"]); vx, vy = sfl[0][iy, ix], sfl[1][iy, ix]
            coh = np.sqrt(vx * vx + vy * vy)
            vx = vx + (1 - coh) * 0.6 * G.fvx[sel]; vy = vy + (1 - coh) * 0.6 * G.fvy[sel]
            pv = st["valid"][sel] if st is not None else np.zeros(n, bool)
            if pv.any():
                vx = np.where(pv, self.ema * st["vx"][sel] + (1 - self.ema) * vx, vx); vy = np.where(pv, self.ema * st["vy"][sel] + (1 - self.ema) * vy, vy)
            new["vx"][sel], new["vy"][sel], new["valid"][sel] = vx, vy, True
            ang = 0.5 * np.arctan2(vy, vx) + G.bend[sel] * 0.25
            fx_, fy_ = sfl                                                      # flow angle a little ahead/behind along the stroke
            reach = 0.7 * L["a"]
            def _ang_at(sign):
                xs = np.clip((cx + sign * reach * np.cos(ang)).astype(np.int32), 0, W - 1); ys = np.clip((cy + sign * reach * np.sin(ang)).astype(np.int32), 0, H - 1)
                return 0.5 * np.arctan2(fy_[ys, xs], fx_[ys, xs])
            dth = (_ang_at(1) - _ang_at(-1) + np.pi / 2) % np.pi - np.pi / 2
            kap = np.clip(dth / (2 * reach), -0.6 / L["a"], 0.6 / L["a"]).astype(np.float32) * np.clip(coh, 0, 1).astype(np.float32)
            if kind in ("paint", "detail"):
                # palette: nearest mix, held while still close enough (no colour flicker)
                if L.get("lean", 0) > 0:                                     # fat over lean: broad lights go in darker, the scumble lifts them
                    wide = lin_to_oklab(gblur(src, 24)[iy, ix])[:, 0]
                    lab = lab.copy(); lab[:, 0] -= L["lean"] * np.maximum(lab[:, 0] - wide, 0)
                dk, ik = self.pal.tree.query(lab, k=10)                     # painters mix neighbouring paints: penalise far pigment pairs
                cost = dk + 0.04 * self.pal.pairdist[ik]
                pick = np.argmin(cost, axis=1); idx = ik[np.arange(n), pick]; d = cost[np.arange(n), pick]
                if pv.any():
                    prev = st["mix"][sel]; dp = np.linalg.norm(lab - self.pal.ok[prev], axis=1) + 0.04 * self.pal.pairdist[prev]
                    idx = np.where(pv & (dp < d + self.hyst), prev, idx)
                new["mix"][sel] = idx
                A, B, R = self.pal.A[idx], self.pal.B[idx], self.pal.R[idx]
                cm = self.pal.lin[idx]
                c0 = km_mix(self.pal.pig[A], self.pal.pig[B], np.clip(R - 0.15, 0, 1)); c1 = km_mix(self.pal.pig[A], self.pal.pig[B], np.clip(R + 0.15, 0, 1))
                okm = self.pal.ok[idx]                                        # cap the streak contrast: unmixed, not speckled
                for c in (c0, c1):
                    dd = np.linalg.norm(lin_to_oklab(c) - okm, axis=1, keepdims=True); f = np.minimum(1, 0.03 / np.maximum(dd, 1e-6)); c[:] = cm + (c - cm) * f
            pm, usepm, pc, pcw, usepc = nopm, 0, nopc, np.zeros(n, np.float32), 0
            cur = None
            if kind == "detail":                                              # the painter slows down on faces/eyes: small dabs, truer colour
                gate = Dk.astype(np.float32); pm, usepm = D, 1
                pc, pcw, usepc = blur, (DETAIL_PIX * Dk).astype(np.float32), 1    # inside the dab each bristle follows the true colour
                c0 = c0 + (bk - c0) * DETAIL_REAL; c1 = c1 + (bk - c1) * DETAIL_REAL
            elif kind == "line":                                              # dark drawing on the dark side of strong edges (DoG)
                gate = fine["line_g"][iy, ix].astype(np.float32); pm, usepm = fine["line"], 1   # the line map places it pixel-exact
                c0 = (bk * INK).astype(np.float32); c1 = c0 * 0.8
            elif kind == "accent":                                            # bright, saturated touches where the frame sparkles
                gate = (fine["accent"][iy, ix] * 0.95).astype(np.float32)
                t = lab.copy(); t[:, 0] = np.minimum(t[:, 0] + 0.03, 0.98); t[:, 1:] *= 1.22
                c0 = oklab_to_lin(t).astype(np.float32); c1 = c0 * 1.04
            elif L["gate"][1] > 0:                                            # refine only where the painting still differs
                cur = lin_to_oklab(gblur(alb, L["sig"])[iy, ix])
                err = np.linalg.norm(cur - lab_t, axis=1)
                gate = np.maximum(np.maximum(_ssv(L["gate"][0], L["gate"][1], err), np.where(G.isbase[sel], 1.0, 0.0)), L.get("dboost", 0.0) * Dk).astype(np.float32)
            else:
                gate = np.ones(n, np.float32)
            if kind == "paint":                                               # wet where the stroke darkens or matches, dry scumble where it lightens
                if L.get("scum", 0) > 0:                                      # lighter than the under-paint seen past the tooth (sigma >= 3)
                    under = cur[:, 0] if L["sig"] >= 3 else lin_to_oklab(gblur(alb, 3.0)[iy, ix])[:, 0]
                    neutral = 1 - _ssv(NEUTRAL_C[0], NEUTRAL_C[1], np.hypot(lab_t[:, 1], lab_t[:, 2]))
                    s = (_ssv(0.006, 0.04, lab_t[:, 0] - under) * L["scum"] * neutral * (1 - lm[iy, ix]) * (1 - SCUM_DET * Dk)).astype(np.float32)
                else: s = np.zeros(n, np.float32)
                wet = L["wet"] * (1 - s); wet = (wet + (1 - wet) * WARM_WET * Wk).astype(np.float32)   # saturated ornament stays wet and flat
                tooth = (0.55 * (1 - 0.7 * wet) + L.get("tooth_s", 0) * s).astype(np.float32)   # a dry scumble only reaches the tooth's peaks
                lerp = lambda k: (L[k] + (L.get(k + "_s", L[k]) - L[k]) * s).astype(np.float32)
                load, dry, th = lerp("load"), lerp("dry"), lerp("th")
                if L.get("dboost", 0) > 0: dry = (dry * (1 - 0.5 * L["dboost"] * Dk)).astype(np.float32)   # full, careful strokes on detail
                if L.get("tint", 0) > 0:                                      # a touch of a third paint pulls the wet mix toward the wanted colour (no hue flips)
                    tgt = oklab_to_lin(lab).astype(np.float32); t = (L["tint"] * wet)[:, None]
                    c0 = c0 + (tgt - c0) * t; c1 = c1 + (tgt - c1) * t
            else:
                wet = np.full(n, L.get("wet", 0.0), np.float32); tooth = (0.55 * (1 - 0.7 * wet)).astype(np.float32)
                load, dry, th = np.full(n, L["load"], np.float32), np.full(n, L["dry"], np.float32), np.full(n, L["th"], np.float32)
            lo = 0.55 + 0.33 * wet                                            # dry: dabs where flat; wet: long soft strokes everywhere
            sz = 1.0 - L.get("shrink", 0.0) * Dk                              # smaller, careful strokes on faces and ornament
            a = (L["a"] * G.len_j[sel] * (lo + (1 - lo) * np.clip(coh, 0, 1)) * sz).astype(np.float32)
            b = (L["b"] * G.wid_j[sel] * (1.0 + 0.5 * (sz - 1.0))).astype(np.float32)
            raster(alb, ph, wf, cdep, self.T, cx, cy, np.cos(ang).astype(np.float32), np.sin(ang).astype(np.float32), a, b,
                   np.ascontiguousarray(c0, np.float32), np.ascontiguousarray(c1, np.float32), np.ascontiguousarray(gate, np.float32), load, dry, th, wet, tooth,
                   G.seed[sel], NB, np.ascontiguousarray(kap, np.float32), np.full(n, L.get("pick", 0.25), np.float32), pm, usepm, pc, pcw, usepc)
            if L.get("merge", 0) > 0:                                        # wet-into-wet: neighbouring strokes melt together
                alb += (gblur(alb, L["merge_r"]) - alb) * L["merge"]
        if not glazed: alb = self.glaze(src, alb)
        if HALO > 0: alb = self.halo(src, alb, fine)
        self.eye_dots(src, alb, ph, fine)
        return self.shade(alb, ph, wf, fine)
    def glaze(self, src, alb):                                                # a thin glaze evens tone and colour to the frame
        g = gblur(src, GLAZE_SIGMA) + 1e-4; ga = gblur(alb, GLAZE_SIGMA) + 1e-4
        return (alb * np.clip(g / ga, *GLAZE_CLIP) ** GLAZE).astype(np.float32)
    def halo(self, src, alb, fine):                                           # warm lights in the night bloom into a soft, thin glow (screened over the paint)
        em = src * fine["light"][..., None]
        h = (gblur(em, 12) * 0.45 + gblur(em, 36) * 0.55) * (1 - 0.6 * fine["detail"])[..., None]
        return (1 - (1 - alb) * (1 - np.clip(HALO * 2.2 * h, 0, 0.6))).astype(np.float32)
    def fine_maps(self, src):
        ok = lin_to_oklab(cv2.GaussianBlur(src, (0, 0), 0.7)).astype(np.float32); Lf = ok[..., 0]
        g1 = cv2.GaussianBlur(Lf, (0, 0), 1.0); g2 = cv2.GaussianBlur(Lf, (0, 0), 1.7)
        dog = g1 - g2
        gm = np.hypot(cv2.Sobel(g1, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(g1, cv2.CV_32F, 0, 1, ksize=3)) / 8
        m = cv2.GaussianBlur(Lf, (0, 0), 3.0)
        detail = _ssv(DETAIL_LO, DETAIL_HI, np.sqrt(np.maximum(cv2.GaussianBlur(Lf * Lf, (0, 0), 3.0) - m * m, 0))).astype(np.float32)   # faces, eyes, ornament
        C = np.hypot(ok[..., 1], ok[..., 2]); okb = cv2.GaussianBlur(ok, (0, 0), 2.0)
        warm = (_ssv(WARM_C[0], WARM_C[1], np.hypot(okb[..., 1], okb[..., 2])) * _ssv(0.02, 0.06, 0.5 * (okb[..., 1] + okb[..., 2]))).astype(np.float32)
        light = self.light_map(src, ok)
        line = np.clip(-(dog + LINE_T) * LINE_GAIN, 0, 1) * _ssv(LINE_GM[0], LINE_GM[1], gm)
        glow = _ssv(0.62, 0.78, Lf) * _ssv(0.05, 0.10, ok[..., 2]) * _ssv(-0.03, 0.0, ok[..., 1])   # bright warm paint: moon, sparks, lamps (not green eyes)
        glow = np.maximum(cv2.GaussianBlur(cv2.dilate(glow.astype(np.float32), np.ones((7, 7), np.uint8)), (0, 0), 1.0), np.clip(cv2.GaussianBlur(light, (0, 0), 4.0) * 3, 0, 1))
        line = line * (1 - WARM_LINE * warm) * (1 - 0.85 * glow)                 # no outlines on Khokhloma or around lights
        line = cv2.GaussianBlur(line.astype(np.float32), (0, 0), 0.6)
        okm = lin_to_oklab(gblur(src, 5.0))
        Cm = np.hypot(okm[..., 1], okm[..., 2])
        acc = np.maximum(_ssv(0.05, 0.13, Lf - okm[..., 0]), _ssv(0.03, 0.08, C - Cm) * _ssv(0.10, 0.17, C))
        return {"line": line.astype(np.float32), "line_g": cv2.dilate(line.astype(np.float32), np.ones((5, 5), np.uint8)),
                "accent": cv2.GaussianBlur(acc.astype(np.float32), (0, 0), 0.6), "ok": ok, "detail": detail, "warm": warm, "light": light}
    def light_map(self, src, ok):
        """Continuous mask of warm light sources in the night (moon, lamps, windows, fires), never the green zombie eyes or cream muzzles."""
        h, w = H // 4, W // 4
        Ls = lin_to_oklab(cv2.resize(src, (w, h), interpolation=cv2.INTER_AREA))[..., 0]
        Lx = _maxpool4(ok[..., 0]); okx = lin_to_oklab(_maxpool4(src))            # max-pool keeps thin crescents and small windows
        nogreen = 1 - _ssv(0.03, 0.07, cv2.dilate(-okx[..., 1], np.ones((5, 5), np.uint8)))
        warm = np.maximum(_ssv(0.06, 0.10, okx[..., 2]), _ssv(0.88, 0.95, Lx)) * nogreen
        bg = cv2.GaussianBlur(Ls, (0, 0), 15); night = _ssv(0.40, 0.28, cv2.GaussianBlur(Ls, (0, 0), 30))
        lm = (_ssv(0.64, 0.80, Lx) * _ssv(0.25, 0.45, Lx - bg) * night * warm).astype(np.float32)
        lm = cv2.GaussianBlur(lm, (0, 0), 0.8)
        return cv2.resize(lm, (W, H), interpolation=cv2.INTER_LINEAR)
    def eye_dots(self, src, alb, ph, fine):
        ok = fine["ok"]; halo = lin_to_oklab(gblur(src, 4.0))[..., 1]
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
    def shade(self, alb, ph, wf, fine):
        D, warm = fine["detail"], fine["warm"]
        rel = (self.relief - 0.5) * (RELIEF * (1 - DET_RELIEF * D - WARM_RELIEF * warm))   # faces and ornament: calmer ground
        Z = rel * np.exp(-ph * 1.6) * (1 - 0.65 * wf) - SCR_GROOVE * self.scr * (1 - D) + ph * 1.4   # thick paint buries the ground, wet paint levels it; scratches stay cut
        gx = cv2.Sobel(Z, cv2.CV_32F, 1, 0, ksize=3) / 8; gy = cv2.Sobel(Z, cv2.CV_32F, 0, 1, ksize=3) / 8
        s = 2.2; nx, ny, nz = -gx * s, -gy * s, np.ones_like(Z); ln = np.sqrt(nx * nx + ny * ny + 1); nx /= ln; ny /= ln; nz /= ln
        ndl = nx * LIGHT[0] + ny * LIGHT[1] + nz * LIGHT[2]
        diff = 1 + 0.55 * (ndl / LIGHT[2] - 1)
        ao = 1 - 0.35 * np.clip(cv2.GaussianBlur(Z, (0, 0), 1.6) - Z, 0, 1)
        hv = LIGHT + np.array([0, 0, 1], np.float32); hv /= np.linalg.norm(hv)
        spec = 0.10 * np.clip(nx * hv[0] + ny * hv[1] + nz * hv[2], 0, 1) ** 36 * np.clip(ph * 3, 0, 1)
        out = alb * (diff * ao)[..., None] + spec[..., None] * np.array([1.0, 0.96, 0.88], np.float32)
        return (lin_to_srgb(out) * 255 + 0.5).astype(np.uint8)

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
