#!/usr/bin/env python3
"""build_montage.py inserts.json -> berloga3/docs/montage.json
Two beat-cut montages (Stas: "нарезка ближе к концу, по нарастанию громкости"; "крупный, средний, дальний + перебивка").
Cuts reuse installed plates: shots (c34, c35, c36, c21, c37, c40), borrowed v1 clips (m_b26, m_b29, m_b37), the old frontal c21 (m_c21old)
and the detail inserts (i_*), each played at offset + t*k. Insert windows come from the insert workflow's verified best_window."""
import json, os, sys
B = os.path.expanduser("~/Playground/slopcore/berloga3")
INS = {r["id"]: r for f in sys.argv[1:] for r in json.load(open(f)) if r and r.get("status", "").startswith("accepted")}

def cut(cid, t0, t1, src, offset, size, why, fx=None, k=1.0, shake=0, overlay=None):
    c = {"id": cid, "t0": round(t0, 3), "t1": round(t1, 3), "src": src, "offset": round(offset, 3), "k": round(k, 4), "fx": fx or src, "size": size, "why": why}
    if shake: c["shake"] = shake  # render.js: beat-locked camera jolt
    if overlay: c["overlay"] = overlay  # render.js: bibles/overlay/<name>.png drawn over the plate
    return c

def ins(cid, t0, t1, iid, why, fx):
    """A detail insert, fitted into its beat slot from its verified window (0.85-1.35x), or None when the insert didn't pass."""
    r = INS.get(iid)
    if not r: return None
    a, b = r["best_window"]; slot = t1 - t0
    k = min(1.35, max(0.85, (b - a) / slot)); off = a + max(0.0, ((b - a) - slot * k) / 2)
    return cut(cid, t0, t1, iid, off, "detail", why, fx, k)

M1 = [  # 151.32-168.46: "Что ни баба, то вдова, что ни день, то идёт война, кровавая хохлома, лень, ливень, дорога без конца" (−24 → −19 dB)
    cut("m1_01", 151.32, 153.30, "i_scarves", 0.2, "wide", "Что ни баба, то вдова: black headscarves tear off a washing line and fly over the burning village like crows (Stas: the widow image was too direct); framed as a memorial portrait", overlay="memorial"),
    cut("m1_02", 153.30, 154.20, "m_b29", 2.0, "wide", "то вдова: v1 bonfire valley", fx="c36", overlay="memorial"),
    ins("m1_03", 154.20, 154.96, "i_eye", "detail: the father's green eye", "c35"),
    cut("m1_04", 154.96, 156.94, "c35", 0.0, "medium", "Что ни день: the trike passes the firing mortars"),
    cut("m1_05", 156.94, 157.85, "i_mortars", 0.15, "low", "detail: a row of six top-mortars fires down the line (Stas: a row, shake the camera)", k=1.2, shake=1.0),
    ins("m1_06", 157.85, 158.58, "i_spout", "detail: the samovar spout spits Khokhloma", "c35"),
    cut("m1_07", 158.58, 160.57, "c36", 0.5, "wide", "Кровавая хохлома (v1 b34)"),
    cut("m1_08", 160.57, 161.50, "c21", 1.0, "high", "the flamethrower from above"),
    ins("m1_09", 161.50, 162.34, "i_dome", "detail: an onion dome catches fire", "c36"),
    cut("m1_10", 162.34, 163.31, "m_b26", 1.0, "medium", "Лень: v1 cat walking backwards through the fire", fx="c36"),
    ins("m1_11", 163.31, 164.21, "i_cat", "ливень: the cat's yawn", "c36"),
    cut("m1_12", 164.21, 165.12, "c38", 0.2, "medium", "ливень: the cub strums awake in the mud (c38 before he falls asleep, Stas 2:49)"),
    ins("m1_13", 165.12, 165.56, "i_wheel", "detail: the wheel in the mud (one beat)", "c37"),
    cut("m1_14", 165.56, 169.53, "c37", 0.2, "wide", "Дорога без конца: the trike crawls away down the endless road"),
]
K40 = 0.925  # c40 plays in real time under the dream flashes, so the sleep keeps progressing
M2 = [  # 175.52-186.0: the loud outro; the drunk sleep with dream flashes; c40 only until the moth enters (it grows huge and warps after ~2 s)
    cut("m2_01", 175.52, 176.81, "m_b37", 1.5, "detail", "усталые игрушки спят: v1 bottle rolls to the sleeping paw, lit red by the fires (Stas)", fx="firelit"),
    cut("m2_02", 176.81, 178.68, "c40", 0.0, "high", "Лень, ливень, лень: the sleepers, first snow", k=0.95),
    cut("m2_03", 178.68, 179.58, "m_c21old", 2.0, "medium", "dream flash: the flamethrower", fx="c21"),
    ins("m2_04", 179.58, 180.49, "i_bloody", "dream flash: кровавая хохлома (BERLOGA 2 c36 restyled in oil)", "c36"),
    cut("m2_05", 180.49, 181.42, "c40", 0.9, "high", "the sleepers again", k=0.95),
    ins("m2_06", 181.42, 183.67, "i_moth", "detail: the small moth lands in the fur between the mother and the father", "c40"),
    ins("m2_07", 183.67, 186.0, "i_snowstar", "detail: the first snow settles on a red star", "c40"),
]

