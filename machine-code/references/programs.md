# A whole program in assembly

Read this when the job is an app or a tool with many routines, not one hot loop. It comes from an editor of 12,900 lines, built by four agents: no kernel was slow, and both data-loss bugs sat in the file code.

## Order of work

1. **Contracts, before the first routine.** Decide which registers the whole file shares and write it at the top. State the results and the damage of each routine that breaks the plain ABI. `mc lint` then enforces them at each return and each call:

   ```asm
   // lint: global x19-x28            private routines of this file share these
   // lint: returns x0, x2, flags     above a label: the FULL list of its results
   // lint: clobbers x0-x9            above a label: it changes nothing else
   // lint: takes x9                  above a label: the caller sets it
   // lint: noreturn                  above a label. For one in another file: `lint: noreturn _die`
   ```

   Code that exists already: `mc lint --contracts f.s` prints the lines it would need. Read each one before you paste it. A contract that describes a bug silences it.
2. **Lint baseline on day one.** `mc lint -I DIR *.s --save base.txt`, then `--baseline base.txt` after each edit. Aim for an empty baseline. If you ever pipe lint through `grep` to make it bearable, stop and write contracts: on that editor 112 reports hid whatever was real.
3. **The driver, before the parser.** See below.
4. **Start from what runs:** `mc new cli`, `mc new doc` (text editor in a bundle, safe save, its own hostile-text test), `mc new window` (120 Hz pixels).
5. **Write**, one routine at a time: assemble, lint, driver.
6. **Then speed.** Sample the finished program, take the hottest routine, and only now go to `mc rival`, `mc floor`, `mc race`. That editor skipped this step and ended 3.3% faster than a high-level rewrite.

## A driver for output of any size

A parser, a decoder or a formatter against its original. Two ways:

- `mc race` can do it when the routine has a C signature and a bound on its output: `"u64 (out u8 d[4*n+16] valid ret, in u8 s[n], size n)"`. Only the first `ret` elements must match. You get guard pages, canaries and the ABI check with it. `--gen G.c` makes input that looks like your format.
- Else give the program a headless mode that reads stdin and writes the result, and compare it with the original on fixtures and on random input. Print the seed, and cut a failing input down before you read code.

Random bytes rarely reach deep code. Build input from the tokens of the format, joined at random, and cut some in the middle. Then plant bugs: on that parser 4 of the first 9 passed, and 3 of those showed limits that nobody had tested (depth, length, a full table).

## Hostile text

Put each of these through load and save, and ask for the same bytes back:

empty; no newline at the end; CRLF; mixed line ends, with a lone CR; a byte order mark; a NUL byte; U+2028 and U+2029; combining accents (no normalisation); emoji joined with U+200D; one line of 5 MB. In the editor: half a surrogate pair in the middle of the text. Refused with the old file untouched: bytes that are not UTF-8, a folder, a read-only file, a read-only folder, a full disk (`ulimit -f` plays that role).

## Save

The order in `save` of `assets/templates/doc.s`: resolve links, and refuse one that points to nothing; ask if the old file may be written; `mkstemp` in the same folder, with a short name of its own (old name plus suffix can pass the 255 bytes a name may have); `copyfile` for mode, ACL and extended attributes; write all; `fsync`; `rename`. On a failure at any step drop the copied ACL (it can forbid the delete), unlink the new file, keep the old one, keep the text in the window and say what happened. A sandboxed App Store app may not create that second file: there use `NSData writeToURL:options:error:` with the atomic option `[not run here]`.

## Errors in a program with a window

A library routine never ends the process. `exit` on "out of memory" is right in a filter and loses the user's text in an editor. Return a number, let the shell show it.

## Bundle

`mc new doc` writes `Info.plist` and a build script that makes and signs the `.app`. Double-click starts it with no arguments; files come through `application:openFile:`. Test both: `open App.app` and `open -a App.app FILE`. Then look at the menus and at each alert once: a wrong string record gives an empty one, and no headless test sees it. To hand it to other people: `ship-log.md`, "Ship to other Macs".
