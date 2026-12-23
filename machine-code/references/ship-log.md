# A whole app, many builders, shipped: a log

`simulation-log.md` covers one author tuning one simulation. This log covers a bigger job: a windowed app with its own particle physics, font, synth and overlay text in about 26,000 lines of ARM64 assembly and include files, built by a lead and up to 9 parallel builders over two days, then packed for other Macs. Only `as` and `ld` touch the app; C exists as the physics oracle and in tests.

## Result

Measured on an M4 Max, macOS 26, clang 21, 2026-12-18.

- Physics: same bytes as `ref.c` (clang -O3) after every call on 300 random worlds; 2.0x to 2.8x faster on the big kernels, 0.8x to 1.1x on one small kernel. Report the losses with the wins.
- Frames: 1.37 ms best on an M4 Max (draw bench). Binary 1.7 MB with the font and tables baked in; DMG 3.0 MB.
- Suite: physics, logic (143 checks), scripted runs, drawing, text, sound, e2e (188 faults counted at 5 sizes), app. One known failure kept visible rather than deleted.

## Many builders on one program

| Rule | Why (what broke without it) |
|---|---|
| Each file has one owner per round; the brief names the files a builder may touch | Two builders saved `draw.s` during each other's measurement; the e2e count jumped from 209 to 258 and meant nothing |
| Builders work in a copy (`build/<lane>/work`) and port to root only on the lead's "go" | A half-ported `text.s` broke the other lanes' builds |
| Freeze root before the final suite, commit and package; check file times against the suite's start | One late save landed 3 minutes before the suite; only the time stamps showed it was safe |
| Measure from a snapshot (`rsync` sources minus `build/`) while builders still edit | A snapshot that fails tells you about the snapshot: two "failures" were a missing output folder and a builder's red test written before its fix |
| Send everything a builder needs in one message | Messages reach a busy builder only when its turn ends; three short messages cost three turns |
| Tell builders to poll files and run commands in the foreground | One builder waited 3 hours on a background notice that never came |
| A builder's report is evidence to check, not approval | Several reports were accurate but stale: they crossed the lead's newer decision |
| Brief = goal, owned files, the user's words verbatim, numbered checks with limits, report length | Builders that got a limit ("e2e at most 10% above the untouched copy") stopped by themselves; builders without one polished forever |

## Look at every frame, with numbers

`--e2e DIR W H` renders the real app headless at 5+ window sizes and in every phase (start, running, paused, end). A Python checker scores each frame:

- text contrast against what is really behind it (WCAG ratio, limit 4.5);
- halo: rays cast outward from each card or glyph that meet a ring or hard edge;
- out of window, overlap between overlay parts, smallest text size, a jump between consecutive frames.

Use it as a budget, not a gate: compare the work copy with the untouched copy on the same commit, and accept a change when its count stays within a stated margin. Read the pictures of every new fault before you judge it. 250 new "halo" faults were real (an object hanging over a card edge); 50 more were rays that ended on background art, which belongs there. Narrow the check only for the second kind, and write the rule as a comment in the checker.

To count a leak, give the leaking colour a colour that cannot occur: a test build painted the sky magenta, then counted magenta pixels in the top wall row (1058 → 0).

## Turn the user's sentence into a test

| The user said | The test |
|---|---|
| "this detail should disappear, not be drawn over the edge" | pixels of the detail outside its object: 2626 → 0 |
| "this label is blinking" | lowest brightness of the word when its state drops out for 6 frames: 94% of steady |
| "this material is solid, it should not stick" | a body on a slope slides as far as before (±15%); against a wall it falls 8 units in 1 s |
| "I can't tell the resting ones from the moving ones" | radius ratio and contrast ratio of resting to moving, both under a limit |
| "things move on their own" | scripted runs: largest speed of a settled body per tick, limit .25, with the event printed (seed, time, which bodies) |

