#!/bin/sh
# Docs cannot drift: each `mc CMD --flag` they name exists, each file they name exists.
here=$(cd "$(dirname "$0")/.." && pwd)
exec python3 - "$here" <<'P'
import glob, os, re, subprocess, sys
root = sys.argv[1]; bad = []; n = 0; helps = {}
def help_of(c):
    if c not in helps:
        r = subprocess.run([sys.executable, root + "/scripts/mc", c, "-h"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
        helps[c] = r.stdout if r.returncode == 0 else None
    return helps[c]
for f in [root + "/SKILL.md"] + sorted(glob.glob(root + "/references/*.md") + glob.glob(root + "/assets/templates/*.md")):
    rel, text = os.path.relpath(f, root), open(f, encoding="utf-8").read()
    for m in re.finditer(r"(?:^|[`\s/])mc ([a-z]+)\b([^`\n|]*)", text):
        cmd, rest = m.groups()
        line = text[:m.start()].count("\n") + 1
        code = text[:m.start() + 1].count("`") % 2 == 1 or text[:m.start() + 1].endswith(("`", "/"))
        if not code:
            continue
        n += 1
        h = help_of(cmd)
        if h is None:
            bad.append("%s:%d: no command `mc %s`" % (rel, line, cmd)); continue
        for fl in re.findall(r"(?<![\w-])(--[a-z][a-z0-9-]*|-[a-zA-Z])(?![\w-])", re.sub(r'"[^"]*"', "", rest).split(" -- ")[0]):
            if not re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(fl), h):
                bad.append("%s:%d: `mc %s` has no %s" % (rel, line, cmd, fl))
    for p in re.findall(r"`((?:references|assets|examples|scripts|tests)/[\w./-]+)`", text):
        n += 1
        if not os.path.exists(os.path.join(root, p)):
            bad.append("%s: names %s, which does not exist" % (rel, p))
for f in sorted(os.listdir(os.path.join(root, "references"))):    # a measured number without its machine is a rumour
    text = open(os.path.join(root, "references", f), encoding="utf-8").read()
    m = re.search(r"\d cycles|cycles per|\d(?:\.\d+)?x (?:faster|slower)", text)
    if m:
        n += 1
        if not (re.search(r"Apple M\d|M4 Max|M4\b|Zen|Xeon|not run here", text) and re.search(r"macOS \d|Linux \d|December 2026|not run here", text)):
            bad.append("references/%s: has cycle numbers (%s) but names no chip and OS or date" % (f, m.group(0)))
print("\n".join(bad)); print("docs: %d references checked, %d wrong" % (n, len(bad))); sys.exit(bool(bad))
P
