#!/usr/bin/env python3
"""plate_refs.py c26 [...] -- fal minimax/h3-max/reference-to-video with references chosen from WHAT IS IN THE FRAME.
Start frame: handoff keyframes/<id>_start.jpg if present, else berloga3's. Caption: handoff caption if present, else berloga3's.
References: 2 style paintings + one model sheet per entity detected in the cast list or the frame caption (bears, cat, trike, moth/icon,
samovar/flamethrower/mortar, churches/village). Full STYLE text appended. No end/mid frames.
prompt_lint.py checks every prompt before submit (negations, retired cast/props, camera verbs on LOCKED shots); --allow sends it anyway."""
import json, sys, os, re, subprocess
import prompt_lint
ALLOW = "--allow" in sys.argv
B = os.path.expanduser("~/Playground/slopcore/berloga3")
M = json.load(open(B + "/docs/motion.json")); SH = {s["id"]: s for s in json.load(open(B + "/docs/shots.json"))}
if os.path.exists("docs/motion_new.json"): M.update(json.load(open("docs/motion_new.json")))  # new sub-shots (full prompts, duration, cast, trike) not in the project docs
STYLE = open("bibles/STYLE.txt").read().strip(); prompt_lint.warn_style(STYLE)
SHEETS = [  # (keywords, path, description)
 (("bear", "cub", "father", "mother"), B + "/bibles/char/oil_family.jpeg", "the FAMILY SHEET: exact father, mother and cub bears and the striped cat"),
 (("motorcycle", "trike", "sidecar"), B + "/bibles/char/trike_khokh.jpeg", "the WAR-TRIKE MODEL SHEET: the one exact vehicle (olive riveted body, Khokhloma samovar fuel tank, Khokhloma sidecar panel, one eye-like headlamp, three exhaust pipes, red banner) from five angles"),
 (("moth", "icon", "framed picture", "framed image", "butterfly"), B + "/bibles/char/moth_v3.jpeg", "the MOTH MODEL SHEET: the one moth and its icon in every format"),
 (("samovar", "flamethrower", "mortar", "spinning top", "fire", "flame", "burst", "explos"), B + "/bibles/char/samovar_v2.jpeg", "the SAMOVAR / TOP-MORTAR / KHOKHLOMA FIRE sheet: fire and bursts are flat Khokhloma lacquer ornament"),
 (("music box", "ballerina", "jewelry box", "jewellery box", "trinket box"), B + "/bibles/char/musicbox_ref.jpg", "a reference picture of the one music box (red lacquer, Khokhloma band, open lid with mirror, broken porcelain ballerina bent on her brass spring INSIDE the box, brass key)"),
 (("rozh", "jesus", "airplane", "angel", "wings", "church", "onion", "dome", "village", "house"), B + "/bibles/char/oil_world.jpeg", "the WORLD SHEET: onion churches, crooked naive houses and the tiny village"),
]
CASTKW = {"big": "bear", "she": "bear", "cub": "bear", "cat": "bear", "moth": "moth", "rozh": "rozh", "jesus_plane": "jesus", "winged": "angel"}
for sid in [a for a in sys.argv[1:] if not a.startswith("--")]:
    start = f"keyframes/{sid}_start.jpg" if os.path.exists(f"keyframes/{sid}_start.jpg") else f"{B}/keyframes/{sid}_start.jpg"
    capf = f"keyframes/{sid}_start.caption.txt" if os.path.exists(f"keyframes/{sid}_start.caption.txt") else f"{B}/keyframes/{sid}_start.caption.txt"
    cap = re.sub(r"\s+", " ", open(capf).read().strip()); low = (cap + " " + " ".join(CASTKW.get(c, "") for c in SH.get(sid, M[sid])["cast"]) + (" trike" if SH.get(sid, M[sid])["trike"] else "")).lower()
    refs = [(B + "/source/refs/style/s2_giant_bears.jpg", "the master STYLE painting: naive oil on woven canvas"),
            (B + "/source/refs/style/s1_bears_bed.png", "a second STYLE painting, smooth glazed oil")]
    OV = json.load(open("docs/motion_override.json")) if os.path.exists("docs/motion_override.json") else {}
    NOREF = OV.get(sid, {}).get("noref", [])  # e.g. ["musicbox_ref.jpg"]: a close-up object ref pulls h3-max into a push-in on that object
    refs += [(p, d) for kws, p, d in SHEETS if any(k in low for k in kws) and not any(p.endswith(n) for n in NOREF)]
    refs = [(r, d) for r, d in refs if not any(r.endswith(n) for n in NOREF)]
    refs += [tuple(x) for x in OV.get(sid, {}).get("extra", [])]  # per-shot extra references: [path, description]  # noref also drops a style painting that leaks (bears in bed over a landscape)
    p = M[sid]["prompt"]
    if sid in OV and OV[sid].get("timeline"):  # replace the TIMELINE ... THROUGHOUT block with a directed beat sheet
        if "TIMELINE: " in p and "THROUGHOUT: " in p:
            i0 = p.index("TIMELINE: "); i1 = p.index("THROUGHOUT: ")
            p = p[:i0] + "TIMELINE: " + OV[sid]["timeline"] + " " + p[i1:]
        elif M[sid].get("beats") and M[sid]["beats"] in p:  # short recipe: the directed beat sheet replaces the timed beats and the End line
            p = p.replace(M[sid]["beats"], "TIMELINE: " + OV[sid]["timeline"].strip().rstrip(".;") + ". ", 1)
        else: print(f"WARN {sid}: docs/motion.json has no 'beats' (made before motion.py wrote it); the directed TIMELINE follows the old beats", flush=True); p += " TIMELINE: " + OV[sid]["timeline"].strip().rstrip(".;") + "."
    if sid in OV and OV[sid].get("continuity"):
        p = p.replace("CONTINUITY: ", "CONTINUITY: " + OV[sid]["continuity"], 1) if "CONTINUITY: " in p else p + " " + OV[sid]["continuity"].strip().rstrip(".;") + "."
    if sid in OV and OV[sid].get("camera"):  # replace every camera instruction
        cam = OV[sid]["camera"]
        p = re.sub(r"CAMERA: [^.]*\.", "CAMERA: " + cam + ".", p)
        p = re.sub(r"The camera really moves \([^)]*\)[^.]*\. ", "", p)
        p = p.replace("the camera keeps drifting very slightly", cam).replace("the camera creeps forward continuously at a constant ultra-slow speed", cam)
        p = p.replace("that is IN MOTION from", "IN MOTION from").replace("IN MOTION from the very first frame to the very last frame", "with continuous movement inside the frame from the very first frame to the very last frame")
    for x, y in OV.get(sid, {}).get("replace", []): p = p.replace(x, y)  # per-shot phrase swaps
    if "THE OPENING FRAME shows: " in p and "Anything frozen mid-motion" in p:  # long recipe: swap in this frame's caption
        i = p.index("THE OPENING FRAME shows: "); j = p.index("Anything frozen mid-motion")
        p = p[:i] + "THE OPENING FRAME shows: " + (cap if len(cap) <= 900 else cap[:900].rsplit(" ", 1)[0] + "...") + " " + p[j:]
    names = " ".join(f"Image {k+1} is {d}." for k, (_, d) in enumerate(refs))
    p += (f" REFERENCE IMAGES (design and style only; every composition comes from the opening frame): {names} Every character, vehicle and prop that is visible keeps exactly its design from its sheet, in every frame, however small it is in the picture. The video is ONE continuous shot, and the whole clip stays inside the opening frame's scene. "
          f"Everything in every frame is painted in exactly this style: {STYLE} It must look like a hand-painted naive oil painting on canvas in every frame.")
    if not prompt_lint.check(sid, p, ALLOW, OV.get(sid, {}).get("camera", ""), STYLE, B): continue  # B: a handoff dir lints against the parent's bible
    inp = {"prompt": p, "image_url": start, "reference_image_urls": [r for r, _ in refs], "duration": M[sid]["duration"],
           "resolution": "1080P", "prompt_expansion_mode": "disabled", "aspect_ratio": "16:9"}
    json.dump(inp, open(f"clips/{sid}.fal.in.json", "w"), ensure_ascii=False)
    print(sid, "refs:", [os.path.basename(r) for r, _ in refs], flush=True)
    r = subprocess.run([".venv/bin/python", "tools/fal.py", "minimax/h3-max/reference-to-video", f"clips/{sid}.fal.in.json", f"clips/{sid}"], capture_output=True, text=True); print(r.stdout + r.stderr, flush=True)