A test that passes only when the physics is wrong is the wrong test. "Both halves of a split body lie still after 1 s" failed on an overhang, where the unsupported half must fall. The right test: peak speed in the first .33 s, and rest at 4 s.

## Find a regression by ablation, then trace

Sudden jolts in scripted runs rose after two changes. The table that settled it in one round (events / largest speed):

| build | seed 1 | seed 25 |
|---|---|---|
| before | 4 / .34 | 3 / .38 |
| change A only | 4 / .34 | 3 / .38 |
| change B only | 4 / .31 | 6 / .37 |
| both | 6 / .90 | 6 / .37 |

Then trace the largest event. It was neither change: B only let more runs reach a late state, where a body that split released its stored pressure across the new face. Maxima are noisy; decide on means over 6 seeds, and quote a single run only to point at an event.

Fix at the cause, at the highest level that can do it. The first fix added grip in the physics; it passed the jolt check and broke "should not stick". The kept fix was one routine above the physics (stop both halves and clear their pressure at the split), and the physics went back to its old bytes. No speed caps.

## Ship to other Macs

1. `mc audit --baseline apple-m1`, or disassemble and grep for SME, BF16, I8MM. In a listing, `.long` words in data sections are tables, not instructions.
2. Link with `-mmacosx-version-min=14`; bundle with `Info.plist` and an icon made from the app's own `--shot`; sign ad hoc (`codesign -s - -f`).
3. Without a Developer ID, `spctl` rejects the app. Put the one-time "Privacy & Security, Open Anyway" steps (and `xattr -dr com.apple.quarantine`) in a `READ ME FIRST.txt`.
4. `hdiutil create -srcfolder DIR -fs HFS+ -format UDZO -imagekey zlib-level=9`, with the app, an `/Applications` symlink and the readme.
5. Prove the image, not the folder: attach read-only, `codesign --verify --deep --strict`, run `--shot` from the mounted copy and look at the picture.
6. Repo: ignore the scratch (`build/` was 29 GB) but un-ignore the scripts the tests need (`!build/phys/run.sh`); make each test create its own output folders; keep private research notes out.

## Shell and host traps met

- zsh does not split `$CF` into words: `clang $CF` passes one argument and fails with "invalid integral value". Write the flags out, or use an array.
- `find -newermt "-30 minutes"` fails with bfs; zsh expands `--include=*.{js,ts}` itself. Quote, or simplify.
- File times on an external volume were unreliable (one stamp lay in the future). Do not prove who wrote a file from its time stamp alone.
- Hung jobs: `mactop --headless --count 3 --format json` lists processes with state; an orphaned, stopped test binary sat for 19 hours. Stop only what you started.
- Never rewrite a running app's binary in place (see `macos-arm64.md` §4): build into a fresh folder and move it.

## What came after, and what it taught

The same core went to iPhone and iPad with no instruction changed, then to the App Store: `apple-ship.md` has that trip. Three rules come from it that hold for any program with many builders:

- **A finished lane is not done until it is in root.** A finished phone overlay sat in a scratch folder when the session ended. The next session packaged root and called the iPhone app ready; it had no overlay at all. End each session with a list of lanes whose files differ from root, and start the next one with it.
- **Derive a size from what it holds.** A card 132 px wide, a cap of 24 px, a card 640 units high: each was right on the screen it was made on, and broke on the next one. Take the width from the longest word and the height from the lines, then clamp.
- **Read the cause of a checker's fault before you repair the picture.** 37 of the faults of one iPad picture were rays that ended on the pause button, an object the checker did not know.
- A live run found what 60 frames at 6 sizes missed: a label that followed the top edge of growing content. Test what moves over time with a run, not with stills.
- Run heavy suites apart. With 7 heavy jobs at once a 120 s alarm fired in a test that passes alone; that is a fact about the load.

## Names

Name nothing after somebody else's product: not the folder, the binary, a comment or a sample. Describe a part by what it is, not by that product's term for it. Check with `grep -ri` over the repo for the product's name and its words before the first push.
