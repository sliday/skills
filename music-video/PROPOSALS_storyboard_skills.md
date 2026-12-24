# Proposed improvements to story-board-reader, replicate-video and music-video

> Maintainer backlog. You don't need it to make a video.

These come from the BERLOGA 1–3 productions. The 2026-10-04 retro pass (music-video 2.1.x) applied the first batch inside this skill, and the sibling skills adopted most of it. The 2026-10-05 pass (music-video 2.2.0, after BERLOGA 3 v22) re-checked every item against the sibling files: open items come first, done items below with where each landed.

## Open

### storyboard-to-video
1. **Locked shots** (SKILL.md:185, motion prompt step 7): "LOCKED-OFF CAMERA ON A TRIPOD: the framing never changes (no zoom, no push-in)" fails music-video's `prompt_lint.py` on its negations and camera words. Use "the framing stays exactly the same from the first frame to the last". Still in place on 2026-10-05.
2. **Edit lists in the validator.** `references/sound-and-editing.md` documents `assembly.edit_list[]` and `montage_blocks[]`, but `validate_project.py` checks neither. BERLOGA 3's final cut ran 46 edit-list cuts over 73.9 of 198 s with no validator coverage: check each cut's source clip hash, window (`offset + (t1 - t0)·k` within the clip) and speed band.

### replicate-video
3. **Frames on twos** (`references/h3-quirks.md:54`): it says to skip ffmpeg `minterpolate` because it ghosted the flame-leaves in `i_spout`. BERLOGA 3 v14 and v17 dropped the duplicate frames first (`select='not(mod(n,2))'`, 12 fps), then ran `minterpolate`, and smoothed the lantern, the train approach, the ram and the scarves. Re-test the drop-first recipe on the `i_spout` flames and rewrite the note to match the result.
4. **Finishing-model notes.** Add `luma/reframe-video` ($0.06/s, 720p out, 10 s per call at most; name no single object in the prompt, or Luma paints a moon into every sky) and `runwayml/aleph-2` (prompts over 1,000 characters fail with E001; strip ICC metadata; upload with a real MIME type, not `application/octet-stream`; about $0.37/s; soft at 720p). Add fal h3-max's reference aspect-ratio limit, 0.4–2.5.

### music-video scripts (2.2.0 changed the docs only)
5. **`CLEAN=1` in `scripts/render_finish.js`**, as BERLOGA's `render.js` has it, so the painter gets frames without the fake weave and grain.
6. **Generic montage and 9:16 tools.** Copy `slopcore/berloga3_parent_handoff/tools/build_montage.py` into `scripts/` with its blocks as JSON data instead of Python lists, and take the project paths in `reframe916.py` and `vertical_plan.py` from arguments (both hardcode `berloga3`).
7. **Painter cache.** (`drybrush_v4.py` now sets a private `NUMBA_CACHE_DIR`.) Write the `canvas_*.npy` cache into the project instead of next to the script.
8. **Dollars in the job log.** `rep.py` and `fal.py` record no price, so every cost table in SKILL.md goes stale. Write the per-call price into the `final` record.
9. **`cleanup.py` for section 19.** List the delete set with sizes from the project's docs (installed clips from `sources_vN.json`, borrowed sibling clips from `montage.json` and `shots.json`), print the total, and delete only on a flag.

## Done

### storyboard-to-video
- **Physical handoffs** (`positions`, `held_props`, `prop_states`, `wardrobe`, `eye_state`), done in both: music-video's `storyboard.py` writes them and generates the handoff text; the validator requires them in `assembly.continuity_keys` from `render_ready` on (`PHYSICAL_CONTINUITY_KEYS`) and compares `state_out` with the next `state_in` at every cut.
- **Story-time prop states** (the icon full before c27, empty after), done in both: music-video's `rules()` (ICON STATE by `t0`); storyboard-to-video's story-time rule.
- **Board rendering** with the notes strip above each panel, done in both: `board.py`; `scripts/render_board.py`.
- **Anchor frames per location** ("same place, new framing"), done in both: music-video section 3; storyboard-to-video's physical handoffs paragraph.
- **Action-start composition,** done in both: music-video appendix A; `references/prompt-and-continuity-contract.md`.
- **Per-shot QA gate before assembly,** done in storyboard-to-video: `shots[].plate_qa`, bound to the clip's SHA-256, required at delivery.
- **Plate timing,** done on 2026-10-05 check: the validator holds `PLATE_SPEED_RANGE = (0.9, 1.1)`, and SKILL.md's plate-timing paragraph plays from the head at 1.0× and regenerates a plate that needs more than the band.
- **Coverage grammar,** done in both: a top-level `framing` {size, height, view} in the shot schema, with validator warnings on runs of three identical framings and on lyric sections without a close-up or detail; music-video's `storyboard.py` writes the top-level key since 2.1.1.

### replicate-video
- **First frame only,** the E006 rule and the fal input combinations, done in both: music-video section 4 and `END_STATE_CHANGE`; `h3-quirks.md`.
- **Literal caption grounding,** revised in both: the short default keeps only the 1–2 caption sentences the beats touch; the full caption stays in the long recipe.
- **Vehicle and tracking parallax wording,** done in both: music-video section 6; `h3-quirks.md`.
- **Positive invariants,** done in both: `prompt_lint.py`; `h3-quirks.md`.
- **GPT Image 2.5 roles** (sunburst for keyframes and sheets, flare for repairs with a keep-list), done in both: `fix.py`; `image-generation.md`.
- **Short-prompt baseline,** done on 2026-10-05 check: SKILL.md now says four of BERLOGA v1's five reused clips ran on 21–29 words.

### music-video
- **Variable shot lengths** on the 1/3/5/10/12 s grid (`grid_dur`, read by `motion.py`). The grid is fal's; Replicate h3 takes 4–15 whole seconds.
- **Montage blocks** on the loudness curve, played by the renderer from `docs/montage.json` and cut on measured hits (`audio_peaks.py`).
- **Finishing pipeline, 9:16 default and archive rules,** documented in 2.2.0 (sections 7, 15 and 19).
