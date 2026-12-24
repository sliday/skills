---
name: music-video
description: "Use when producing a finished AI music video from a song (supplied, or generated with Lyria): continuity bibles, storyboard, start-frame keyframes, image-to-video plates, a deterministic finishing renderer, QA and delivery gates. Encodes the corrections from five productions (GENIUS/SICK/BOTH, LATEST/OUTDATED/BOTH, BERLOGA v1, v2 and v3): character and prop sheets, location anchors, explicit rule blocks, start-frame-only plates with short positive motion prompts and a pre-send lint, structured handoff state, rolling job pools with watchdogs and auth/balance stops, the storyboard-to-video validator, an edit list cut on measured hits, and a finishing pipeline (clean render, local dry-brush painter, grade, 9:16 by window plus outpaint, encode, verify, archive)."
version: 2.2.2
author: Sliday
license: MIT
triggers:
  - "make a music video"
  - "animated music video"
  - "music video from this song"
  - "storyboard to video for a song"
  - "/music-video"
tools:
  - terminal
  - read_file
  - write_file
  - vision_analyze
mutating: true
---

# Music Video

This skill is an end-to-end pipeline. The song is the clock, the bibles carry identity, the storyboard script is the single source of truth, and generative models produce only frames, plates and the 9:16 outpaint. Everything else is deterministic code, the paint surface included.

**Set up a project.** Run every script from the project root.
1. Create `tools render docs source bibles/char keyframes clips frames sound boards jobs qa final`. Copy `scripts/*` into `tools/`, `render_finish.js` to `render/render.js`, and the two `vertical*.js` files into `render/`.
2. Python: make a `.venv` in the project root (`plate_refs.py` and `plate_fal.py` call `.venv/bin/python`) with `numpy pillow opencv-python scipy numba fal-client`, and activate it, because other scripts call `python3`. Renderer: `npm i @napi-rs/canvas` and `npm pkg set type=module`. `ffmpeg` must be on the PATH.
3. Keys: `REPLICATE_API_TOKEN` (keyframes, repairs, h3 plates, Luma), `FAL_KEY` (h3-max plates), `OPENROUTER_API_KEY` (captions, audits, 9:16 plan).
4. Name shots `c01`, `c02`, …: `board.py`, `motion_profile.py` and `style_audit.py` match `c` plus digits.

**Replace BERLOGA's content before the first paid call.** The scripts carry its story as the worked example:
- `storyboard.py`: `S` (the shots), `CAST`, `SHEET`, `STYLE_REFS`, `BEATS`, `LOC`, `STATE_IN`, `rules()`, and the title, source path, duration and loudness in `project`.
- `motion.py`: the story rules and the "naive oil painting" tempo and STYLE lines.
- `plate_refs.py`, `shot_audit.py`, `vertical_plan.py`, `reframe916.py`: `B` (and `HO`; the project root for both when you have one folder), `SHEETS`, the two style paintings, `PROMPT`, and the `render/frames_v3` folder in `shot_audit.py`.
- `render/render.js`: `FX`. `vertical.js`: `FOCUS`.
- `deliver.py`: `MEDIA`, `REVIEWER`, `LIP`, `OBS_for` and every sentence in `REPORTS` and `tl`. They state BERLOGA's review results as passed evidence (lip-sync shots, loudness, "the user reviewed keyframes"), so an unedited run signs off checks nobody made.

**Not public:** the storyboard-to-video validator that `gate.py` and `deliver.py` load, `vid2md`, and the `slopcore/` production folders. Without the validator, skip those two scripts and use section 7, step 6, plus the contact sheets of section 8 as the delivery check. The montage builder is per-film code; BERLOGA 3's is in `examples/berloga3_build_montage.py`. `PLAYBOOK_v1.md` archives the first two films; it still holds the song-generation rules (its section 1: Lyria takes, the rhyme check, the hook in the first 2 s) and the text-film rules (its section 5: the shot index is `ceil(t0·fps)`, the fontTools glyph check).