# Cutaways ("перебивки") that hide seams and break long static takes
M0 = [  # opening: hide the c02/c04 lighting change and the 0.2 s sit-up jump inside the c04 plate
    ins("o_01", 8.2, 9.4, "i_iconglow", "detail: the icon flares green", "c02"),
    cut("o_02", 9.4, 10.2, "c04", 1.0, "medium", "eyes open, still lying", k=0.8),
    ins("o_03", 10.2, 11.0, "i_wakeeye", "detail: the mother's eye snaps open green", "c04"),
    cut("o_04", 11.0, 15.7, "c04", 2.45, "medium", "upright like zombies, the hats go on", k=0.872),
]
M14 = [  # c14 campfire (Stas: 0:56/0:57 too similar to c13, the bottle pops in, the squirrels must not enjoy it, the cub had one leg)
    cut("p_01", 56.3, 58.6, "c14deer", 0.2, "over_shoulder", "Лень: over the deer's shoulder, the bears belch and laugh by the fire"),
    ins("p_02", 58.6, 60.0, "i_deer", "detail: the deer watches", "c14"),
    cut("p_03", 60.0, 62.0, "c14", 3.6, "wide", "the father smokes by the fire (plate ends before the bottle pops into his paw at ~6 s)"),
    ins("p_04", 62.0, 65.52, "i_hide", "the animals hide behind a trunk while the bears smash a bottle and kick the fire", "c14"),
]
M39 = [  # peak, "Усталые игрушки спят" (Stas): colossal King Kong bears up to the clouds, intercut with a fire storm; replaces the slump into sleep
    cut("u_01", 172.34, 173.71, "i_colossus_a", 0.71, "worms_eye", "the bears tower into the clouds and smash the land; impact on the 172.78 s beat", shake=1.0),
    cut("u_02", 173.71, 174.61, "i_firestorm", 0.5, "extreme_wide", "a fire storm: a Khokhloma whirlwind swallows the land", shake=0.4),
    cut("u_03", 174.61, 175.52, "i_colossus_b", 0.35, "worms_eye", "a giant paw comes down out of the clouds; crush on the 175.08 s beat, then Khokhloma fire columns shoot up (plate 0.35-1.31 s; later it morphs into the fire-storm reference)", k=1.05, shake=1.0),
]
M38 = [  # "На дальней станции сойду, где эта улица" (Stas 2:48-2:53): far away, then suddenly smashing
    cut("t_01", 169.53, 170.99, "i_far", 1.6, "close", "the lantern swings; far down the dirt road a light like the bears' trike: cut the moment it becomes recognisable as the armoured train (plate 1.6-3.0 s, Stas)"),
    cut("t_02", 170.99, 172.34, "i_ram2", 0.0, "low", "on the stressed word 'улица': the same train, on the trike's knobby tyres, swerves off the road INTO the station and smashes it", shake=1.0),
]
M18 = [  # "Лей, ливень, лей" (Stas 1:17-1:19): rain from below, then the giant reveal
    ins("s_01", 76.53, 78.68, "i_rain", "worm's-eye: dense rain pours from the clouds", "c18"),
    cut("s_02", 78.68, 80.25, "c18", 2.95, "wide", "the pull-back ends on the giants among the village", k=1.2),
]
M33 = [  # c33: the bomb's fuse before the throw
    ins("q_01", 145.0, 146.4, "i_fuse", "detail: the fuse fizzes with Khokhloma sparks", "c33"),
    cut("q_02", 146.4, 151.32, "c33", 1.1, "medium", "the throw and the burst"),
]
M41 = [  # c41: the roots tear out of the frozen ground
    cut("r_01", 186.0, 189.5, "c41", 0.0, "wide", "the church tears out of the hill", k=0.8478),
    ins("r_02", 189.5, 190.9, "i_roots", "detail: roots rip out of the frozen earth", "c41"),
    cut("r_03", 190.9, 197.96, "c41", 4.16, "wide", "the churches fly away; the dead village", k=0.84),
]

