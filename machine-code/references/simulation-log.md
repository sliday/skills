# A program whose feel is the goal: a simulation log

A kernel has an oracle and a stopwatch. "Make it feel soft" has neither, and a simulation answers each change with chaos. This is an assessment of one such job: soft bodies of 4096 particles in a closed box, first stiff, then more fluid, then slowly flowing into the empty spaces, under one hard rule from the user: colours never mix. The program is not in this skill; the method is. M4 Max, macOS 26.6.2, December 2026.

## Result

| | before the slow flow | after |
|---|---|---|
| Holes in a fixed pile of 12 bodies, mean of 24 piles | 6.9 at 5 s, 5.5 from 20 s on, for ever | 4.0 at 5 s, 2.7 at 10 s, 2.1 at 30 s |
| Particles in a foreign cell, worst frame of 251,767 in the real program | not compared | 2 |
| Physics per display frame, by hand against clang `-O3` | not compared | 196 to 202 against 383 to 385 µs, 1.9x, bit for bit equal |
| Live window | | 119.2 ticks per second |

Gaps narrower than a cell remain. Drawing costs up to 10% more per frame than for the stiff bodies.

## The order to work in

1. **Model in C first, bit-exact.** One file of plain C is the design, the oracle and the rival. Compile it with `-ffp-contract=off` and write each `a*b+c` in the order that the vector code will use. Tune there: a variant builds in seconds, and hand code that you retune by hand drifts away from its oracle.
2. **Make the user's rule a meter.** "Mixing is not allowed" became: particles nearer than .35 cell to the centre of a cell of another colour, counted in each frame, and a test that fails above a limit. "Fills the empty spaces" became: area under the surface that no particle covers. Write the meter before the first variant. Without it you judge pictures, and the eye agrees with what you hoped.
3. **Isolate the question.** One effect, one fixed scene, one curve against time. See the first mistake below.
4. **Scan constants, then confirm on runs that the scan did not see.** The world is chaotic: 6 runs are noise, 40 to 60 are an answer.
5. **Port once**, when the model is final. Constants stay data, so a late change of feel is a table edit and not new code.
6. **Prove the port in three rings:** the same bits as the model over thousands of ticks; the meters on the real program, not on the model; real keys through the real window.
7. **Look at a strip of pictures** from the real binary, old above new. Meters miss what nobody thought to count.

## What went wrong, and the price

| What I did | What it cost | What to do |
|---|---|---|
| Measured holes inside full runs. New bodies make new holes as fast as old ones fill, so each variant read about 7% | About 30 variants scanned with a meter that could not tell them apart | The fixed pile gave a clear curve in its first run. If two variants that differ by 4x in one constant read the same, stop: the experiment is wrong, not the constants |
| Looked at pictures and believed that the bodies filled the gaps | One wrong conclusion; the meter said 10.1% to 7.8% | Say "it works" from a number. Use the picture to find what to measure |
| Turned knobs when the flow mixed colours (worst frame 13) | Several rounds without progress | Print the event: which frame, which two bodies, how near, which rule moved them. Cause found at once: the shape memory pulled wedged cells together harder than the keep-apart rule pushed |
| Made the springs softer alone, because "fluid" sounds like soft | Broke the mixing rule | Softness needs two partners: a longer keep-apart range and more damping |
| Added a sideways-spread rule and a sand rule on a hunch | Code, constants, two more dimensions to scan | Both gained nothing in the fixed pile. Removed. Each rule must move the meter or go |
| Compared two versions one after the other on a busy machine | Absolute times moved with the load, and so did the ratio | Interleave the rivals in one process, as `mc race` does |

## Traps of a bit-exact float port

- **-0.0.** `-h * x` gives -0.0 in C where a static table holds +0. Equal in value, unequal in bits. Compute both ends the same way, here `(a - b) * .5`.
- **A refactor with the feature off must change no bit.** First move the data (static table to per-body table) with the old constants and compare. Then turn the feature on. Two changes at once leave you with a difference and two suspects.
- **A test that passes the first time proves nothing yet.** Three planted bugs: two were caught in round 0; the third (`b.pl` for `b.gt` at zero) changed no result, because it moves by 0. Check why a planted bug survives before you blame the test.
- **Tests lean on behaviour.** "Add bodies until the box is full" worked until the bodies flowed and the box did not fill. Set the state that you want to test.
- Order of updates is part of the result. Gauss-Seidel style code (read what the last pair wrote) cannot be widened over pairs that share a body. Widen inside a body, or colour the pairs, and do it in the model too.

## What carried over from kernels

The layout gave the speed again. A cell is 4x4 particles, so its x values are four registers and need no gather. Bodies are bits: 64 at most, one x register holds any set of them, and the flood fill over joined bodies is `rbit`, `clz`, `and`, `orr`. Near pairs come from a counting sort into a grid and stay good for 4 substeps. The slow flow runs once per display tick and not in each substep, because it moves .0015 cell per tick: slow effects belong in the slow loop.

## Do this first next time

1. Write the hard rule as a meter with a limit.
2. Write the smallest scene in which the wanted effect is the only thing that happens, and its curve.
3. Write the event printer for a broken rule.
4. Only then change a constant.

In this job these three tools came after about half of the variants. They are 15 to 80 lines of C each.