| Script | Role |
|---|---|
| `rep.py` | Replicate runner: version fallback, 504 retry, User-Agent, watchdog `REP_TIMEOUT`; writes a `submitted` and a `final` record per call to `jobs/jobs.jsonl` |
| `fal.py` | fal.ai runner: uploads local files once (sha-cached, merged under an fcntl lock), watchdog `FAL_TIMEOUT`, same job log; submit errors print as `HTTP <code>: …` |
| `pool.py` | rolling pool: `pool.py N cmd... < ids` gives N in flight, 3 tries each. It preflights keys and Replicate auth, runs the first ID alone as a canary and stops the pool on 401/402/403 and balance errors. Never use fixed batches. |
| `storyboard.py` | template source of truth: shots, rule blocks, location anchors, structured handoff state, framing, grid durations, `project.json` and `docs/shots.json` |
| `kf.py` | keyframe generator: `kf.py start <id>`; `mid`/`end` exist only for `end_state_change` shots, as edits of the start frame, with a start/end difference check |
| `caption.py` | literal caption of a start frame (Gemini 2.5 Flash via OpenRouter) |
| `motion.py` | motion prompts → `docs/motion.json`: short recipe by default (untested, section 6), `--long` for the A/B; beats end at `end_at`, before the cut; per-shot overrides in `docs/motion_extra.json` (example: `examples/berloga3_motion_extra.json`) |
| `prompt_lint.py` | pre-send lint: negations, retired cast and props, camera verbs on locked shots; `prompt_lint.py docs/motion.json` checks a whole batch |
| `plate_refs.py` | **the default plate path**: fal h3-max reference-to-video with the start frame plus references chosen from what is in the frame; `docs/motion_override.json` holds per-shot beat sheets, camera, phrase swaps, `noref` and `lint_allow` |
| `plate.py` | start-frame-only Replicate h3 path (no references; the BERLOGA v1 flow). Replicate h3 takes 4–15 whole seconds, so `plate.py` rounds 1 and 3 s grid requests up to 4 s |
| `plate_fal.py` | earlier fal path with a fixed reference list; `plate_refs.py` supersedes it |
| `motion_profile.py`, `plate_motion.py` | motion per 0.5 s per plate; the playback plan `docs/plate_plan.json` (offset past the static head, 1.0×, when the end state lands, regeneration flags) |
| `style_audit.py` | vision score of a plate's mid and last frame against its start frame (5 = same painted look, 1 = 3D) |
| `shot_audit.py` | size, height, view and move per shot from the render; prints runs of the same framing |
| `fix.py` | flare repair with a keep-list from the frame caption and the bible's costume marks; writes a before/after strip |
| `glow.py` | deterministic light: halo, spill and pulse, screen-blended onto a plate |
| `extract.sh` | plates to 24 fps frames |
| `render_finish.js` | no-text finishing renderer: canvas weave, grain, drift, embers, flashes synced to lightning and flame peaks in the plates. It plays `docs/shots.json` only: it has no `CLEAN=1` switch and does not read `docs/montage.json`, the offsets in `docs/plate_plan.json` or `ZOOM` (BERLOGA 3's own `render.js`, not shipped, did). Add what the film needs before sections 7 and 9 |
| `audio_peaks.py` | measured hit map of the song: 400 ms loudness every 50 ms and every percussive hit with a strength, for cutting (section 9) |
| `drybrush_v4.py` | **the painter**: dry-brush oil simulator over the clean frames (section 7, step 2); made BERLOGA 3 v20 |
| `drybrush.py` | the v5 painter, **rejected** (v21, "doesn't feel like painting at all"); kept for reference only |
| `grade.py` | the user's tone curve, clarity and soft sharpening on the painted master (section 7, step 3) |
| `vertical_plan.py` | vision plan for 9:16: subject span and a face-first focus point per edit segment → `docs/vertical_plan.json` |
| `reframe916.py` | **the 9:16 default**: a 62.5% window from the plan, outpainted by `luma/reframe-video` (section 15) |
| `vertical_panscan.js` | 9:16 pan-and-scan of the finished frames by the plan; the free fallback (section 15) |
| `vertical.js` | 9:16 per-shot crop or pan with focal points, for recomposed shots |
| `board.py` | storyboard board with the notes strip above each frame |
| `gate.py`, `deliver.py` | storyboard-to-video approvals, evidence and final audit (validator at `~/Playground/story-board-reader/storyboard-to-video/scripts/validate_project.py`) |
| `contact.py`, `at.py` | contact sheets for every review |
| `qa_sheet.py` | BERLOGA-specific: five frames per shot from `frames/<id>`, one row per shot |
| `trike_edit.py` | BERLOGA-specific: the war-trike repaint pass (a flare edit against the trike sheet) |

## 0. Ground rules
- **Song first.** Freeze it with `chmod 444` and record its sha256; never alter it. Measure loudness and beats, then make a Demucs vocal stem and whisperX word onsets from the stem, using plain Whisper slices for intros. The timing map drives every cut. Generating the song: `PLAYBOOK_v1.md` section 1. Cut the picture to the song, never the song to the picture: BERLOGA 3 v12–v13 tried voice-only alternate tracks with a drop, and Stas rejected them ("music drops don't work, let's not change music").
- **One project folder per attempt** (`<name>2/` for a redo). Re-use accepted assets from the previous attempt explicitly as references, starting from an inventory of them (section 13).
- **Run long jobs in the background** and keep talking to the user. Poll status in short checks. A job that has made no progress for 2× its typical time is hung: cancel it and retry it, because one stuck job can starve a fixed batch.

## 1. Bibles (lock BEFORE any shot)
Generate one sheet per entity class with the best image model (gpt-image-2.5-sunburst at `xhigh`), with references attached:
1. **Family / cast sheet:** all recurring characters in a row at their **canonical relative heights**, plus head close-ups.
2. **Model sheets for recurring vehicles and objects:** one exact design from several angles, with countable parts named in a rule ("exactly three exhausts"). Mask out off-model characters on the sheet so they don't leak. **Per-object model sheets for anything that recurs in different formats.** One object appears in every panel: the moth as icon, glowing, peeling off, small, super-sized, shy; the samovar as an object, a vehicle fuel tank and a flamethrower; the mortar and its shells. **The user will catch every drift.** Give each recurring object its own sheet.
3. **Vehicle and props sheet.**
4. **World sheet:** secondary characters taken from user reference paintings, plus trees, houses, churches.
- **Crop signatures and lettering** out of every reference before use.
- **Fix sheets by editing them** ("keep everything, change only X") rather than regenerating.
- **Review the sheets** in one contact sheet and confirm them with the user when they are live.
- **Mark retired cast and props in `bibles/bible.md`** as a table row ("| rozh | Retired in v4 …") or a list item with its leading dash ("- **music_box (retired in v4):** …"). `prompt_lint.py` reads those marks and refuses prompts that still name them.

## 2. Rule blocks (append verbatim to EVERY keyframe prompt)
Every user correction becomes a named rule in `rules()`, never a one-off prompt tweak:
- **SCALE CANON** (relative heights; act-based world scale). Only include it when those characters are in the shot: mentioning bears made bears appear in empty landscapes.
- **ABSOLUTELY NO <cast>** clause for empty shots, in image prompts only. Drop cast sheets from their references and use cast-free style exemplars. Motion prompts state the cast positively instead ("the empty forest road; only the rain and the trees move").
- **FIRE** = one stylised language (Khokhloma), repeated in the motion prompt so the fire stays a painted ornament for the whole clip.
- **HOUSE** (distorted naive perspective), **CHURCH** (one church type), **TREE**, **SEASON** (one season until the scripted change), **HAT/COSTUME**, **BOTTLE/PROP SIZE**, **ICON/RELIGIOUS** (only the story's icon), **SEATING** (who drives and who sits where on a vehicle; children never drive), **DETAIL** (match the approved exemplars' simplification), **UNIQUENESS** (each character and key prop exactly once per frame; never riding and carrying a vehicle at once), **ANATOMY** (head on neck, limb counts, readable silhouettes; no lying rug-bodies), **VEHICLE/OBJECT** (countable parts), **NO TEXT**.
- **When a rule changes, regenerate the anchors first, then their dependents.** Stop any running batch before changing a rule so you don't pay twice.

## 3. Location continuity (anchors)
- Group shots by location. The first approved frame of each location is its **anchor**.
- Every other shot in that location gets the anchor as **Image 1**, plus a LOCATION CONTINUITY note naming the fixed objects and where they sit (e.g. "the icon hangs on the plank wall above the bed, between the rug and the elephant shelf").
- Regenerate an anchor FIRST, then everything that depends on it.

## 4. Start frame (end frame only for an in-place state change)
- Generate the start frame from the full prompt plus its references. **Plates take the approved start frame alone.** Pinned end frames morphed BERLOGA 2's plates (appendix A has the table). Stas named the same failure on BERLOGA v1's b40 (2026-09-29: "issue of start end frame").
- Generate an end frame only for a same-composition change the model can't infer (BERLOGA v1 b39: autumn to winter). Mark the shot with `end_state_change: true` (`END_STATE_CHANGE` in `storyboard.py`); the storyboard emits `kf_mid`/`kf_end` for those shots only.
- Make that end frame an **edit of the start frame** ("keep composition, framing, every object; change only: …"). In BERLOGA v1 an independent end frame swapped which church flew and broke the clip.
- **Look before you pay for the plate.** `kf.py end <id>` prints the mean start/end grayscale difference at 256×144 as a record. It doesn't predict morphing: on BERLOGA 2 the hard fail c08 scored 12.4, 16 of the 23 shots the critique passed scored below 13, and c16 scored 38.6. Pin the end frame only when the contact sheet shows the state change; otherwise send the start frame alone.
- Check each end frame against its start frame on a contact sheet before animating.
- Plan the frames with a cast/location table so the user can review structure first.

## 5. Plates (video)
- **Choose the model by A/B canary on the riskiest shot.** For painterly and naive styles, MiniMax h3 beat Kling v3, which looked "AI" and drifted designs (exhausts turned into rockets).
- **Motion prompts follow section 6:** short by default, each reference image named ("Image 1 is…"), one camera move, the beats in order, the settled end state, and every invariant stated as what stays as painted.
- **fal `minimax/h3-max/reference-to-video`** (tested on BERLOGA 2 and 3):
  - first frame plus reference video FAILS (`downstream_service_unavailable`); each works alone, and keyframes win
  - reference-to-video needs at least one reference image
  - **output length (measured):** a request of 1.4 or 1.6 s returns 1.625 s; 2.0 returns 2.333; 5 returns 5.167; 6 returns 6.58; 10 returns 10.125. Trim in the renderer.
  - use `prompt_expansion_mode: disabled` with long prompts
  - inputs: `image_url` (first frame), optional `middle_image_url` plus `middle_frame_time`, `end_image_url`
  - references: `reference_image_urls` (sheets, at most 12 files total), `reference_video_urls` (accepted earlier plates as motion references, 2–15 s)
  - each reference image needs an aspect ratio within 0.4–2.5: a 3:1 side view failed, so crop sheet views to fit
  - pass design references only, never a composed scene: with BERLOGA 3's crash frame as a reference, the train's charge plate turned sideways and copied that frame (v15)
  - resolution and cost: every logged h3-max job ran at 1080P except 8 that BERLOGA 2 requested at 768P (141 of 149 when counted on 2026-10-04; the BERLOGA 3 handoff log still grows). Nobody has verified the 1080P price: read it live before a batch. Only a mid frame forces native 480P or 768P.
- **Plate length, playback and retime:**
  - Request each plate on the 1/3/5/10/12 s grid (Stas, 2026-10-04: "1-3-5-10-12с"), so it runs at least 0.5 s longer than its slot (a 4.7 s slot gets a 10 s plate). `storyboard.py` sets `req_dur` per shot with `grid_dur`. `REQ_DUR` overrides a shot with any length: `motion.py` sends 0.92–15 s to fal as is, and `plate.py` rounds up to Replicate h3's 4–15 whole seconds.
  - `motion.py` times the beats to end at `end_at` (0.9 × the shorter of slot and plate), so the scripted end state lands before the cut. The rest of the plate is a handle the renderer drops.
  - Play from the plate's head at 1.0×, windowed past a measured static head (`plate_motion.py` writes the offset). Keep the head (`"keep_head": true` in `docs/motion_extra.json`) when the plate continues the previous plate's last frame or the slow start is the action (BERLOGA 3's c04_v2_b).
  - Retime only within 0.9–1.1×, and only to land the end state before the cut (`RETIME` in the renderer). `plate_motion.py` times the end state at a frozen tail of 0.5 s or more when the plate has one, else at `end_at`, and flags `regen` when landing it would take more than 1.1×. A plate that moves to its last frame passes. On BERLOGA 3's 43 plates the old rule (active span over 1.3× the slot) flagged 15, c02's 5.17 s plate in a 3.64 s slot among them; the new rule flags 4: c04b, c05 and c17 settle after the cut, and c41's plate runs short. Still check the end state on the frame at the cut, because h3 drifts from the script's timing.
  - Re-run `motion.py` before you regenerate a flagged plate. BERLOGA 3's old plan ran 26 of 42 plates above 1.1× and 12 at the 1.35× cap; BERLOGA 2's c19 at 0.55× lost the crush. BERLOGA v1 shipped with an empty `RETIME {}` (`berloga/render/render.js:27`).
  - storyboard-to-video states the same rule (its SKILL.md, plate timing), and its validator rejects any `plate.speed` outside 0.9–1.1× (`PLATE_SPEED_RANGE`). Both replace the old rule, 0.85–1.35× with the whole active span kept: squeezing a whole active span into the slot made BERLOGA 3's plates frantic.
  - **h3 plates often come out on twos** (every pose held for two frames; frame-difference odd/even ratio near 0.1). On slow subjects, a swinging lantern for instance, that reads as a jerk. Keep the even frames (`select='not(mod(n,2))'`), set 12 fps, motion-interpolate back to 24 fps (`minterpolate mi_mode=mci`). Interpolating without first dropping the duplicates leaves the stutter in. BERLOGA 3 smoothed the lantern, the train approach, the ram and the scarves this way (v14, v17).
- **Repair, don't regenerate:**
  - use `fix.py` (gpt-image-2.5-flare) for local defects such as a duplicated prop
  - flare won the A/B against sunburst, Qwen-Image-Edit-2511 and FLUX Kontext Max
  - flare drops whatever the keep-list leaves out: an unlisted Maxim gun, then the hat stars (Stas, 2026-10-04: "редактирование убрало звезду", "hats with soviet stars are ruined"). `fix.py` builds the keep-list from the frame's caption plus the bible's costume marks (stars on hats, bandoliers, the shawl) and takes its style text from `bibles/STYLE.txt`.
  - **diff the costume features after every edit before you accept it.** `fix.py` writes `<image>.diff.jpg` (before | after) and prints the marks to check.
- **Formats:** JPG keyframes (q94) for video work; PNG only for validator evidence frames.
- **Skip lip-sync** unless the user asks. OmniHuman synced, but it looked bad on painted characters.

## 6. Motion prompts
**Two measured baselines.**
- Four of BERLOGA v1's five reused clips (b25, b26, b34, b37) ran on 21–29-word prompts shaped `<Camera>. <Beat1>. Then <beat2>. End: <settled state>. <one style + calm tempo line>`; b29 ran on 64 words with a negation ("never turns into realistic flames"). Median motion 1.03, tail motion 0.47.
- BERLOGA 3's 357–829-word prompts with the "IN MOTION from the very first frame … lively pace" opener measured 1.66 median and 1.39 tail motion, frantic, and their plates still needed speed-ups to fit the slots.

**Default recipe** (`motion.py`):
1. A short caption inventory: only the 1–2 caption sentences the beats touch. `caption.py` writes the full literal caption; `motion.py` picks from it.
2. `CAMERA:` one move. For vehicles, **spell out the parallax**: "the background streams past in the opposite direction, ground rushes by, wheels spin, mud flies backwards". Otherwise h3 renders a parked vehicle in front of a static backdrop.
3. Concrete timed beats that end at `end_at`, before the cut: "<Beat1> (0–1.5s). Then <beat2> (1.5–3.4s)."
4. An explicit `End:` with the settled state.
5. The shot's own direction from `docs/motion_extra.json` (throw physics, run direction, what may move), stated positively.
6. One calm tempo line: "A naive oil painting comes to life at a calm, steady pace."
- **Untested until the A/B runs.** The caption inventory (up to 220 characters) and the direction text make this longer than v1's prompts, so v1's 1.03 and 0.47 don't cover it. It also opens with the caption and ends near an `End:`, the shape the long recipe below blames for hold-then-freeze and storyboard-to-video lists as an anti-pattern. v1's own prompts ended on `End:` and kept moving; the A/B decides.
- Start-frame-only (no-ref) plates carry no restated STYLE or CONTINUITY block. `plate_refs.py` appends the style text and names the references when a plate carries them.
- The IN MOTION opener goes only on shots where a canary measured a static head longer than 1 s (`"static_head"` in `docs/motion_extra.json`).
- **A/B on every new film:** run short (`motion.py`) against long (`motion.py --long`) on 3 start frames and judge the plates with `motion_profile.py` before the batch.

**Long recipe** (`motion.py --long`, what BERLOGA 3 used to fix hold-then-act). A caption-first prompt that ends with an end state makes h3 hold the opening tableau, compress the action into about 1 s, then freeze on the end state: 15 of 40 BERLOGA 3 plates had a static head or a frozen tail of 2–5.5 s. The long order:
1. The opener (IN MOTION only after a measured static head; locked shots get "LOCKED-OFF CAMERA ON A TRIPOD: the framing stays exactly the same from the first frame to the last"). storyboard-to-video's version, "the framing never changes (no zoom, no push-in)", fails `prompt_lint.py` on its negations and camera words: use this one.
2. A **TIMELINE** of timed beats spread up to `end_at` (`0.0-1.0s: …; 1.0-3.2s: …`), then "and by `end_at` s: <end state> while the movement still continues".
3. **THROUGHOUT:** ambient motion (rain, banner, fire sway).
4. Camera.
5. **THE OPENING FRAME shows:** a *shortened* literal caption (≤900 chars), placed after the action. Left to right: characters, poses, held props, eye colour, objects, light, weather, anything frozen mid-motion. Without it the model guesses and drifts.
6. Frozen debris continues (falls, settles).
7. **CONTINUITY:** eye state, hats, fire language, "the sidecar stays plain olive steel exactly as painted" (h3 painted flowers onto a plain sidecar), the same characters from the first frame to the last.
8. **STYLE:** a painting coming to life; every surface stays blank paint.
- **Calm shots** (sleep, mourning, close-ups) get the locked-off opener. Otherwise any motion mandate gets spent on a strong push-in.

**Phrase invariants positively. Name only what you want to see.** "no stars, no fire, no new decorations" made h3 paint glowing stars and fire onto the trike (BERLOGA 3 c39), and "the war-trike's paintwork stays exactly as painted in the opening frame, unchanged and unlit" fixed it. "never realistic fireworks, sparks, tracers" brought fireworks back in c20 ("naming them made them appear"), and the positive-only rewrite fixed it. Stock light text primes too: "only the light sources already painted (moon, windows, headlamp)" lit every window of c41's dead village. State the wanted state ("every house window stays black and empty") with per-shot `"replace"` pairs in `docs/motion_override.json`. Remove from the start frame anything near the subject the model might grow (small fires beside the bears grew into large ornaments). `storyboard.py` keeps likely near-misses in `prompt.near_misses`, which only QA reads, and writes invariants positively ("every sign, banner and surface stays blank paint").

**Pre-send lint.** `plate_refs.py` and `plate.py` run `prompt_lint.py` on every prompt and refuse to submit one that carries never/no/without lists, cast or props retired in `bibles/bible.md`, or camera verbs on a LOCKED shot. Words with an everyday sense (pans, tracks, tilts, pulls out) count only within three words after "camera", so c41's "roots pulling out of the ground" passes. `--allow` sends it anyway; `"lint_allow": ["winged"]` in `docs/motion_override.json` records a per-shot exception (c41's winged churches). List the flagged word as the lint prints it: `["winged churches"]` suppresses nothing. In a handoff dir without `bibles/bible.md`, `plate_refs.py` lints against its parent project (`B`), and the lint warns when it finds no bible at all, because the retired-cast check is off. The lint only warns about negations in the verbatim `bibles/STYLE.txt`: ask the user before you rewrite their style bible. `pool.py` never retries a lint refusal.

**References are forces.** Each reference image pulls the clip toward itself:
- Send single-panel crops for objects, not whole sheets.
- Drop the sheet of an entity already fully painted and static in the start frame (`"noref"`). A close-up object reference pulled h3-max into a push-in on that object (c24/c25).
- Lock the camera when a full multi-panel sheet must ride along: c40's sheet panels leaked into the clip.
- When a reference resembles another prop in the frame, name both. The evidence so far comes from a keyframe edit (section 12), so check plates for the same swap.
- Add references when a recurring entity changes pose or enters mid-clip; the start frame can't carry what it doesn't show (c18's village, c26's background trike).

**Story-state overrides beat global rules:** "eyes glow green from t≥19 s" must yield to "asleep: eyes closed" in the sleep shots. Rules keyed only on time contradict scene state.

## 7. Finishing pipeline (no-text films)
Run these steps in order once the 16:9 edit is final (sections 9 and 13). BERLOGA 3 v20 to v22 ran them; each step reads the previous step's output, so a change upstream re-runs everything after it.

**1. Clean render.** The renderer is a pure function of `t`: slow breathing drift, per-shot embers and ash, event-synced flashes, glow, a cold grade for winter, and the edit list (`docs/montage.json`, section 9). Effects only; no typography (text films: `PLAYBOOK_v1.md` section 5).
- For a painted finish, render with `CLEAN=1` so the renderer drops its fake canvas weave and grain: the painter supplies the real ones (BERLOGA 3: `CLEAN=1 node render/render.js --out render/frames_clean`). `render_finish.js` has no `CLEAN` switch yet; add one before you use it for a painted film.
- **Flashes come from events, never from beats.** For shots marked `bolt` or `flame`, the renderer scans the plate for luma spikes (lightning) and warm spikes (flame peaks) and fires a white flash on lightning and a red or yellow flash on flame peaks, at most one per 0.5 s. It caches them in `docs/flash_events.json` (`--flash-rebuild` rescans). BERLOGA v1 strobed on beat × hash every 0.458 s (`berloga/render/render.js:82`), and the audit read the strobes as cuts: 34 segments against 40 planned. On BERLOGA 3 c32 the new scan fired one flash on the plate's lightning frame and none elsewhere.
- **Light effects go in code:** a deterministic glow (`scripts/glow.py`: halo on the source, a spill falling onto the subjects, a slow pulse along a keyframed curve, screen blend) is stronger and more controllable than prompting, and it hides the seam between two plates generated from the same start frame.
- **Verify every frame of a render.** On a nearly full disk, 91 frames kept their previous content with no error (BERLOGA 3 v13). Touch a marker before rendering and count frames older than it; check free disk space first.

**2. Paint: `scripts/drybrush_v4.py`.** One consistent paint surface over a film mixed from several models comes from a local, deterministic dry-brush painter, not from a video restyle model.
- **Run:** `drybrush_v4.py palette <clean_frames> palette.json`, then `drybrush_v4.py video <clean_frames> <out_dir> palette.json cuts.json --workers N`, where `cuts.json` lists the frame index of every hard cut (stroke state resets there). Pre-generate the canvas (`frames` mode on one frame) before a multi-worker run; it caches as `canvas_<W>x<H>_*.npy` next to the script. `DRYBRUSH_SIZE=1080x1920` paints 9:16.
- **What it does:** one procedural woven canvas for the whole film; a limited palette (BERLOGA 3: 18 pigments, k-means over the film plus white, black, ultramarine, scarlet, gold, glow green and umber) mixed Kubelka-Munk into about 600 mixes; bristle layers from large to fine, bent along the structure-tensor flow, the smaller ones gated by the remaining error; dry deposit on the weave, paint pick-up and unmixed streaks; thin dark lines, bright accents and white-teal eye dots (all three requested by Stas); a glaze toward the source; raking light with sheen.
- **Temporal stability:** a fixed stroke grid, orientation smoothed and mix held within a shot, state reset at cuts. Flicker ratio about 1.0 against the source.
- **Speed:** about 2–4 s per frame per worker, roughly 30 minutes for the 4,752-frame film on 13 workers.
- **Rejected alternatives.** `scripts/drybrush.py` holds v5, the merge of a judged look-dev (gesso and linen ground, wet glazes with dry scumbled lights, a detail mask for faces, halos). Stas rejected it (v21): "v21 vs v20 HUGE difference, v21 doesn't feel like painting at all". Video restyle models lost too: Runway Aleph 2 came out soft at 720p for about $0.37/s ("not good quality, expensive"); Gemini Omni can't take a video edit with reference images and changed the content; Kling O1 and Luma Modify pilots ran unreviewed. Aleph's input traps, if you test it again: prompts over 1,000 characters fail with a generic E001, files with an ICC profile fail, and uploads served as `application/octet-stream` fail (`slopcore/berloga3_parent_handoff/tools/restyle.py` handles all three).
- **Look-dev: don't let judges optimise the paint away.** The v5 judges rewarded texture amplitude close to the source, face correlation and low flicker, and each of those pulls the result back toward the original frame. For a stylise pass, show the user full-size frames from 2–3 variants and let their eye decide. Use metrics only as guards (flicker, readability floor), never as the target.

**3. Grade: `scripts/grade.py video <painted.mp4> <graded.mp4>`.** It applies the user's RGB master curve (BERLOGA 3: read from Stas's screenshot, 0/0, .07/.02, .16/.13, .53/.39, .69/.57, .85/.86, 1/1, which lowers the mids and steepens the highlights), then clarity as a high-radius, low-amount unsharp (σ 28, amount 0.22), then soft sharpening (σ 1.1, amount 0.35), both on luminance only so colours don't fringe. It reads an encoded video and copies its song stream untouched, so encode the painted frames with the song first (BERLOGA 3 graded the v20 painted master into v22; `grade.py` writes CRF 17). Replace `CURVE` for another user's look; `grade.py still` previews one frame.