def fill(cuts):
    """A cut whose insert failed QA is dropped and its time goes to the previous cut (which keeps playing its plate)."""
    out = []
    for c in cuts:
        if c is None: continue
        if out and out[-1]["t1"] < c["t0"]: out[-1]["t1"] = c["t0"]
        out.append(c)
    return out

def block(cuts):
    """A cutaway block only applies when its inserts passed; otherwise the shot plays as in shots.json."""
    return fill(cuts) if all(c is not None for c in cuts) else []
m1, m2 = fill(M1), fill(M2)
extra = block(M0) + block(M14) + block(M18) + block(M33) + block(M38) + block(M39) + block(M41)
pass  # m1 ends at 167.09 s, where the station block (M38) takes over
# Snap every boundary between two consecutive cuts to the strongest measured percussive hit within +-0.15 s (docs/audio_peaks.json, tools/audio_peaks.py):
# the beat grid lags the real kick/guitar transients by ~50 ms. Both neighbours move together, so content inside a cut keeps its timing relative to the cut.
H = [h for h in json.load(open(B + "/docs/audio_peaks.json"))["hits"] if h["z"] >= 2.0]
allc = sorted(m1 + m2 + extra, key=lambda c: c["t0"]); moved = []
for a_, b_ in zip(allc, allc[1:]):
    if abs(a_["t1"] - b_["t0"]) > 1e-3: continue
    t = a_["t1"]; cand = [h for h in H if abs(h["t"] - t) <= 0.15]
    if not cand: continue
    h = max(cand, key=lambda h: h["z"] - 10 * abs(h["t"] - t)); nt = round(h["t"], 3)
    if nt - a_["t0"] < 0.3 or b_["t1"] - nt < 0.3: continue
    moved.append(round(nt - t, 3)); a_["t1"] = nt; b_["t0"] = nt; b_["snap"] = f"hit z={h['z']}"
for c in allc:  # a block's first cut starts on a hit too, when one is close
    if "snap" in c: continue
    cand = [h for h in H if abs(h["t"] - c["t0"]) <= 0.12]
    if cand:
        h = max(cand, key=lambda h: h["z"] - 10 * abs(h["t"] - c["t0"])); prev = [p for p in allc if abs(p["t1"] - c["t0"]) < 1e-3]
        if not prev: moved.append(round(h["t"] - c["t0"], 3)); c["t0"] = round(h["t"], 3); c["snap"] = f"hit z={h['z']} (block start)"
print("snapped", len(moved), "cuts to measured hits; mean shift %.3f s, max %.3f s" % (sum(moved) / max(1, len(moved)), max([abs(x) for x in moved] or [0])))
json.dump({"_note": "Edit list read by render/render.js: each cut overrides docs/shots.json in [t0, t1) and plays frames/<src>/ at offset + t*k with the FX of <fx>.",
           "cuts": allc}, open(B + "/docs/montage.json", "w"), indent=1, ensure_ascii=False)
print("cutaway blocks applied:", [n for n, blk in (("opening", M0), ("c14", M14), ("c18", M18), ("c33", M33), ("c38", M38), ("c39", M39), ("c41", M41)) if all(c is not None for c in blk)])
print(len(m1), "cuts in montage 1,", len(m2), "in montage 2; inserts used:", sorted({c["src"] for c in m1 + m2 if c["src"].startswith("i_")}))
missing = sorted(i for i in ("i_eye", "i_shell", "i_spout", "i_dome", "i_cat", "i_icon", "i_wheel", "i_moth", "i_snowstar") if i not in INS)
if missing: print("inserts not accepted (their beats went to the previous cut):", missing)
