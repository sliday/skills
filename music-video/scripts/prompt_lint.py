#!/usr/bin/env python3
"""prompt_lint.py [docs/motion.json] [ids] -- pre-send lint for motion prompts; plate_refs.py and plate.py call it before every submit.
Flags three things that cost BERLOGA 3 regenerations:
  neg      never/no/without lists and other negations: naming a thing primes it (c20 fireworks, c39 stars, c41 lit windows)
  retired  cast and props marked "retired" in bibles/bible.md (table rows "| id | Retired ..." and items "- **id (retired ...)**")
  camera   camera verbs on a LOCKED shot (c24/c25 push-ins); a shot is locked by "locked": true in docs/motion_extra.json or by "tripod"/"locked-off" in its text.
           Words that also name things or character actions (pans, tracks, tilts, pulls out) count only when "camera" sits at most three words before them.
The callers refuse a flagged prompt unless you pass --allow. Per-shot exceptions list the flagged word, not a phrase: "lint_allow": ["winged"] in docs/motion_override.json.
A handoff dir without bibles/bible.md or docs/motion_extra.json falls back to the parent project's (the base the caller passes) and warns when it finds neither."""
import re, os, json, sys
NEG = re.compile(r"\b(never|without|nobody|nothing|neither|nor|not|\w+n't|no\s+[a-z][\w'-]*)\b", re.I)
CAM = re.compile(r"\b(push(?:es|ing|ed)?[- ]in|pull-(?:back|out)|zoom\w*|panning|panned|pan(?:s|ning)?\s+(?:left|right|across)|tilt(?:s|ing|ed)?\s+(?:up|down)|dolly\w*|tracking|track(?:s|ed)?\s+(?:left|right|alongside)|crane\w*|orbit\w*|truck(?:s|ing)?\s+(?:left|right)"
                 r"|closer(?!\s+together)(?!\s+to\s+(?:the|a|an|his|her|its|their)\s+(?!camera|viewer|lens)\w))\b", re.I)  # "lifts it closer" pushed c24 in; "closer to the door" is a character move
CAM_SUBJ = re.compile(r"\bcamera\b(?:\W+\w+){0,3}?\W+(pans?|tracks?|tilts?|pulls?\s+(?:back|out)|moves?\s+(?:in|closer|forward)|rises|drops|swings?|follows?)\b", re.I)  # tyre tracks, cooking pans, roots pulling out stay clean
def jload(p): return json.load(open(p)) if os.path.exists(p) else {}
WARNED = set()
def warn_once(msg):
    if msg not in WARNED: WARNED.add(msg); print("WARN " + msg, flush=True)
def retired_terms(path="bibles/bible.md", base=""):
    terms = set()
    if not os.path.exists(path) and base and os.path.exists(os.path.join(base, path)): path = os.path.join(base, path)
    if not os.path.exists(path): warn_once(f"no {path} here{' or in ' + base if base else ''}: the retired cast and props check is off"); return terms
    for line in open(path, encoding="utf-8"):
        if "retired" not in line.lower(): continue
        m = re.match(r"\s*\|\s*([\w-]+)\s*\|", line) or re.match(r"\s*[-*]\s*\*\*([\w-]+)", line)
        if m: t = m.group(1).lower(); terms |= {t, t.replace("_", " "), t.replace("_", "-")}
    return terms
def is_locked(sid, text, base=""):
    x = {**(jload(os.path.join(base, "docs/motion_extra.json")) if base else {}), **jload("docs/motion_extra.json")}
    return bool(x.get(sid, {}).get("locked")) or bool(re.search(r"locked-off|tripod", text, re.I))
def lint(prompt, locked=False, retired=(), allow=()):
    allow = {a.lower() for a in allow}; hits = []
    def add(kind, m, g=0):
        if m.group(g).lower() not in allow: hits.append((kind, m.group(g), prompt[max(0, m.start(g) - 40):m.end(g) + 40].replace("\n", " ")))
    for m in NEG.finditer(prompt): add("neg", m)
    for t in retired:
        for m in re.finditer(r"\b" + re.escape(t) + r"\b", prompt, re.I): add("retired", m)
    if locked:
        spans = [m.span() for m in CAM.finditer(prompt)]
        for m in CAM.finditer(prompt): add("camera", m)
        for m in CAM_SUBJ.finditer(prompt):
            if not any(a <= m.start(1) < z for a, z in spans): add("camera", m, 1)
    return hits
def check(sid, prompt, allow_flag=False, extra_text="", style="", base=""):
    """Lint one prompt (minus the verbatim STYLE bible text) and print the hits. Returns True when it may be sent.
    base: the parent project dir, read when the working dir (a handoff dir) lacks bibles/bible.md or docs/motion_extra.json."""
    allow = jload("docs/motion_override.json").get(sid, {}).get("lint_allow", [])
    body = prompt.replace(style, " ") if style else prompt
    hits = lint(body, is_locked(sid, body + " " + extra_text, base), retired_terms(base=base), allow)
    for kind, hit, ctx in hits: print(f"LINT {sid} {kind}: '{hit}' in ...{ctx}...", flush=True)
    if hits and not allow_flag: print(json.dumps({"id": sid, "status": "lint_refused", "hits": len(hits)}), flush=True); return False
    return True
def warn_style(style, src="bibles/STYLE.txt"):  # the user's style bible goes in verbatim: warn, never block
    h = [m.group(0) for m in NEG.finditer(style)]
    if h: print(f"WARN {src} carries {len(h)} negations ({', '.join(sorted(set(h))[:8])}); ask the user before rewriting it positively", flush=True)
if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1].endswith(".json") else "docs/motion.json"
    M = json.load(open(src)); ids = [a for a in sys.argv[1:] if not a.endswith(".json") and not a.startswith("--")] or list(M)
    bad = [sid for sid in ids if not check(sid, M[sid]["prompt"])]
    print(f"{len(ids) - len(bad)} clean, {len(bad)} flagged: {' '.join(bad)}"); sys.exit(1 if bad else 0)