**4. 9:16:** section 15. `reframe916.py` makes the outpainted frames, the painter paints them at `DRYBRUSH_SIZE=1080x1920`, and `grade.py` grades them like the 16:9.

**5. Encode:** section 16. Mux the song unaltered.

**6. Verify:** decode each output with `ffmpeg -v error -f null -` (0 errors), check the frame count (BERLOGA 3: 4,752 frames, 198.0 s) and duration against the song, confirm the audio stream is the one muxed from the canonical song (`grade.py` copies it, so its hash matches the pre-grade master's), and look at full-size frames from every act before you hand it over. Then archive (section 19).

## 8. Review loop
- **Contact sheets for every pass:** keyframes, plates (start, middle, last frame), the full film every 3 s, and the vertical cut.
- **The user's notes come as single images:** answer each one with a named rule, regenerate exactly the affected shots, and show the before/after.
- **vid2md** (private tool, `~/Playground/vid2md`, `uv run video-watch … --provider openrouter --model google/gemini-2.5-flash --skip-audio`) gives an independent timeline at about $0.1. It's good for catching text and blank frames.

## 9. Coverage grammar, durations and montage (BERLOGA 3 v4–v5, Stas: "more varied angles"; "close, medium, long + перебивка = detail")
- **Plan coverage, not single shots.** Per lyric section, plan a WIDE (establish), a MEDIUM (action), a CLOSE-UP (emotion) and at least one DETAIL insert ("перебивка": an eye, a spout, a wheel, a prop). Vary camera height (worm's-eye, low, eye level, high, bird's-eye) and view (frontal, three-quarter, profile, from behind, over the shoulder). A storyboard where 38 of 42 shots were eye-level frontal wides read as monotonous.
- **Framing lives in the storyboard:** each shot carries `framing` {`size`: wide|medium|close|detail, `height`: worms_eye|low|eye|high|birds_eye, `view`: frontal|three_quarter|profile|from_behind|over_shoulder}. `storyboard.py` writes it at the top level of each `project.json` shot, where the storyboard-to-video validator and its shot schema expect it, and into the keyframe prompt as FRAMING. It prints runs of 3+ identical framings and lyric sections with no close-up or detail insert, and the validator warns on the same runs (on a BERLOGA 2 copy: c11–c13 and c31–c34). Until 2.1.1 it wrote `prompt.framing`, which the validator never read.
- **Audit it:** `scripts/shot_audit.py` (Gemini 2.5 Flash on two frames per shot → size, height, view, move) prints runs of the same framing. BERLOGA 3 had 40 of 42 shots at eye level. Fix runs with re-angles: a new start frame that is the same scene from a new camera ("the FIRST image shows the place and characters; compose a completely new view: <angle>"), then a plate with ONE written camera move.
- **Durations:** fal h3-max accepts 0.92–15 s; Replicate h3 (`plate.py`) takes 4–15 whole seconds, so send inserts under 4 s through fal. Generate inserts at 1–3 s, actions at 5 s, long takes at 10–12 s (the grid in section 5) instead of trimming everything from 5 s plates.
- **Montage at the loudness rise:** compute a 2 s RMS curve of the song; put fast-cut montages where it climbs (BERLOGA 3: 146 → 166 s, −24 → −19 dB) and let the cut rate accelerate with it (2 s → 1 s → one beat), cutting on beats, then release on a long wide. A second montage can carry "dream flashes" over a calm image in a loud outro.
- **Edit list in the renderer:** `docs/montage.json` cuts `{id, t0, t1, src, offset, k, fx}` override `shots.json` in their time range and can reuse any installed plate (earlier shots, sibling-production clips, inserts) with its own window. Optional keys: `shake`, `zoom`, `gain`, `overlay`, `overlayScale`, `nosnap`. BERLOGA 3's final list holds 46 cuts in 10 blocks (montages, cutaways over seams, the train, the colossus, the moth flashes), 73.9 of 198 s. Build it with a script (BERLOGA's `build_montage.py`), never by hand.
- **Renderer camera moves** for good static plates: `ZOOM` entries with `z0 → z` (push-in or pull-out) and a moving anchor `fx → fx1` (slow pan, range (z−1)·width).
- **Close-ups of faces push toward realism:** a push-in on a stylised folk-icon face became a realistic, wrinkled face. Lock the camera on stylised close-ups.
- **Generate details as their own small production:** one agent per insert (start frame → visual QA → plate → visual QA), an independent skeptic that tries to reject it, one remake with the critique. `fal.py` merges its upload cache under a lock, so parallel jobs can share `jobs/fal_uploads.json`. BERLOGA 3 made 14 inserts as 1.6–2.3 s h3-max plates and used 13.
- **Build each insert from our own material.** Start the insert's frame from a crop of an approved frame or a panel of the family sheet rather than from a prompt alone: the skeptic passed inserts that Stas rejected as "not our bears", because the insert workflow skipped the library card. The remakes came from crops (the cat, the moth between the bears, the father's hat, the campfire details from the c14 frame).
- **Cut on measured hits, not the beat grid.** `scripts/audio_peaks.py` (spectral flux, kick 40–150 Hz plus snare/guitar 1.5–8 kHz, 400 ms loudness) writes every percussive hit with a strength. The montage builder snaps each cut boundary to the strongest hit within ±0.15 s and skips a hit that would leave a cut shorter than 0.3 s. On BERLOGA 3 the snap moved 21 cuts by −0.019 s on average: the librosa beat grid lagged the measured transients by about 20 ms, and by up to 124 ms. 513 hits over 198 s.
- **A reveal is one second, not four.** For "far away, then it's already smashing" (BERLOGA 3 train), play only the stretch where the object turns recognisable (about 1.4 s), then hard-cut to the impact on the stressed word. Hold the viewer on another shot before it. Stas cut a 3.8 s approach down to 1.4 s.
- **Misdirection by design:** when a new entity should be mistaken for a known one (the armoured train read as the bears' trike from afar), give it the known one's silhouette features (one eye headlamp, samovar, organ pipes, red banner, blades like handlebars, the trike's tyres) and show it first as a single light on the known one's road.
- **Every new recurring entity gets a model sheet before its second shot.** The train first ran on spiked mace wheels, then railway wheels, then rails: three designs in three clips. Make the sheet as soon as an entity appears twice, then pass single views as references.
- **A "25th frame" on events:** a leftover strong image (the giant moth from an unused end frame) flashed for exactly 2 frames right after each lightning peak (measured luma peaks, not beats). Each repeat is bigger and brighter (per-cut `zoom` and `gain`), so it reads as something drawing closer. Keep these cuts out of gap-filling and beat-snapping, and check frame membership (rounding added a third frame).
- **An overlay can leave the picture:** scale it from the centre past the frame edges over the next shot (`overlayScale` [1.0, 2.6]) instead of cutting it off.
- **"Images feel cropped"** usually comes from h3 pushing the camera in during the plate, even under a locked-camera prompt (BERLOGA 3 c27: full figures to heads at the top edge), not from the edit. Keep the renderer's breathing overscan at about 1%, and regenerate the worst push-in plates.
- **Painted overlays for symbolic frames.** When a lyric line is too literal to stage ("что ни баба, то вдова"), frame the picture instead of illustrating it: a memorial ribbon across the corner and a wreath along the bottom, painted on flat chroma green, keyed to RGBA and drawn in the renderer (`overlay` on montage cuts) under the canvas grain. Stas: "not every image in the song has to match; the clip is its own story".

## 10. Storyboard board (`board.py`)
Build one panel per shot with a **notes strip ABOVE the frame**, never on top of it: id, timecode, lyric under the shot, CAM, ACT, FX (renderer effects, retime), IN (handoff). Review this before any plates. On contact sheets, keep labels tiny in a corner (Menlo 11).

## 11. Continuity handoffs (an improvement on storyboard-to-video's state_in/out)
Scene IDs are not enough. Keep the physical state per shot as fields: `positions` (in bed / on the floor by the door / on the trike), `held_props`, `prop_states` (icon with moth until c27, **empty** after), `wardrobe` (crossed bandoliers) and `eye_state` (closed asleep, green when hypnotised). `storyboard.py` keeps them in `STATE_IN`, writes them into `state_in`/`state_out` with the same key names the storyboard-to-video validator checks, and generates the "CONTINUITY FROM THE PREVIOUS SHOT: …" text of the keyframe prompt from them. Build the rules from story time (`t0 >= …`). Failures it prevented: bears back in bed one shot after leaving it; the moth back in the icon after it flew away.

## 12. Reference stack per keyframe
- **Character library poster** (one sheet, 24 cards, every recurring element) as reference #1, plus 1–2 style paintings, plus the specific model sheets the shot needs.
- **The user's master style bible**, condensed verbatim into STYLE: selective realism, scale dissonance, broken perspective, fewer elements.
- **Anchor frame for the location** ("same place, NEW framing", otherwise it copies the composition: c10 = c11).
- **References are forces here too** (section 6): crop single panels for objects, and name both props when a reference resembles another one in the frame. A flare edit of BERLOGA 3 c26's start frame dropped the mother's moth icon, which its keep-list left out, and painted a second music box from the attached sheet in its place (no h3 reference was involved). The redo kept the sheet, named the icon in detail and asked for exactly one music box.
- **Model sheets get fixed by whole redraws** when a panel is broken (the moth peel-off panel survived three edits). Fix props by sheet *edits* that keep the layout (mortar shell along the barrel axis).

## 13. Repair passes, parallel sessions and takes
- **One writer per project folder.** A parallel session either works in a sibling handoff dir or takes a lock file listing the paths it will write; every session checks the lock before any write. The c18 collision happened when a second session wrote into berloga3 during its repair pass.
- **A sibling handoff dir** (`<name>_handoff/`) keeps its own keyframes, clips and docs plus a "Ready to merge" list that names each shot and the files to copy. Copy the parent's `bibles/bible.md` into it: `fix.py` reads costume marks from the working dir and warns when it finds none, and only `plate_refs.py` passes the parent dir to the lint.
- **Install a repair as a version:** move the old clips to `clips/superseded_vN/`, record each source's sha256 in `docs/sources_vN.json`, and prove with a frame match that the shots you kept are byte-for-byte the accepted ones.
- **One parameterised encode script** (`encode.py --version N`) instead of `encode_v2.py`, `encode_v3.py`, `encode_v4.py`.
- **Write `docs/REPAIR_vN.md` and commit** at every encoded version: what changed, why, which user note it answers.
- **Takes:** keep storyboard-to-video's per-shot `takes[]` ledger in `project.json` {path, sha256, status: candidate|rejected|approved_locked, user_note, source_project}; move rejected files to `clips/rejected/`. Mark a take the user approved, or one you borrow from an earlier film, `approved_locked`: regeneration adds candidates and never replaces it. Audits rank takes; the user decides (Stas, 2026-10-04: "c32_qa2.mp4 this version was actually good").
- **Feedback checklist:** user notes that arrive mid-run go into one checklist (`docs/PENDING_USER_FEEDBACK_<date>.md`), and each version closes or defers every item by name. BERLOGA 3's list was never closed.
- **Start every redo with an inventory** of accepted clips from earlier attempts and decide per shot: reuse, borrow, or regenerate.
- **Borrowing clips across productions:** a clip from an earlier film of the same world can drop straight in (BERLOGA v1 b34 for the blood-Khokhloma shot). To *mix* an old clip's idea with the new look, pass a frame of it as "an idea reference: take its idea, not its look", next to the current sheets (winged churches from v1 b40 + the angel's single-feather wings from the world sheet).
- **Budget:** about 3 rolls per repaired plate and 2 per insert (section 17).

## 14. Process lessons
- **Wait loops:** `while pgrep -f "tools/pool.py"` matches its own shell command line and never exits, and `^python3` never matches because the process shows the resolved Python binary path. Wait on the PID (`while kill -0 $PID`) or a done-file. The same loop hung again later in BERLOGA 3 (v4 to v22) after this rule existed: copy the PID pattern, don't retype the loop.
- **Two pools must not overlap.** When a second pool regenerates some IDs, give the first a SKIP list (`clips/SKIP`) so it doesn't render the same shots with the outdated design.
- **Stop on auth and balance errors.** BERLOGA 2 burned 45 retries on an exhausted fal balance. `pool.py` checks keys and Replicate auth first, runs one canary, and stops the whole pool on 401/402/403 and balance errors.
- **Log every call twice.** `rep.py` and `fal.py` write a `submitted` record right after submit and a `final` record at the end. The runners keep ints and lists in the logged inputs (the old `<file>` placeholder cost 116 h3 jobs their durations), drop data: URIs, and log each prompt as a sha256 plus the path of the `.in.json` that holds it.
- **Fire-keyword false positives:** strip "flame-shaped" and "blazing" before testing a shot for fire, or the fire clause adds flames to fire-free shots.
- **Run a QA gate per shot before the edit.** BERLOGA 2 failed critique: a successful generation went straight into the cut even when the action didn't happen. Check the plate's start, middle and last frames against the action criteria.
- **One main action per clip**; trim static holds.
- **Keep oil, drop cut-out:** the cut-out/appliqué style produced AI deformation, not puppet motion. If you want real hinged cut-out motion, animate it deterministically in code instead.
- **Stale style words** in actions ("cut-out trees") leak into motion prompts. Grep the shot data when the style changes.
- **Moderation and prompt facts:** Lyria refuses artist names; gpt-image refuses minors in full-body turnarounds; h3 dislikes violent verbs.

## 15. Vertical 9:16 (after the 16:9 cut is final)
Stas's bar: "don't lose composition and characters". A plain 9:16 crop keeps 31.6% of the width, and that loses both.
1. **Plan (both paths):** `scripts/vertical_plan.py <frames> docs/vertical_plan.json` splits the cut into edit segments (montage cuts override shots). For each segment's first and last frame, Gemini 2.5 Flash returns the subject span and a focus point, faces first.
2. **Default (BERLOGA 3 v20 to v22): a wide window plus outpainting.**
   - `scripts/reframe916.py plan`, then `all` (prep, run, conform): it keeps a 62.5%-wide window centred by the plan, eased within each segment, and sends clips of at most 9.5 s, cut on hard cuts, to `luma/reframe-video` (Replicate, $0.06/s, 720p out, 10 s per call at most). Luma paints the sky above and the ground below. BERLOGA 3 took 26 clips, about $12.
   - Describe only the ground and sky in its prompt and name no single object: the first prompt named the moon, and Luma painted a moon into every sky (six clips re-ran without it).
   - Conform each result to its exact frame range and upscale to 1080×1920, then paint it with the same painter at `DRYBRUSH_SIZE=1080x1920` (section 7, step 2), which hides the upscale, and grade it like the 16:9.
3. **Free fallback: pan-and-scan of the finished frames** (BERLOGA 3 v19, about 2 minutes plus one render). `scripts/vertical_panscan.js` moves a 0.316-wide window by the plan: it follows the subject when it fits, otherwise holds the focus point, with smoothstep pans capped at 0.22 of the width per second. Stas called the result "not ideal": the narrow window drops characters from wide group shots. Hold on faces rather than sweeping: the first version swept edge to edge and landed between the bears (a trike's nose, the edge of a hat).
4. **Per-shot recompose,** for a shot where neither path keeps the faces: edit the approved start frame (and the end frame of an `end_state_change` shot) to 9:16 with flare or sunburst ("same characters and poses, extend sky and ground, stack vertically"), check it against its 16:9 source, then animate it with h3-max on the same motion prompt (`vertical.js` places it). The old estimate for a whole film done this way: about 60% of shots regenerated, at about 0.6× of the main cut's plate cost.
5. **Re-lay effects and typography** for 9:16 in the renderer; never crop text.

## 16. Delivery
- **Encode:** H.264 `yuv420p` tv-range BT.709 faststart, a master and a web copy, the song unaltered, for both 16:9 and 9:16 (section 15). BERLOGA 3's final set: `final/BERLOGA3_v22_graded_1080p_{master,web}.mp4` and `final/BERLOGA3_v22_graded_9x16_{master,web}.mp4`.
- **Gates:** draft → render_ready → batch_ready → delivery. Approvals are scope-hashed, and evidence frames are PNG. Re-bind the approvals after any prompt change and prove the shot prompts are unchanged when only the assembly changed.
- **Then archive** (section 19).

## 17. Cost and time
Count calls with `"event": "final"` in `jobs/jobs.jsonl` (older logs carry one line per call). GENIUS / SICK / BOTH and LATEST / OUTDATED / BOTH: `PLAYBOOK_v1.md` section 9.

| Film | Logged calls | Mix | Note |
|---|---|---|---|
| BERLOGA v1 | 198 | 146 sunburst frames, 43 h3 plates, 4 OmniHuman | 4 failed |
| BERLOGA 2 | 347 | 291 sunburst, 34 h3-max, 18 h3 | 120 failed, mostly "Prediction interrupted" (PA) |
| BERLOGA 3 | 490 (292 in `berloga3/`, 198 in the parent handoff) | 230 sunburst, 102 h3-max, 98 h3, 60 flare | through 2026-10-04; the Oct 5 finish (restyle pilots, Luma reframe) is not counted |

Budget about 3 rolls per repaired plate and 2 per insert, and stop to rethink the prompt (section 6) before a fourth.

Finishing prices (BERLOGA 3, 198 s): the painter and the grade run locally for free (about 30 minutes of 13 CPU workers); `luma/reframe-video` costs $0.06/s, about $12 for the film; Runway Aleph 2 costs about $0.37/s and lost (section 7). The job log records no dollars per call, so read prices live before a batch.

## 18. Mistakes this skill already prevents
| Mistake (seen) | Rule |
|---|---|
| Moth / samovar / bottle / hats drifted shot to shot | per-object model sheets + rule blocks |
| Bears appeared in "empty" landscapes | scale canon only with cast; NO-cast clause in image prompts; cast-free exemplars |
| Icon on the wall vs on the rug | location anchors as Image 1 |
| A child bear driving | SEATING rule |
| The vehicle changed shape between shots | a dedicated vehicle MODEL sheet (5 angles, off-model riders masked out) + TRIKE rule listing its countable parts (e.g. exactly three exhausts) |
| Lying bears read as flat rugs with floating heads | ANATOMY rule; restage sleeping or lying poses as slumped sitting |
| Samovar redesigned per scene | object model sheet in every format it appears in (object, fuel tank, weapon) |
| Snow before the ending | SEASON rule |
| Realistic fire mid-clip | fire language repeated in the motion prompt |
| A church spire instead of onion domes | CHURCH rule |
| The wrong object flew in an end frame; pinned end frames morphed | start frame only; an end frame only for an in-place state change, as an edit of the start frame, measured first |
| Named forbidden things appeared (fireworks, stars, lit windows) | positive invariants + `prompt_lint.py` |
| Beat strobes read as cuts | flashes from plate events |
| 45 retries on an empty balance | `pool.py` preflight, canary and fatal stop |
| One hung job blocked a batch for 25 minutes | rolling pool + watchdog |
| Lip-sync looked bad | off by default |
| Labels covering faces; ♥ rendered as boxes (text films) | face-exclusion zones; fontTools glyph check |
| Monotonous coverage (40 of 42 shots at eye level) | `shot_audit.py`, re-angled start frames, renderer pans and pull-outs |
| Cuts landed off the hits | `audio_peaks.py` hit map; snap to the strongest hit within ±0.15 s |
| Inserts with "not our bears" | inserts start from crops of approved frames and sheet panels |
| A composed reference copied into a plate | design references only |
| Restyle models softened or changed the film | local dry-brush painter v4 (section 7) |
| Judges optimised the paint away (v21) | the user picks the look on full-size frames; metrics guard only |
| Luma painted a moon into every sky | name no single object in an outpaint prompt |
| Narrow 9:16 window lost characters | 62.5% window plus outpaint (section 15) |
| 91 stale frames on a near-full disk | mtime marker and a count of older frames after each render |
| Music drops for the cut | the song stays unaltered |

## 19. Archive and cleanup at the end of a production
Run this once the deliverables pass section 7, step 6, and the user has signed off. Frame sequences and takes fill the disk: BERLOGA 3's near-full disk is how 91 stale frames got into a render.

**Keep:**
- the final deliverables (BERLOGA 3: the four `final/BERLOGA3_v22_graded_*` files)
- the song (`source/SONG_CANONICAL.*`) and its sha256
- refs (`source/refs/`) and bibles (`bibles/`: sheets, `STYLE.txt`, `bible.md`, overlays)
- keyframes: the approved start frames (and end frames of `end_state_change` shots)
- docs (`docs/`: `shots.json`, `montage.json`, motion and override files, plate plans, `audio_peaks.json`, `vertical_plan.json`, `REPAIR_vN.md`, `sources_vN.json`, audit JSON) and the job log
- tools (`tools/`, `render/*.js`, `paint/*.py` with the palette JSON)
- the installed plate clips: every clip the final cut plays, with its `.in.json`. A clip borrowed from a sibling production (BERLOGA v1's `b25_h3`, BERLOGA 2's `c36`) counts too: keep it in its home folder or copy it in before you clean that folder.

**Delete:**
- rendered frame sequences (`render/frames*`, clean, painted and 9:16 frame dirs)
- extracted plate frames (`frames/<id>/`)
- rejected and superseded takes (`clips/rejected/`, `clips/superseded_vN/`, `keyframes/superseded_*`, `*_orig.jpg`)
- restyle pilots (Aleph, Omni, Kling O1, Luma Modify outputs and their chunk folders)
- QA contact sheets and boards (their JSON verdicts stay in docs)
- caches: `__pycache__`, numba cache dirs, the painter's `canvas_*.npy` and `ground_*.npy`, `jobs/fal_uploads.json` (its URLs expire), the reframe chunk folders

**Why:** code rebuilds everything deleted from what is kept. The renderer rebuilds frames from the plates and docs, the painter rebuilds painted frames from the clean frames and the palette, and caches rebuild on first run. Two edge cases: the Luma reframe clips cost money to rebuild (about $12 for BERLOGA 3), so delete them after the 9:16 deliverable passes verification; and earlier encoded versions (v2 to v21 here) can't be rebuilt once the docs moved on, so ask the user before deleting them.

**How:** list every path with its size first and total it, check the lock file (section 13) so no other session is writing there, then delete. Afterwards, decode the deliverables again and check the installed clips against the sha256 in `docs/sources_vN.json`.

## Appendix A. Measured findings (BERLOGA v1 → v2 → v3)

**Image-to-video: what works and what doesn't.**
| Approach | Result |
|---|---|
| **Start frame only + motion prompt** (v1 BERLOGA, Replicate h3) | **Best.** Real movement through time. The default. |
| Start + end frame both pinned (v2, fal h3-max) | **Morph.** When the end frame is an *edit* of the start it is nearly identical, so the model dissolves between two poses. Transient things like mid-air dirt stay frozen while the bears fall asleep. Never default to it. |
| Start + mid + end frames | Worse morphing, more cost. Dropped. |
| End frame as *reference only* | Ideal in principle, but **Replicate h3 rejects first/last frames combined with any reference media** (E006). fal h3-max accepts first frame + reference images, but rejects first frame + reference video. Use only when the end state truly differs. |
| Reference video as motion guide | fal h3-max: incompatible with a first frame. Skip. |
| Pinning the last frame | Only for real state changes the model can't infer (autumn to winter). Even then, describe it in text first. |

**Measure motion, don't eyeball it:** `motion_profile.py` gives mean frame difference per 0.5 s for each plate and flags late starts. `plate_motion.py` writes `docs/plate_plan.json`: per shot it finds the static head, the frozen tail and the active span, sets the offset past the static head at 1.0×, times the end state (frozen tail, else `end_at`), and flags plates whose end state would land after the cut even at 1.1×. The renderer plays `offset + t·k`. Don't maximise peak motion: that skips action starts.

**Style references must ride along with the start frame** (BERLOGA 3 c18/c20). Replicate h3 can't combine a first frame with reference images, so anything *revealed* during a clip (a village, sky effects) falls back to generic 3D. Use fal `minimax/h3-max/reference-to-video` with `image_url` = start frame plus `reference_image_urls` = 2 style paintings, the character library, and a sheet for the effect (e.g. Khokhloma fire). Name them "Image 1..N" in the prompt and append the full STYLE text. `scripts/plate_refs.py` does this per frame. Audit afterwards with `scripts/style_audit.py` (vision model scores mid and last frame vs start).

**Every visible entity gets its sheet, background ones too** (BERLOGA 3 c26): a parked trike in the background had no reference and deformed. `scripts/plate_refs.py` picks references from the literal frame caption plus the cast list (keywords → family, vehicle, moth/icon, props/fire, world sheets) and adds "every visible character, vehicle and prop keeps its sheet design in every frame, however small". Also run sheet-wide repaint passes (like the trike redesign) on every shot whose *frame shows* the object, not just shots where the object is in the cast list.

**Occluded anatomy next to machinery:** when a moving character uncovers another character's body, that body must already be fully painted in the start frame. Otherwise h3 invents it from whatever sits nearby: in BERLOGA 3 c24 the mother's hidden leg became a machine-gun barrel. Also remove props of absent characters (the cat's gun) from the shot.

**Reveals and uncoverings:** never hide in the start frame what the action will reveal. h3 invents the hidden part and drifts: in BERLOGA 3 c08 the samovar under the tarp inflated, flew up and the flag vanished. Show the object fully on-model, cover only a small part, and add a stillness invariant naming what may move ("ONLY the tarp, the father's arm and the headlamp light change; the trike stays parked; every object keeps its size and its place").

**Crowds that flee or move:** paint every figure in the start frame facing the direction it will travel, mid-stride. Pin the direction in the motion prompt as well: "they run forward in the direction they face; every step carries them further from the trike". Calm figures facing the threat get moved away by walking backwards (BERLOGA 3 c19).

**Witnesses must act:** when something happens to a prop or creature (the moth leaving the icon), direct how every onlooker *reacts* in the beat sheet: turn heads, lean back, follow with eyes, point, raise the object. Otherwise h3 animates only the event and the onlookers stay static (BERLOGA 3 c27). Re-state persistent states (green eyes, background fires) inside the reaction beats themselves; extreme expressions (mouths open in awe) otherwise wipe them. `docs/motion_override.json` + `plate_refs.py` swap a directed TIMELINE into the generated prompt.

**Throws, launches, shots:** the projectile starts IN the hand or barrel in the start frame, never mid-air. A mid-air object stays suspended or drifts (BERLOGA 3 c13). State the physics: "the arm swings, it leaves the paw, one short arc under gravity, it lands and disappears into the fire". For mortars, the shell leaves along the barrel's axis.

**Stylised effects that grow** (Khokhloma fire): describe growth as the ornament unfolding ("grows by unfurling more flat painted flame-leaves") and give a modest scale ("about twice"). "Three times taller" pushed h3 into realistic flame tongues.

**Keyframe composition for action:** compose the start as the *beginning* of the action, with room for it to happen (trike on the left third with intact houses ahead), never the mid-point.

**Push-ins you didn't ask for** (BERLOGA 3 c24/c25): a close-up reference image of one object (the music box) pulls h3-max into a push-in on that object, and so do leftover words like "pushes in a little", "lifts it closer" or "softens into a smile" (that one gave a grin). When the object is already painted in the start frame, drop its reference (`"noref"` in `motion_override.json`), lock the camera ("tripod; the framing stays fixed; the whole subject stays in frame") and let `prompt_lint.py` catch camera words on the locked shot; grep for expression words yourself.

**Dressing and props that wait in the room** (c02/c04): hats hung on pegs in a sleep shot got teleported onto the sleepers after 3 s, and one 10 s take of sleep → wake → dress grew bagels from nowhere. Split dressing into short sub-shots, one item per lyric phrase (bagel bandolier on "Конфетки-бараночки", shawl on "Прощанье-славяночки"), and cut each plate before it drifts. New sub-shots carry full prompts in `docs/motion_new.json`. Keep characters who must not change out of the start frame: a half-visible mother at the frame edge picked up the father's bagels. Re-state "eyes open and glowing" inside the beat where something passes over the face.

## Changelog
- **2.2.2 (2026-12-24):** Setup steps, and the list of BERLOGA content to replace. `rep.py` and `fal.py` create `jobs/`, survive a dropped poll and exit 1 on failure; the Replicate watchdog now cancels the job. `kf.py` passes HTTP errors to `pool.py`, so the pool stops on an empty balance. The JS renderers work in paths with spaces, and `render_finish.js` takes its length from `docs/shots.json`. `board.py` runs again. `fix.py` keeps every backup and no longer needs macOS.
- **2.2.1 (2026-12-23):** Scripts resolve paths from the home folder instead of one user's absolute path; `fal.py` uses the environment's Python. Setup text names the validator path and `REVIEWER`.
- **2.2.0 (2026-10-05):** BERLOGA 3 v4 to v22. Section 7 is now the finishing pipeline in order (clean render, painter v4, grade, 9:16, encode, verify), with the v5 painter, video restyle models and the judged look-dev marked as rejected. The song stays unaltered (music drops rejected). 9:16 defaults to the 62.5% window plus Luma outpaint; pan-and-scan is the free fallback. Montage cuts snap to measured hits (the beat grid lagged, not led). Inserts start from crops of approved frames. New section 19, archive and cleanup. The script table lists the finishing scripts; the fal reference rules and frames on twos moved into section 5.
- **2.1.1 (2026-10-04):** `storyboard.py` writes `framing` at the top level of each `project.json` shot, where the storyboard-to-video validator reads it.
