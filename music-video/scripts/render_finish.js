// BERLOGA: deterministic finishing renderer. NO TEXT. Only painterly effects:
// canvas weave, grain, gentle breathing camera, flashes synced to lightning and flame peaks in the plates, ember/ash drift, retimes.
// node render/render.js [--from s] [--to s] [--only b01,b02] [--workers N] [--out dir] [--force] [--every n] [--flash-rebuild]
import { createCanvas, loadImage } from '@napi-rs/canvas';
import { Worker, isMainThread, parentPort, workerData } from 'worker_threads';
import { readFileSync, writeFileSync, renameSync, existsSync, mkdirSync, readdirSync } from 'fs';
import { cpus } from 'os';
import { fileURLToPath } from 'url';

const W = 1920, H = 1080, FPS = 24;
const ROOT = fileURLToPath(new URL('..', import.meta.url));
const SHOTS = JSON.parse(readFileSync(ROOT + 'docs/shots.json'));
const DUR = SHOTS.at(-1).t1, NF = Math.ceil(DUR * FPS);

const hash = (i) => { const x = Math.sin(i * 127.1 + 311.7) * 43758.5453; return x - Math.floor(x); };
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const smooth = (a, b, x) => { const t = clamp((x - a) / (b - a)); return t * t * (3 - 2 * t); };
function lcg(seed) { let s = (seed >>> 0) || 1; return () => (s = (s * 1664525 + 1013904223) >>> 0) / 4294967296; }

// per-shot finishing: ember = khokhloma ember drift, ash = falling ash/sleet,
// bolt = white flash on each lightning (luma spike) in the plate, flame = red/yellow flash on each flame peak (warm spike) in the plate
const FX = {
  b14: { ember: .5 }, b22: { ember: 1 }, b23: { ember: .8 }, b24: { ember: .7 }, b25: { ember: .8 }, b26: { ember: .8 },
  b27: { ember: 1, bolt: 1 }, b28: { ember: .6 }, b29: { ember: 1, bolt: .6 }, b31: { bolt: 1 }, b32: { ash: .6 }, b33: { ash: .5 },
  b34: { ember: .6 }, b35: { ash: .5 }, b39: { ash: .8, winter: true }, b40: { ash: 1, winter: true },
};
const RETIME = {};                                  // filled after plate QA (e.g. { b21: 0.95 }); keep it within 0.9-1.1

// flashes from events, never from beats: a beat-times-hash strobe every 0.458 s read as cuts (34 segments against 40 planned).
// Main thread scans the plates of bolt/flame shots once -> docs/flash_events.json {sid: {n, events: [{t, c}]}} in plate seconds.
const FLASH_FILE = ROOT + 'docs/flash_events.json', FLASH_GAP = 0.5, FLASH_LEN = 0.35;
const EVENTS = existsSync(FLASH_FILE) ? JSON.parse(readFileSync(FLASH_FILE)) : {};
async function scanFlashes(rebuild) {
  const out = rebuild ? {} : { ...EVENTS }, c = createCanvas(96, 54), g = c.getContext('2d');
  for (const s of SHOTS) {
    const fx = FX[s.id] ?? {}, n = count(s.id); if (!(fx.bolt || fx.flame) || !n || out[s.id]?.n === n) continue;
    const L = [], R = [], G = [];
    for (let i = 1; i <= n; i++) {
      g.drawImage(await loadImage(`${ROOT}frames/${s.id}/${String(i).padStart(4, '0')}.jpg`), 0, 0, 96, 54);
      const d = g.getImageData(0, 0, 96, 54).data; let l = 0, w = 0, r = 0, gg = 0;
      for (let p = 0; p < d.length; p += 4) { l += (d[p] + d[p + 1] + d[p + 2]) / 3; const x = Math.max(0, d[p] - d[p + 2]); w += x; r += d[p] * x; gg += d[p + 1] * x; }
      L.push(l / 5184); R.push(w / 5184); G.push(w ? gg / Math.max(1, r) : 0);
    }
    const spikes = (x, floor) => {          // local maxima well above the running median (+-0.5 s), at most one per FLASH_GAP
      const med = x.map((_, i) => { const w = x.slice(Math.max(0, i - 12), i + 13).sort((a, b) => a - b); return w[w.length >> 1]; });
      const dev = x.map((v, i) => v - med[i]), mad = [...dev].map(Math.abs).sort((a, b) => a - b)[dev.length >> 1], thr = Math.max(floor, 4 * mad);
      const hits = []; let last = -1e9;
      dev.forEach((v, i) => { if (v > thr && v >= (dev[i - 1] ?? -1e9) && v >= (dev[i + 1] ?? -1e9) && (i - last) / FPS >= FLASH_GAP) { hits.push(i); last = i; } });
      return hits;
    };
    const ev = [];
    if (fx.bolt) for (const i of spikes(L, 10)) ev.push({ t: i / FPS, c: [230, 235, 255], k: fx.bolt });
    if (fx.flame) for (const i of spikes(R, 6)) ev.push({ t: i / FPS, c: G[i] > 0.7 ? [255, 205, 70] : [255, 70, 40], k: fx.flame });
    out[s.id] = { n, events: ev.sort((a, b) => a.t - b.t) };
    console.log(`flash events ${s.id}: ` + ev.map(e => `${e.t.toFixed(2)}s${e.c[2] > 200 ? 'W' : e.c[1] > 150 ? 'Y' : 'R'}`).join(' '));
  }
  writeFileSync(FLASH_FILE, JSON.stringify(out));
}
function flashAt(sid, pt) {                     // strongest event within FLASH_LEN before plate time pt
  let best = { a: 0, c: [230, 235, 255] };
  for (const e of EVENTS[sid]?.events ?? []) { const dt = pt - e.t; if (dt >= 0 && dt < FLASH_LEN) { const a = e.k * 0.45 * Math.exp(-dt * 12); if (a > best.a) best = { a, c: e.c }; } }
  return best;
}

