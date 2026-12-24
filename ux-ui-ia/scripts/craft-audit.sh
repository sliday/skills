#!/usr/bin/env bash
# ux-ui-ia craft audit: flag mechanical animation/craft defects.
# Usage: craft-audit.sh <file-or-dir> [...]
# Checks (see SKILL.md 5d/5e):
#   - transition: all / Tailwind transition-all  -> list exact properties
#   - scale(0) entrance                          -> start at 0.95 + opacity 0
#   - transition/animation duration >= 400ms     -> UI ceiling is 300ms
#     (ms or s; delays and infinite loops such as spinners are exempt)
#   - will-change with non-compositable props    -> transform/opacity only
# Exit 0 when clean, 1 when violations found, 2 when there was nothing to audit.
set -u
python3 - "$@" <<'PY'
import re, sys, os

EXTS = (".css", ".scss", ".less", ".html", ".jsx", ".tsx", ".vue", ".svelte")
COMMENT = re.compile(r'/\*.*?\*/|<!--.*?-->|(?<!\S)//[^\n]*', re.DOTALL)
VALUE = r'["\']?\s*:\s*["\'`]?([^;{}"\'`<>]*)'
MOTION = re.compile(r'([\w-]*(?:transition|animation)[\w-]*)' + VALUE, re.I)
TIME = re.compile(r'(?<![\w.])(\d*\.?\d+)(ms|s)\b')
SLOW = "duration >=400ms (UI ceiling 300ms; exits ~150ms)"
ALL = "transition: all (list exact properties: transform, opacity, ...)"
SIMPLE = [
    (re.compile(r'(?<![\w-])transition-all(?![\w-])'), ALL),
    (re.compile(r'(?<![\w-])duration-(?:[4-9]\d\d|\d{4,})(?![\w-])'), SLOW),
    (re.compile(r'scale\(\s*0(?:\.0+)?\s*\)'), "scale(0) start (use scale(0.95) + opacity: 0)"),
    (re.compile(r'will-?change["\']?\s*:[^;}]*(?:all|width|height|top|left|padding|background)', re.I),
     "will-change on non-compositable property (transform/opacity only)"),
]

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

violations = []
audited = failed = 0
for f in files(sys.argv[1:]):
    try:
        text = open(f, encoding="utf-8", errors="replace").read()
    except OSError as exc:
        print(f"craft-audit: cannot read {f}: {exc.strerror}", file=sys.stderr)
        failed += 1
        continue
    audited += 1
    text = COMMENT.sub(lambda m: re.sub(r'[^\n]', ' ', m.group(0)), text)
    hits = {(m.start(), msg) for rx, msg in SIMPLE for m in rx.finditer(text)}
    for m in MOTION.finditer(text):
        name, value = m.group(1).lower(), re.sub(r'\([^)]*\)', '', m.group(2))
        if "delay" in name:
            continue
        if "transition" in name and re.search(r'(?<![\w-])all(?![\w-])', value):
            hits.add((m.start(), ALL))
        for part in value.split(","):
            t = TIME.search(part)  # the first time in a layer is the duration
            if t and "infinite" not in part \
                    and float(t.group(1)) * (1000 if t.group(2) == "s" else 1) >= 400:
                hits.add((m.start(), SLOW))
    lines = text.splitlines()
    for pos, msg in sorted(hits):
        n = text.count("\n", 0, pos)
        violations.append(f"{f}:{n + 1}: {lines[n].strip()[:120]} -> {msg}")

for v in violations:
    print(v)
if violations:
    print("---")
    print("craft violations. Animate only transform/opacity/filter/clip-path; enters ease-out <=300ms from scale(0.95); exits shorter.")
    sys.exit(1)
if failed or not audited:
    print("craft-audit: nothing audited. Usage: craft-audit.sh <file-or-dir> [...]" if not audited
          else f"craft-audit: {failed} path(s) not read", file=sys.stderr)
    sys.exit(2)
print("craft clean")
PY
