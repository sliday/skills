# Tests

`tests/run_all.sh` runs everything (3 to 4 minutes on an idle Mac, up to 20 on a loaded one; `run_all.sh quick` runs only the suites that measure no time). Each `test_*.sh` runs alone with no arguments and exits non-zero on a failure. A missing tool or platform is a SKIP, never a pass.

- Each check that says "ok" needs a twin that must fail: a wrong word, a clobbered x19, a one-byte over-read. Match the error text, not only the exit code: a broken container also exits non-zero.
- Timing tests assert ratios and ranges in cycles, never nanoseconds: the P-core clock moves between 2 and 4.4 GHz under load.
- A number in `references/` was measured on the chip and OS beside it, or it is marked `[not run here]`.
- `common.py` holds what commands share: `host`, `sh`, `die` (name the fix, exit 2), `assemble`, `disassemble`, `cache_dir`. A new command is one file, `scripts/mclib/cmd_NAME.py`, with `HELP` and `main(argv)`.
- Python 3.9, standard library only.