const nFrames = {};
const count = (sid) => nFrames[sid] ??= (existsSync(`${ROOT}frames/${sid}`) ? readdirSync(`${ROOT}frames/${sid}`).filter(f => f.endsWith('.jpg')).length : 0);
async function plate(sid, pt) { const n = count(sid); if (!n) return null; const i = clamp(Math.floor(pt * FPS) + 1, 1, n); return loadImage(`${ROOT}frames/${sid}/${String(i).padStart(4, '0')}.jpg`); }
const shotAt = (t) => SHOTS.find(s => t >= s.t0 && t < s.t1) || SHOTS.at(-1);

let WEAVE = null, GRAIN = null, VIG = null;
function textures() {
  if (WEAVE) return;
  WEAVE = new Float32Array(W * H); VIG = new Float32Array(W * H);
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {       // coarse woven canvas: two sine threads + irregularity
    const i = y * W + x, n = hash(Math.floor(x / 3) * 31 + Math.floor(y / 3) * 7);
    WEAVE[i] = 1 - 0.045 * (0.5 + 0.5 * Math.sin(x * 1.9)) * (0.5 + 0.5 * Math.sin(y * 1.9 + Math.sin(x * .05))) - 0.02 * n;
    const dx = (x / W - .5) * 1.1, dy = (y / H - .5) * 1.3; VIG[i] = 1 - 0.28 * smooth(0.35, 0.95, Math.sqrt(dx * dx + dy * dy));
  }
  GRAIN = []; for (let k = 0; k < 6; k++) { const r = lcg(31 + k), a = new Float32Array(W * H); for (let i = 0; i < a.length; i++) a[i] = (r() - 0.5) * 7; GRAIN.push(a); }
}
function finish(d, t, flash, cold, tint = [230, 235, 255]) {
  textures(); const g = GRAIN[Math.floor(t * 12) % 6];
  for (let i = 0, p = 0; i < W * H; i++, p += 4) {
    const m = WEAVE[i] * VIG[i];
    let r = d[p] * m + g[i], gg = d[p + 1] * m + g[i], b = d[p + 2] * m + g[i];
    if (flash > 0) { const l = (r + gg + b) / 3; r += (tint[0] - l * 0.2) * flash; gg += (tint[1] - l * 0.2) * flash; b += (tint[2] - l * 0.2) * flash; }
    if (cold) { const l = (r + gg + b) / 3; r = l + (r - l) * 0.8 - 4; b = l + (b - l) * 0.8 + 6; }
    d[p] = r; d[p + 1] = gg; d[p + 2] = b;
  }
}
function particles(g, t, s, fx) {
  const r = lcg(s.id.charCodeAt(1) * 97 + s.id.charCodeAt(2));
  if (fx.ember) for (let i = 0; i < 70 * fx.ember; i++) {   // khokhloma embers: small red/gold dabs rising and curling
    const x0 = r() * W, sp = 40 + r() * 90, ph = r() * 20, life = 3 + r() * 3, age = ((t + ph) % life) / life;
    const x = x0 + Math.sin((t + ph) * 1.3) * 30, y = H - age * (H * 0.9) - (r() * 60);
    g.globalAlpha = Math.sin(age * Math.PI) * 0.8; g.fillStyle = r() < 0.5 ? '#E23A1C' : '#E8B23A';
    g.beginPath(); g.ellipse(x, y, 3 + r() * 4, 2 + r() * 3, (t + ph) % 6, 0, 7); g.fill();
  }
  if (fx.ash) for (let i = 0; i < 160 * fx.ash; i++) {       // ash in autumn, dirty sleet in winter
    const x0 = r() * W, sp = 50 + r() * 80, ph = r() * 30;
    const y = ((t + ph) * sp) % (H + 40) - 20, x = x0 + Math.sin((t + ph) * 0.8) * 25;
    g.globalAlpha = 0.35 + r() * 0.35; g.fillStyle = fx.winter ? '#CFCBC2' : '#3A3430';
    g.beginPath(); g.arc(x, y, 1.5 + r() * 2.5, 0, 7); g.fill();
  }
  g.globalAlpha = 1;
}

