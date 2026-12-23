#!/usr/bin/env python3
"""motion.py [--long] -- build literal, caption-grounded h3 motion prompts -> docs/motion.json
Default (short) recipe: BERLOGA v1's shape (four of its five reused clips ran on 21-29-word prompts; median motion 1.03, tail 0.47) plus a caption
inventory of up to 220 characters and the shot direction. Those additions make it caption-first again, so it is UNTESTED until the A/B runs:
  <caption inventory of what the beats touch> <Camera>. <Beat1> (0-Xs). Then <beat2> (X-Ns). End: <settled state>. <shot direction> <one style + calm tempo line>
Beats are timed to end at end_at = 0.9 x min(slot, requested length), so the scripted end state lands before the cut and the rest of the plate is a
handle. docs/motion.json records end_at (plate_motion.py keys its regen flag on it) and the short recipe's "beats" text (plate_refs.py swaps a directed
TIMELINE in for it). An off-grid req_dur (REQ_DUR in storyboard.py) goes out as is when it lies within fal h3-max's 0.92-15 s.
--long: the BERLOGA 3 recipe (TIMELINE, THROUGHOUT, full caption, CONTINUITY, STYLE; it measured 1.66 and needed speed-ups). Keep it for the A/B and for plates
that carry reference images. Per-shot overrides come from docs/motion_extra.json (example: examples/berloga3_motion_extra.json):
  {id: {"extra": text, "locked": bool, "asleep": bool, "window_rain": bool, "static_head": seconds measured on a canary}}
The IN MOTION opener goes only on shots whose canary measured a static head longer than 1 s. The story rules below (bears, trike, act times) are BERLOGA's."""
import json, re, os, sys
P = json.load(open("project.json")); S = {s["id"]: s for s in json.load(open("docs/shots.json"))}
X = json.load(open("docs/motion_extra.json")) if os.path.exists("docs/motion_extra.json") else {}
LONG = "--long" in sys.argv
GRID = (1, 3, 5, 10, 12)  # fal h3-max lengths; storyboard.py writes req_dur on this grid unless REQ_DUR overrides it
STOP = set("the a an and of in on at to with from into onto its his her their is are by for over under this that it as while then each left right upper lower middle side frame front back".split())
words = lambda t: {w for w in re.findall(r"[a-z]+", t.lower()) if len(w) > 3 and w not in STOP}
def inventory(cap, text, limit=220):  # the 1-2 caption sentences the beats touch most, in caption order
    want = words(text); sens = [re.sub(r"[*#]+", "", x).strip(" -") for x in re.split(r"(?<=[.;])\s+|\s+-\s+", cap)]
    pick = []
    for i in sorted((i for i, x in enumerate(sens) if len(x) > 25 and not x.endswith(":") and words(x) & want), key=lambda i: -len(words(sens[i]) & want)):
        if len(pick) < 2 and sum(len(sens[j]) for j in pick) + len(sens[i]) <= limit: pick.append(i)
    return " ".join(sens[i] for i in sorted(pick))
