// node render/vertical.js <frames_dir> <out_dir> -- 9:16 pan-and-scan of the finished 16:9 frames, driven by docs/vertical_plan.json
// (tools/vertical_plan.py in ../berloga3_parent_handoff: a vision model finds the subject span at each segment's first and last frame).
// The window centre moves x0 -> x1 over the segment with smoothstep easing; pan speed is capped at MAXV of the frame width per second,
// centred on the planned move, so short wide shots drift instead of whipping across.
import { createCanvas, loadImage } from '@napi-rs/canvas';
import { Worker, isMainThread, workerData, parentPort } from 'worker_threads';
import { readFileSync, writeFileSync, renameSync, mkdirSync, readdirSync } from 'fs';
import { fileURLToPath } from 'url';
import { cpus } from 'os';
const ROOT = fileURLToPath(new URL('..', import.meta.url)), FPS = 24, SW = 1920, SH = 1080, OW = 1080, OH = 1920, CW = Math.round(SH * 9 / 16), MAXV = 0.22;
const PLAN = JSON.parse(readFileSync(ROOT + 'docs/vertical_plan.json'));
const smooth = (x) => { const t = Math.min(1, Math.max(0, x)); return t * t * (3 - 2 * t); };
function windowX(f) {
  const s = PLAN.segments.find(g => f >= g.f0 && f <= g.f1) || PLAN.segments.at(-1);
  const dur = (s.f1 - s.f0 + 1) / FPS, mid = (s.x0 + s.x1) / 2, half = Math.min(Math.abs(s.x1 - s.x0), MAXV * dur) / 2 * Math.sign(s.x1 - s.x0);
  const k = smooth((f - s.f0) / Math.max(1, s.f1 - s.f0)), x = (mid - half) + 2 * half * k;
  return Math.min(SW - CW, Math.max(0, Math.round(x * SW - CW / 2)));
}
async function frame(src, f) {
  const im = await loadImage(`${src}/${String(f).padStart(5, '0')}.jpg`);
  const c = createCanvas(OW, OH), g = c.getContext('2d'); g.imageSmoothingQuality = 'high';
  g.drawImage(im, windowX(f), 0, CW, SH, 0, 0, OW, OH); return c.toBuffer('image/jpeg', 92);
}
if (isMainThread) {
  const [src, out] = process.argv.slice(2); mkdirSync(out, { recursive: true });
  const n = readdirSync(src).filter(x => x.endsWith('.jpg')).length, list = [...Array(n).keys()], N = Math.max(1, cpus().length - 2); let left = N;
  for (let k = 0; k < N; k++) new Worker(fileURLToPath(import.meta.url), { workerData: { frames: list.filter((_, i) => i % N === k), src, out } }).on('exit', () => { if (--left === 0) console.log('done', n); });
} else {
  for (const f of workerData.frames) { const p = `${workerData.out}/${String(f).padStart(5, '0')}.jpg`; writeFileSync(p + '.tmp', await frame(workerData.src, f)); renameSync(p + '.tmp', p); }
}