let CAN = null;
async function renderFrame(f) {
  CAN ??= createCanvas(W, H); const g = CAN.getContext('2d');
  const t = f / FPS, s = shotAt(t), lt = t - s.t0, fx = FX[s.id] ?? {};
  const pt = lt * (RETIME[s.id] ?? 1), im = await plate(s.id, pt);
  g.fillStyle = '#0b1020'; g.fillRect(0, 0, W, H);
  if (im) { // painted-canvas "breathing": a very slow 1-2% drift, like looking at a canvas on a wall
    const k = 1.02 + 0.01 * Math.sin(t * 0.21), dx = Math.sin(t * 0.13 + s.t0) * 10, dy = Math.cos(t * 0.11) * 6;
    g.drawImage(im, (W - W * k) / 2 + dx, (H - H * k) / 2 + dy, W * k, H * k);
  }
  const fl = flashAt(s.id, pt);
  const id = g.getImageData(0, 0, W, H); finish(id.data, t, fl.a, !!fx.winter, fl.c); g.putImageData(id, 0, 0);
  particles(g, t, s, fx);
  if (t < 1.2) { g.fillStyle = `rgba(0,0,0,${1 - smooth(0, 1.2, t)})`; g.fillRect(0, 0, W, H); }
  if (t > DUR - 2.5) { g.fillStyle = `rgba(0,0,0,${smooth(DUR - 2.5, DUR - 0.2, t)})`; g.fillRect(0, 0, W, H); }
  return CAN.toBuffer('image/jpeg', 92);
}

function args() { const a = process.argv.slice(2), o = {}; for (let i = 0; i < a.length; i++) if (a[i].startsWith('--')) { const k = a[i].slice(2); o[k] = a[i + 1] && !a[i + 1].startsWith('--') ? a[++i] : true; } return o; }
if (isMainThread) {
  const o = args(), out = ROOT + (o.out ?? 'render/frames'); mkdirSync(out, { recursive: true });
  const bare = SHOTS.filter(s => !count(s.id)).map(s => s.id); if (bare.length) console.warn(`WARN no plate frames for ${bare.join(' ')}: these shots render dark; run extract.sh`);
  await scanFlashes(!!o['flash-rebuild']);
  let list = []; const from = Math.floor((+o.from || 0) * FPS), to = Math.min(NF, Math.ceil((o.to ? +o.to : DUR) * FPS));
  for (let f = from; f < to; f++) list.push(f);
  if (o.only) { const ids = o.only.split(','); list = list.filter(f => ids.includes(shotAt(f / FPS).id)); }
  if (o.every) list = list.filter((_, i) => i % +o.every === 0);
  if (!o.force) list = list.filter(f => !existsSync(`${out}/${String(f).padStart(5, '0')}.jpg`));
  const N = Math.min(+o.workers || Math.max(1, cpus().length - 2), list.length || 1); let done = 0, pending = N; const t0 = Date.now();
  console.log(`rendering ${list.length} frames with ${N} workers -> ${out}`);
  for (let k = 0; k < N; k++) {
    const w = new Worker(fileURLToPath(import.meta.url), { workerData: { frames: list.filter((_, i) => i % N === k), out } });
    w.on('message', () => { done++; }); w.on('error', e => { console.error('worker error', e); process.exitCode = 1; });
    w.on('exit', () => { if (--pending === 0) console.log(`done ${done} frames in ${((Date.now() - t0) / 1000).toFixed(0)}s`); });
  }
} else {
  const { frames, out } = workerData;
  for (const f of frames) { const buf = await renderFrame(f), p = `${out}/${String(f).padStart(5, '0')}.jpg`; writeFileSync(p + '.tmp', buf); renameSync(p + '.tmp', p); parentPort.postMessage(f); }
}
