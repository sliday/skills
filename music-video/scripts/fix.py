#!/usr/bin/env python3
"""fix.py <image> "<fix instruction>" ["<extra keep list>"] -- surgical repair with gpt-image-2.5-flare (won the c23 A/B vs sunburst, Qwen-Edit-2511, FLUX Kontext Max).
Keeps the original as <image>.bak.jpg (a later fix writes .bak2, .bak3), writes the repaired JPEG in place and a before/after strip as <image>.diff.jpg.
The style comes from bibles/STYLE.txt. The keep-list is built from the frame's caption (<image>.caption.txt from caption.py) plus the
bible's costume marks (bibles/costume_marks.txt, one per line, or the costume words in the cast table of bibles/bible.md), plus your list.
Flare drops whatever the keep-list leaves out (a Maxim gun, a hat star): compare the costume marks on the .diff.jpg before you accept."""
import sys, json, subprocess, shutil, os, pathlib, re
img, fix = sys.argv[1], sys.argv[2]; keep = sys.argv[3] if len(sys.argv) > 3 else ""
base = os.path.splitext(img)[0]
STYLE = open("bibles/STYLE.txt").read().strip() if os.path.exists("bibles/STYLE.txt") else "the exact painting style of this image"
COSTUME = re.compile(r"\b(hats?|ushankas?|stars?|bandoliers?|shawls?|scarf|scarves|pendants?|fringe|caps?|belts?|badges?|medals?|straps?|bows?)\b", re.I)
def marks():
    if os.path.exists("bibles/costume_marks.txt"): return [l.strip() for l in open("bibles/costume_marks.txt") if l.strip()]
    out = []
    for line in open("bibles/bible.md") if os.path.exists("bibles/bible.md") else []:
        cells = [c.strip() for c in line.split("|")[1:-1]]
        if len(cells) < 3 or "retired" in line.lower() or set(cells[0]) <= set("-: "): continue
        bits = [b.strip(" .*") for b in re.split(r"[,.;]", cells[-1]) if COSTUME.search(b)]
        out += [f"{cells[1]}: {b}" for b in bits]
    return out
cap = open(base + ".caption.txt").read().strip() if os.path.exists(base + ".caption.txt") else ""
if not cap: print(f"WARN no {base}.caption.txt: run caption.py first so the keep-list covers everything in the frame", flush=True)
if not marks(): print("WARN no costume marks: this folder (a handoff dir?) has neither bibles/costume_marks.txt nor costume words in bibles/bible.md, so flare may drop hat stars and bandoliers; copy the parent's file here or pass them as the keep argument", flush=True)
keeps = "; ".join(x for x in [keep, "; ".join(marks()), ("everything in this description of the image: " + cap) if cap else ""] if x)
ext = os.path.splitext(img)[1]; n = 1; bak = base + ".bak" + ext
while os.path.exists(bak): n += 1; bak = f"{base}.bak{n}{ext}"
shutil.copy(img, bak)
p = (f"Edit this image. Keep EVERYTHING exactly the same: composition, every character, every object, colours, and this style: {STYLE} "
     f"Explicitly keep: {keeps}. Fix only this mistake: {fix}. No other changes. No text.")
inp = {"prompt": p, "input_images": [bak], "aspect_ratio": "16:9", "quality": "high", "output_format": "jpeg", "moderation": "low"}
pathlib.Path(base + ".fix.json").write_text(json.dumps(inp, ensure_ascii=False))
r = subprocess.run(["python3", "tools/rep.py", "openai/gpt-image-2.5-flare", base + ".fix.json", base + ".fixed"], capture_output=True, text=True); out = r.stdout + r.stderr
print(out)
if '"succeeded"' in out:
    f = next(x for x in os.listdir(os.path.dirname(img) or ".") if os.path.basename(base) + ".fixed" in x)
    from PIL import Image
    Image.open(os.path.join(os.path.dirname(img), f)).convert("RGB").save(base + ".jpg", quality=94)
    a, b = (Image.open(x).convert("RGB").resize((960, 540)) for x in (bak, base + ".jpg"))
    strip = Image.new("RGB", (1920, 540)); strip.paste(a, (0, 0)); strip.paste(b, (960, 0)); strip.save(base + ".diff.jpg", quality=90)
    print(f"CHECK {base}.diff.jpg (before | after): " + "; ".join(marks()))
else: sys.exit(1)
