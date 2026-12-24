#!/usr/bin/env bash
# ux-ui-ia grid audit: flag px values off the 8px grid (4px half-step allowed).
# Usage: grid-audit.sh <file-or-dir> [...]
# Rules (per CSS property, not per line):
#   - 0px, 1px, 2px allowed anywhere (hairlines, borders)
#   - margins/padding/gap/sizes: n % 4 == 0 allowed (4 8 12 16 24 ...)
#   - font-size: checked against type set {12,14,16,18,20,24,30,36,48,60,72}
#   - line-height, letter-spacing: never flagged (readability beats grid)
#   - media-query breakpoints and full-round radii (999px and up): never flagged
#   - a token definition whose line has a comment with "exception": allowed
# Reads CSS, quoted JSX style values and Tailwind arbitrary values (p-[13px]).
# Exit 0 when clean, 1 when violations found, 2 when there was nothing to audit.
set -u
python3 - "$@" <<'PY'
import re, sys, os

TYPE_SET = {12, 14, 16, 18, 20, 24, 30, 36, 48, 60, 72}
SKIP = ("line-height", "letter-spacing")
EXTS = (".css", ".scss", ".less", ".html", ".jsx", ".tsx", ".vue", ".svelte")
DECL = re.compile(r'([a-zA-Z$@-][\w-]*)["\']?\s*:\s*["\'`]?([^;:"\'`{}<>]+)')
TAILWIND = re.compile(r'(?<![\w-])-?([a-z][a-z-]*)-\[-?(\d+(?:\.\d+)?)px\]')
QUERY = re.compile(r'\(\s*(?:min-|max-)?(?:width|height)\s*:[^)]*\)')
EXCEPTION = re.compile(r'^\s*(?:--|\$|@)[\w-]+\s*:.*(?:/\*|//).*exception.*$', re.I | re.M)
PX = re.compile(r'(\d+(?:\.\d+)?)px')
DATA_URI = re.compile(r'''"data:[^"]*"|'data:[^']*'|url\(data:[^)]*\)''')

COMMENT = re.compile(r'/\*.*?\*/|<!--.*?-->|(?<!\S)//[^\n]*', re.DOTALL)

def blank(pattern, text):
    # overwrite matches with spaces, keep newlines so line numbers stay correct
    return pattern.sub(lambda m: re.sub(r'[^\n]', ' ', m.group(0)), text)

def files(targets):
    for t in targets:
        if os.path.isdir(t):
            for root, dirs, names in os.walk(t):
                dirs[:] = [d for d in dirs if d != "node_modules" and not d.startswith(".")]
                for n in names:
                    if n.endswith(EXTS):
                        yield os.path.join(root, n)
        else:
            yield t

def check(p, raw):
    v = float(raw)
    if "font-size" in p or p == "font" or p.startswith("--text-"):
        if v not in TYPE_SET:
            return f"font-size {raw}px (not in type set 12/14/16/18/20/24/30/36/48/60/72)"
    elif v in (0, 1, 2) or ("radius" in p and v >= 999):
        return None
    elif v != int(v):
        return f"{p} {raw}px (fractional, off-grid)"
    elif int(v) % 4 != 0:
        return f"{p} {raw}px (off 8px grid)"

violations = []
audited = failed = 0
for f in files(sys.argv[1:]):
    try:
        text = open(f, encoding="utf-8", errors="replace").read()
    except OSError as exc:
        print(f"grid-audit: cannot read {f}: {exc.strerror}", file=sys.stderr)
        failed += 1
        continue
    audited += 1
    for pattern in (DATA_URI, EXCEPTION, COMMENT, QUERY):
        text = blank(pattern, text)
    hits = []
    for m in TAILWIND.finditer(text):
        p = m.group(1)
        if p in ("min", "max", "leading", "tracking"):
            continue
        p = {"text": "font-size", "rounded": "radius"}.get(p.split("-")[0], p)
        hits.append((m.start(), check(p, m.group(2))))
    text = blank(TAILWIND, text)
    for m in DECL.finditer(text):
        p = re.sub(r'(?<=[a-z])(?=[A-Z])', '-', m.group(1)).lower()
        if any(s in p for s in SKIP):
            continue
        value = m.group(2).split("/")[0] if p == "font" else m.group(2)
        for px in PX.finditer(value):
            hits.append((m.start(2) + px.start(), check(p, px.group(1))))
    for pos, msg in sorted((h for h in hits if h[1])):
        violations.append(f"{f}:{text.count(chr(10), 0, pos) + 1}: {msg}")

for v in violations:
    print(v)
if violations:
    print("---")
    print(f"{len(violations)} off-grid value(s). Fix to scale 4/8/12/16/24/32/48/64/96 or define a named token with an 'exception: reason' comment on its line.")
    sys.exit(1)
if failed or not audited:
    print("grid-audit: nothing audited. Usage: grid-audit.sh <file-or-dir> [...]" if not audited
          else f"grid-audit: {failed} path(s) not read", file=sys.stderr)
    sys.exit(2)
print("grid clean")
PY
