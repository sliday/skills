#!/usr/bin/env python3
"""audio_peaks.py song.mp3 out.json -- measured hit map of the whole song for cutting.
- loud_db: short-term loudness (400 ms RMS, K-ish weighted by a high-pass) every 50 ms
- hits: percussive transients = peaks of spectral flux (log-magnitude) in two bands, kick 40-150 Hz and snare/guitar 1.5-8 kHz,
  each with time, strength (z-score over the song) and the loudness at that moment. Peaks are 0.12 s apart at least."""
import sys, json, subprocess, numpy as np
src, out = sys.argv[1], sys.argv[2]; sr = 22050
dec = subprocess.run(["ffmpeg", "-v", "error", "-i", src, "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"], capture_output=True)
x = np.frombuffer(dec.stdout, np.float32)
if dec.returncode or not len(x): sys.exit(f"audio_peaks: ffmpeg gave no usable audio from {src}: {dec.stderr.decode(errors='replace').strip()[-300:]}")
hop, n = 256, 2048
F = np.lib.stride_tricks.sliding_window_view(np.pad(x, (n // 2, n // 2)), n)[::hop] * np.hanning(n)
S = np.log1p(np.abs(np.fft.rfft(F, axis=1)) * 10); fr = np.fft.rfftfreq(n, 1 / sr); t = np.arange(len(S)) * hop / sr
def flux(lo, hi):
    b = S[:, (fr >= lo) & (fr < hi)]; d = np.maximum(0, np.diff(b, axis=0, prepend=b[:1])).sum(1)
    return (d - np.median(d)) / (d.std() + 1e-9)
kick, high = flux(40, 150), flux(1500, 8000); onset = 0.5 * kick + 0.5 * high
w = int(0.4 * sr / hop); xp = np.pad(x, (0, max(0, len(t) * hop - len(x))))[:len(t) * hop]; rms = np.sqrt(np.convolve((xp.reshape(-1, hop) ** 2).mean(1), np.ones(w) / w, "same")); loud = 20 * np.log10(rms + 1e-9)
gap = int(0.12 * sr / hop); hits = []
for i in range(gap, len(onset) - gap):
    if onset[i] == onset[i - gap:i + gap + 1].max() and onset[i] > 1.5:
        hits.append({"t": round(float(t[i]), 3), "z": round(float(onset[i]), 2), "kick": round(float(kick[i]), 2), "high": round(float(high[i]), 2), "loud_db": round(float(loud[i]), 1)})
step = int(0.05 * sr / hop)
json.dump({"loud_db": [[round(float(t[i]), 2), round(float(loud[i]), 1)] for i in range(0, len(t), step)], "hits": hits}, open(out, "w"))
print(len(hits), "hits; strongest:", sorted(hits, key=lambda h: -h["z"])[:12])