out = {}
for sh in P["shots"]:
    sid = sh["id"]; s = S[sid]; pr = sh["prompt"]; cast = pr["closed_cast"]; x = X.get(sid, {})
    cap = open(f"keyframes/{sid}_start.caption.txt").read().strip()
    cap = re.sub(r"\s+", " ", cap)
    acts = pr["action"]; main = acts if len(acts) <= 2 else [acts[0], acts[-1]]
    rd = s.get("req_dur"); dur = rd if rd and 0.92 <= rd <= 15 else next((g for g in GRID if g + 0.1 >= s["dur"] + 0.5), GRID[-1])
    if rd and dur != rd: print(f"WARN {sid}: req_dur {rd} lies outside fal h3-max's 0.92-15 s; sending {dur}", flush=True)
    end_at = round(min(dur, s["dur"]) * 0.9, 1)  # the scripted end state lands before the cut
    locked = bool(x.get("locked")); end = pr["end"]
    opener = f"A single continuous {dur}-second shot IN MOTION from the very first frame to the very last frame; the action fills the whole duration at an even pace. " if x.get("static_head", 0) > 1.0 else ""
    if not LONG:
        cam = "Locked-off camera on a tripod; the framing stays exactly the same" if locked else pr["camera"]["instruction"][:1].upper() + pr["camera"]["instruction"][1:]
        m = round(end_at * (0.45 if len(main) > 1 else 1.0), 1)
        tl = main[0][:1].upper() + main[0][1:] + f" (0-{m}s)" + "".join(f". Then {b} ({m}-{end_at}s)" for b in main[1:])
        inv = inventory(cap, " ".join(main) + " " + end)
        direction = (x["extra"][:1].upper() + x["extra"][1:].rstrip(".") + ". ") if x.get("extra") else ""
        settle = f"End: {end}. " if end.strip(". ") != main[-1].strip(". ") else ""
        beats = f"{tl}. {settle}"
        out[sid] = {"prompt": opener + (inv + " " if inv else "") + f"CAMERA: {cam}. {beats}{direction}A naive oil painting comes to life at a calm, steady pace.", "duration": dur, "end_at": end_at, "beats": beats}
        continue
    bears = any(c in ("big", "she", "cub") for c in cast) or bool(pr.get("prop_ids"))
    cont = ["every character and object keeps exactly the appearance it has in the opening frame",
            "exactly the characters of the opening frame stay in the frame from the first frame to the last"]
    if x.get("asleep"): cont.append("the bears are asleep: their eyes stay CLOSED the whole time")
    elif bears and s["t0"] >= 19.3: cont.append("the bears' eyes keep glowing witchy green the whole time (they are hypnotised by the moth)")
    if bears: cont.append("the bears keep their grey ushankas with red stars and their bagels")
    txt = (sh["prompt"]["start"] + " ".join(acts)).lower()
    t2 = txt.replace("flame-shaped", "").replace("blazing", "").replace("blazes", "")
    if any(k in t2 for k in ("fire", "flame", "burn", "bomb", "shell", "explos")): cont.append("all fire is flat painted Khokhloma lacquer ornament (scarlet and gold curling flame-leaves and berries outlined on black) exactly as painted in the opening frame; it moves ONLY by its painted flame-leaves swaying and new painted leaves and berries unfurling, like a lacquer pattern growing; it stays a flat painted pattern in every frame and stays on the ground, away from the characters and the vehicle")
    else: cont.append("the lighting stays exactly as in the opening frame: the same dark, calm night")
    if s["t0"] < 76.5: cont.append("forest act: the whole frame stays dark forest, road and sky")
    op = pr["camera"]["operation"]; trike = bool(pr.get("prop_ids"))
    if trike: cont.append("the war-trike stays plain matte olive riveted steel exactly as painted, with its one Khokhloma panel on the sidecar side and front mudguard")
    move = ""
    if op in ("tracking", "truck_left", "truck_right") and trike:
        move = ("The vehicle is really travelling fast: the camera moves alongside it, so the background trees, houses and hills stream past quickly in the opposite direction with strong parallax, the ground and puddles rush by underneath, the wheels spin, mud and water fly backwards off the tyres, the flag whips. ")
    elif op in ("tracking", "truck_left", "truck_right", "dolly_in", "dolly_out", "zoom_out", "pedestal"):
        move = f"The camera really moves ({pr['camera']['instruction']}) with clear parallax between near and far layers. "
    if x.get("extra"): cont.insert(0, x["extra"])
    # --- time-coded beat schedule spread over the WHOLE clip (fixes hold-then-act / act-then-freeze) ---
    beats = list(acts)
    if len(beats) > 3: beats = [beats[0], beats[1], "; ".join(beats[2:])]
    marks = {1: [(0, 1.0)], 2: [(0, .45), (.45, 1.0)], 3: [(0, .3), (.3, .65), (.65, 1.0)]}[max(1, len(beats))]
    tl = "; ".join(f"{a*end_at:.1f}-{b*end_at:.1f}s: {beat}" for (a, b), beat in zip(marks, beats))
    amb = ["rain streams down the window" if x.get("window_rain") else "rain keeps falling"]
    if trike: amb.append("the red banner flutters")
    if any(k in t2 for k in ("fire", "flame", "burn", "bomb", "shell")): amb.append("the ornament fire keeps swaying")
    if x.get("asleep"): amb.append("their chests rise and fall slowly with sleepy breathing, heads nodding lower")
    amb.append("the camera stays completely still on the same wide framing" if locked else "the camera keeps drifting very slightly")
    cap_short = cap if len(cap) <= 900 else cap[:900].rsplit(" ", 1)[0] + "..."
    if locked: opener = f"A single continuous {dur}-second shot filmed from a LOCKED-OFF CAMERA ON A TRIPOD: the framing stays exactly the same from the first frame to the last. Gentle movement inside the frame continues from the first frame to the last. "
    prompt = (opener +
              f"TIMELINE: {tl}; and by {end_at:.1f}s: {end}, while the movement still continues. "
              f"THROUGHOUT: " + ", ".join(amb) + ". "
              + move +
              f"CAMERA: {pr['camera']['instruction']}. "
              f"THE OPENING FRAME shows: {cap_short} "
              "Anything frozen mid-motion in the opening frame (splashes, flying dirt, debris, smoke) continues its motion naturally and settles. "
              "CONTINUITY: " + "; ".join(cont) + ". "
              "STYLE: a naive oil painting on woven canvas brought to life; brush texture and canvas weave stay visible; clear, readable, continuous movement; every surface stays blank paint; every frame stays a flat hand-painted oil painting.")
    out[sid] = {"prompt": prompt, "duration": dur, "end_at": end_at}
json.dump(out, open("docs/motion.json", "w"), indent=1, ensure_ascii=False)
print(len(out), "prompts", "(long)" if LONG else "(short)", "; max len", max(len(v["prompt"]) for v in out.values()))
print(next(iter(out.values()))["prompt"][:1400])
