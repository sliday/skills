#!/usr/bin/env python3
"""capcheck: audit UI strings for capitalization mode and locale consistency.

Stdlib only for JSON and text. YAML needs PyYAML and degrades with a warning
when it is absent. Reads i18n files flat or nested, or newline-delimited text.

    python3 capcheck.py --detect locales/en.json
    python3 capcheck.py --mode hybrid --locale en-GB locales/en.json
    python3 capcheck.py --mode sentence --locale en-AU --json src/i18n/*.json
    cat strings.txt | python3 capcheck.py --stdin --mode title

Exit codes: 0 clean, 1 findings at error severity, 2 usage error or an input
that could not be read.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
from collections import defaultdict

# --------------------------------------------------------------------------
# Word data
# --------------------------------------------------------------------------

ARTICLES = {"a", "an", "the"}
COORD_CONJ = {"and", "but", "or", "nor", "for", "yet", "so"}
SHORT_PREPS = {"at", "by", "for", "from", "in", "into", "of", "off", "on",
               "onto", "out", "over", "to", "up", "with", "via", "per"}
LONG_PREPS = {"about", "above", "across", "after", "against", "along", "among",
              "around", "before", "behind", "below", "beneath", "beside",
              "between", "beyond", "during", "except", "inside", "outside",
              "through", "throughout", "toward", "towards", "under",
              "underneath", "until", "upon", "within", "without"}

# Verbs whose following particle stays capitalized in title case.
PARTICLE_VERBS = {"log", "sign", "set", "back", "start", "shut", "turn", "opt",
                  "check", "follow", "roll", "top", "zoom", "fill", "pick",
                  "drop", "print", "hold", "break", "look", "sync", "power"}
PARTICLES = {"in", "on", "off", "out", "up", "down", "over", "back", "through"}

ABBREVIATIONS = {"e.g.", "i.e.", "etc.", "vs.", "no.", "approx.", "min.", "max.",
                 "mr.", "mrs.", "ms.", "dr.", "prof.", "st.", "inc.", "ltd.",
                 "co.", "a.m.", "p.m.", "jan.", "feb.", "aug.", "sept.", "oct.", "nov.", "dec."}

ACRONYMS = {"API", "APIs", "CSV", "CSS", "CTA", "DNS", "FAQ", "GIF", "HTML",
            "HTTP", "HTTPS", "ID", "IDs", "JSON", "JPG", "MFA", "OK", "PDF",
            "PIN", "PNG", "QR", "SAML", "SDK", "SEO", "SMS", "SQL", "SSL",
            "SSO", "SVG", "TLS", "TOTP", "URL", "URLs", "UI", "UX", "VAT",
            "XML", "YAML", "ZIP", "AI", "IP", "OS", "PC", "TV", "USB", "GST"}

# Capitalized wherever they appear, in both case styles.
CALENDAR = {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday",
            "sunday", "january", "february", "march", "april", "may", "june",
            "july", "august", "september", "october", "november", "december"}

# ISO 639-1 codes, to tell fr.json from ui.json.
LANGUAGES = set("""aa ab ae af ak am an ar as av ay az ba be bg bh bi bm bn bo br
bs ca ce ch co cr cs cu cv cy da de dv dz ee el en eo es et eu fa ff fi fj fo fr fy
ga gd gl gn gu gv ha he hi ho hr ht hu hy hz ia id ie ig ii ik io is it iu ja jv ka
kg ki kj kk kl km kn ko kr ks ku kv kw ky la lb lg li ln lo lt lu lv mg mh mi mk ml
mn mr ms mt my na nb nd ne ng nl nn no nr nv ny oc oj om or os pa pi pl ps pt qu rm
rn ro ru rw sa sc sd se sg si sk sl sm sn so sq sr ss st su sv sw ta te tg th ti tk
tl tn to tr ts tt tw ty ug uk ur uz ve vi vo wa wo xh yi yo za zh zu fil""".split())

# Locale spelling axes. Each row maps locale -> preferred base form.
SPELLING = [
    # -or / -our
    {"en-US": "color", "en-GB": "colour", "en-CA": "colour", "en-AU": "colour", "en-NZ": "colour"},
    {"en-US": "behavior", "en-GB": "behaviour", "en-CA": "behaviour", "en-AU": "behaviour", "en-NZ": "behaviour"},
    {"en-US": "favorite", "en-GB": "favourite", "en-CA": "favourite", "en-AU": "favourite", "en-NZ": "favourite"},
    {"en-US": "honor", "en-GB": "honour", "en-CA": "honour", "en-AU": "honour", "en-NZ": "honour"},
    {"en-US": "labor", "en-GB": "labour", "en-CA": "labour", "en-AU": "labour", "en-NZ": "labour"},
    {"en-US": "neighbor", "en-GB": "neighbour", "en-CA": "neighbour", "en-AU": "neighbour", "en-NZ": "neighbour"},
    {"en-US": "flavor", "en-GB": "flavour", "en-CA": "flavour", "en-AU": "flavour", "en-NZ": "flavour"},
    # -er / -re
    {"en-US": "center", "en-GB": "centre", "en-CA": "centre", "en-AU": "centre", "en-NZ": "centre"},
    {"en-US": "theater", "en-GB": "theatre", "en-CA": "theatre", "en-AU": "theatre", "en-NZ": "theatre"},
    {"en-US": "liter", "en-GB": "litre", "en-CA": "litre", "en-AU": "litre", "en-NZ": "litre"},
    # -ize / -ise  (en-CA sides with en-US here)
    {"en-US": "organize", "en-GB": "organise", "en-CA": "organize", "en-AU": "organise", "en-NZ": "organise"},
    {"en-US": "organization", "en-GB": "organisation", "en-CA": "organization", "en-AU": "organisation", "en-NZ": "organisation"},
    {"en-US": "customize", "en-GB": "customise", "en-CA": "customize", "en-AU": "customise", "en-NZ": "customise"},
    {"en-US": "personalize", "en-GB": "personalise", "en-CA": "personalize", "en-AU": "personalise", "en-NZ": "personalise"},
    {"en-US": "authorize", "en-GB": "authorise", "en-CA": "authorize", "en-AU": "authorise", "en-NZ": "authorise"},
    {"en-US": "synchronize", "en-GB": "synchronise", "en-CA": "synchronize", "en-AU": "synchronise", "en-NZ": "synchronise"},
    {"en-US": "recognize", "en-GB": "recognise", "en-CA": "recognize", "en-AU": "recognise", "en-NZ": "recognise"},
    {"en-US": "analyze", "en-GB": "analyse", "en-CA": "analyze", "en-AU": "analyse", "en-NZ": "analyse"},
    {"en-US": "apologize", "en-GB": "apologise", "en-CA": "apologize", "en-AU": "apologise", "en-NZ": "apologise"},
    {"en-US": "summarize", "en-GB": "summarise", "en-CA": "summarize", "en-AU": "summarise", "en-NZ": "summarise"},
] + [
    {"en-US": w, "en-CA": w, "en-GB": w.replace("iz", "is"),
     "en-AU": w.replace("iz", "is"), "en-NZ": w.replace("iz", "is")}
    for w in ("optimize", "minimize", "maximize", "finalize", "prioritize",
              "categorize", "initialize", "visualize", "normalize", "standardize",
              "utilize", "realize", "emphasize", "optimization", "customization",
              "personalization", "authorization", "synchronization",
              "visualization", "localization")
] + [
    # -se / -ce
    {"en-US": "license", "en-GB": "licence", "en-CA": "licence", "en-AU": "licence", "en-NZ": "licence"},
    {"en-US": "defense", "en-GB": "defence", "en-CA": "defence", "en-AU": "defence", "en-NZ": "defence"},
    {"en-US": "offense", "en-GB": "offence", "en-CA": "offence", "en-AU": "offence", "en-NZ": "offence"},
    # single / double l
    {"en-US": "canceled", "en-GB": "cancelled", "en-CA": "cancelled", "en-AU": "cancelled", "en-NZ": "cancelled"},
    {"en-US": "canceling", "en-GB": "cancelling", "en-CA": "cancelling", "en-AU": "cancelling", "en-NZ": "cancelling"},
    {"en-US": "traveled", "en-GB": "travelled", "en-CA": "travelled", "en-AU": "travelled", "en-NZ": "travelled"},
    {"en-US": "labeled", "en-GB": "labelled", "en-CA": "labelled", "en-AU": "labelled", "en-NZ": "labelled"},
    {"en-US": "traveling", "en-GB": "travelling", "en-CA": "travelling", "en-AU": "travelling", "en-NZ": "travelling"},
    {"en-US": "labeling", "en-GB": "labelling", "en-CA": "labelling", "en-AU": "labelling", "en-NZ": "labelling"},
    {"en-US": "modeled", "en-GB": "modelled", "en-CA": "modelled", "en-AU": "modelled", "en-NZ": "modelled"},
    {"en-US": "modeling", "en-GB": "modelling", "en-CA": "modelling", "en-AU": "modelling", "en-NZ": "modelling"},
    {"en-US": "enrollment", "en-GB": "enrolment", "en-CA": "enrolment", "en-AU": "enrolment", "en-NZ": "enrolment"},
    {"en-US": "fulfill", "en-GB": "fulfil", "en-CA": "fulfil", "en-AU": "fulfil", "en-NZ": "fulfil"},
    # -og / -ogue
    {"en-US": "catalog", "en-GB": "catalogue", "en-CA": "catalogue", "en-AU": "catalogue", "en-NZ": "catalogue"},
    {"en-US": "analog", "en-GB": "analogue", "en-CA": "analogue", "en-AU": "analogue", "en-NZ": "analogue"},
    # misc
    {"en-US": "gray", "en-GB": "grey", "en-CA": "grey", "en-AU": "grey", "en-NZ": "grey"},
    # vocabulary
    {"en-US": "zip code", "en-GB": "postcode", "en-CA": "postal code", "en-AU": "postcode", "en-NZ": "postcode"},
]

# Inflections that are right in every locale although the base form is not:
# the verb license, fulfilled with fulfil, and the plural of analysis.
SHARED_FORMS = {"licensed", "licensing", "fulfilled", "fulfilling", "analyses"}

LOCALES = ["en-US", "en-GB", "en-CA", "en-AU", "en-NZ"]
NO_PERIOD_HONORIFIC = {"en-GB", "en-AU", "en-NZ"}
HONORIFICS = ["Mr.", "Mrs.", "Ms.", "Dr.", "Prof."]

PROSE_HINTS = ("description", "desc", "subtitle", "subtext", "helper", "hint",
               "placeholder", "error", "message", "msg", "warning", "status",
               "toast", "caption", "summary", "intro", "body", "paragraph",
               "empty", "explain", "detail", "note", "disclaimer", "banner")
CHECKBOX_HINTS = ("checkbox", "radio", "switch", "toggle", "consent", "optin",
                  "opt_in", "agree", "terms")
LABEL_HINTS = ("label", "field", "input", "form")
CHROME_HINTS = ("button", "btn", "cta", "action", "submit", "confirm", "cancel",
                "title", "heading", "header", "nav", "navigation", "tab", "menu", "link",
                "column", "col", "toolbar", "breadcrumb", "step", "card")

# Key segments that hold other elements, so they say nothing about a child.
CONTAINERS = {"form", "card", "step", "header", "field", "input", "column", "col"}

PLACEHOLDER_RE = re.compile(
    r"%(?:\d+\$)?(?:\.\d+)?l{0,2}[sdfiu@]|%\([^)]*\)[sd]|\$t\([^)]*\)|(?<!\S):[a-z_]\w*")
SIGIL_RE = re.compile(r"[%$#](?=\{)")
MARK = "\ufffc"  # stands in for a placeholder where word position matters
LANG_TAG_RE = re.compile(r"(?:^|[._])([a-z]{2,3})(?:[-_][a-z0-9]{2,4})*$")
TAG_RE = re.compile(r"</?[a-zA-Z0-9][^>]*>")
MD_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
US_DATE_RE = re.compile(r"\bMM/DD/(YY|YYYY)\b|\bM/D/(YY|YYYY)\b", re.I)
INTL_DATE_RE = re.compile(r"\bDD/MM/(YY|YYYY)\b|\bD/M/(YY|YYYY)\b", re.I)
DATE_FORMAT_RE = re.compile(r"\b([MDY])\1*([/.-])([MDY])\3*\2([MDY])\4*\b", re.I)

UNSUPPORTED = (".po", ".pot", ".strings", ".stringsdict", ".xcstrings", ".xml",
               ".xlf", ".xliff", ".properties", ".arb", ".resx", ".php", ".js",
               ".jsx", ".mjs", ".ts", ".tsx", ".json5", ".jsonc", ".toml", ".csv")

SEVERITY_ORDER = {"error": 0, "warn": 1, "info": 2}


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def strip_braces(text, mark=" "):
    """Drop balanced {...} groups, nesting included.

    ICU plural and select forms nest: `{n, plural, one {# file} other {# files}}`.
    A non-greedy regex stops at the first inner `}` and leaves `other }` behind,
    which then reads as real words. Match depth instead.
    """
    out = []
    depth = 0
    for ch in text:
        if ch == "{":
            depth += 1
        elif ch == "}":
            if depth:
                depth -= 1
                if depth == 0:
                    out.append(mark)
        elif depth == 0:
            out.append(ch)
    return "".join(out)


def clean(text, mark=" "):
    """Strip placeholders, tags, and markdown link targets."""
    text = MD_LINK_RE.sub(r"\1", text)
    text = strip_braces(SIGIL_RE.sub("", text), mark)
    text = PLACEHOLDER_RE.sub(lambda m: mark, text)
    text = TAG_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


def known_acronym(c, allow):
    """Listed acronym, not merely a word in capitals."""
    return c in ACRONYMS or c in allow or c.lower() in allow


def all_known_acronyms(text, allow):
    ws = [core(w) for w in words_of(text)]
    ws = [w for w in ws if w]
    return bool(ws) and all(known_acronym(w, allow) for w in ws)


def is_english_source(path):
    """False for locale files of other languages: fr.json, messages.fr.json,
    fr/common.json. The nearest language tag decides."""
    parts = os.path.normpath(path).lower().split(os.sep)
    for name in [os.path.splitext(parts[-1])[0]] + parts[-2:-4:-1]:
        m = LANG_TAG_RE.search(name)
        if m and m.group(1) in LANGUAGES:
            return m.group(1) == "en"
    return True


def core(word):
    return word.strip("\"'“”‘’()[]{}.,;:!?…·|/\\-–—")


def words_of(text):
    return [w for w in clean(text).split() if any(ch.isalnum() for ch in w)]


def case_words(text, allow):
    """Words with every placeholder, date format, and multi-word allowed term
    held as MARK, so "Share with {name}" does not end in "with"."""
    text = DATE_FORMAT_RE.sub(MARK, clean(text, MARK))
    for term in allow:
        if " " in term:
            text = re.sub(r"(?<!\w)%s(?!\w)" % re.escape(term), MARK, text, flags=re.I)
    return [w for w in text.split() if MARK in w or any(ch.isalnum() for ch in w)]


def always_capital(c):
    """I, I'm, I'll, and day and month names."""
    return re.split("['’]", c)[0] == "I" or c.lower() in CALENDAR


def is_acronym(c, allow):
    return (c.isupper() and len(c) > 1) or c in ACRONYMS or c in allow


def has_inner_caps(c):
    """iPhone, eBay, GitHub, macOS: casing the brand owns."""
    return len(c) > 1 and any(ch.isupper() for ch in c[1:])


def minor_words(style):
    """Words that stay lowercase mid-title, per standard."""
    if style in ("apple", "chicago18"):
        return ARTICLES | COORD_CONJ | SHORT_PREPS | {"as"}
    if style == "chicago17":
        return ARTICLES | COORD_CONJ | SHORT_PREPS | LONG_PREPS | {"as"}
    if style in ("ap", "apa"):
        return {w for w in (ARTICLES | COORD_CONJ | SHORT_PREPS | {"as"}) if len(w) <= 3}
    raise ValueError("unknown title style: %s" % style)


def stems(word):
    """Candidate base forms, so Logging In reads as a phrasal verb like Log In."""
    w = word.lower()
    out = {w}
    for suf in ("s", "es", "ed", "ing", "d"):
        if w.endswith(suf) and len(w) > len(suf) + 1:
            base = w[:-len(suf)]
            out.add(base)
            out.add(base + "e")
            if len(base) > 2 and base[-1] == base[-2]:
                out.add(base[:-1])
    return out


def is_particle(words, i):
    if i == 0:
        return False
    return (bool(stems(core(words[i - 1])) & PARTICLE_VERBS)
            and core(words[i]).lower() in PARTICLES)


def title_case_errors(text, style, allow):
    """Return list of words capitalized wrongly for title case."""
    ws = case_words(text, allow)
    minor = minor_words(style)
    bad = []
    for i, w in enumerate(ws):
        c = core(w)
        if MARK in w or not c or c[0].isdigit() or is_acronym(c, allow) or has_inner_caps(c):
            continue
        if c.lower() in allow:
            continue
        if style == "ap" and c.lower() == "to":
            continue  # capital in an infinitive, which needs a reader to spot
        first_or_last = i == 0 or i == len(ws) - 1 or ws[i - 1].endswith(":")
        want_upper = first_or_last or c.lower() not in minor or is_particle(ws, i)
        if want_upper and not c[0].isupper():
            bad.append((c, "should be capitalized"))
        elif not want_upper and c[0].isupper():
            bad.append((c, "should be lowercase"))
    return bad


def sentence_case_errors(text, proper, allow):
    """Return list of words capitalized wrongly for sentence case.

    A word opening a new sentence must be capitalized, so multi-sentence
    prose passes. After a colon, an ellipsis, or an opening placeholder both
    casings are accepted: "{name} invited you" and "{icon} Save" are both right.
    """
    bad = []
    opener = "must"
    after_honorific = False
    for i, w in enumerate(case_words(text, allow)):
        c = core(w)
        is_name = after_honorific
        after_honorific = c + "." in HONORIFICS
        starts = opener
        trimmed = w.rstrip("\"'”’)")
        if trimmed.lower() in ("a.m.", "p.m.") or trimmed.endswith((":", "...", "…")):
            opener = "may"
        elif (trimmed.endswith((".", "!", "?")) and trimmed.lower() not in ABBREVIATIONS
              and len(trimmed.rstrip(".")) > 1):
            opener = "must"
        elif MARK in w and starts != "no":
            opener = "may"
        else:
            opener = "no"
        if MARK in w or not c or c[0].isdigit() or is_acronym(c, allow) or has_inner_caps(c):
            continue
        low = c.lower()
        if low in proper or low in allow or always_capital(c) \
                or is_name or after_honorific:
            continue
        if starts == "must" and c[0].islower():
            bad.append((c, "should be capitalized" if i else
                        "first word should be capitalized"))
        elif starts == "no" and c[0].isupper():
            bad.append((c, "should be lowercase"))
    return bad


# --------------------------------------------------------------------------
# Classification
# --------------------------------------------------------------------------

def _hint_kind(key):
    """Match hints against a key. Short hints must be whole words of the key,
    or "col" claims color and "tab" claims established."""
    low = key.lower()
    tokens = set(re.split(r"[^a-z]+", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", key).lower()))

    def has(hint):
        if hint not in ("btn", "msg") and (len(hint) <= 4 or hint == "action"):
            return hint in tokens or hint + "s" in tokens
        return hint in low

    for kind, hints in (("checkbox", CHECKBOX_HINTS), ("prose", PROSE_HINTS),
                        ("label", LABEL_HINTS), ("chrome", CHROME_HINTS)):
        if any(has(h) for h in hints):
            return kind
    return "unknown"


def classify_key(keypath, containers=True):
    """Element type from the message ID alone, ignoring the string's shape.

    The last segment wins: in `billing.banner.title` the element is a title
    that happens to sit in a banner, not banner prose. With containers=False a
    parent such as `form` or `step1` is not evidence about its child.
    """
    segments = [s for s in re.split(r"[^a-zA-Z0-9]+", keypath) if s]
    if segments:
        kind = _hint_kind(segments[-1])
        if kind != "unknown":
            return kind
    if not containers:
        keypath = ".".join(s for s in segments
                           if s.lower().rstrip("0123456789").rstrip("s") not in CONTAINERS)
    return _hint_kind(keypath)


def classify(keypath, text):
    """Return 'prose', 'checkbox', 'label', 'chrome', or 'unknown'.

    Shape wins over the key: a sentence is a sentence wherever it lives.
    """
    stripped = clean(text)
    if not stripped:
        return "unknown"
    if stripped[-1] in ".!?:" and not stripped.endswith("..."):
        return "prose"
    if len(stripped.split()) > 6:
        return "prose"
    return classify_key(keypath)


def expected_case(kind, mode, label_variant):
    if kind in ("prose", "checkbox"):
        return "sentence"
    if mode == "sentence":
        return "sentence"
    if kind == "label":
        if mode == "hybrid":
            return label_variant
        return "title"
    if kind == "chrome":
        return "title"
    return None  # unknown: reported, not judged


# --------------------------------------------------------------------------
# Input
# --------------------------------------------------------------------------

def walk_json(node, prefix, out):
    if isinstance(node, dict) and isinstance(node.get("defaultMessage"), str):
        # FormatJS descriptor: the ID names the element, the rest is metadata
        out.append((str(node.get("id") or prefix), node["defaultMessage"]))
    elif isinstance(node, dict):
        for k, v in node.items():
            walk_json(v, "%s.%s" % (prefix, k) if prefix else str(k), out)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            walk_json(v, "%s[%d]" % (prefix, i), out)
    elif isinstance(node, str):
        out.append((prefix, node))


def load(paths, use_stdin):
    """Return (list of (source, keypath, text), number of inputs not read)."""
    items = []
    failed = 0
    if use_stdin:
        for i, line in enumerate(sys.stdin.read().splitlines(), 1):
            if line.strip():
                items.append(("<stdin>", "line%d" % i, line.strip()))
        return items, failed
    for pattern in paths:
        matches = glob.glob(pattern, recursive=True) or ([pattern] if os.path.exists(pattern) else [])
        if not matches:
            print("warning: no files matched %s" % pattern, file=sys.stderr)
            failed += 1
        for path in matches:
            if os.path.isdir(path):
                if path == pattern:
                    print("warning: %s is a folder, pass its files or a glob" % path,
                          file=sys.stderr)
                    failed += 1
                continue
            if path.lower().endswith(UNSUPPORTED):
                print("warning: %s is not a format this script reads. Convert it to "
                      "JSON keyed by message ID." % path, file=sys.stderr)
                failed += 1
                continue
            try:
                with open(path, "r", encoding="utf-8-sig") as fh:
                    raw = fh.read()
            except (OSError, UnicodeDecodeError) as exc:
                print("warning: cannot read %s (%s)" % (path, exc), file=sys.stderr)
                failed += 1
                continue
            if not is_english_source(path):
                print("note: %s looks like a non-English locale file. Case rules "
                      "are English rules, so only the neutral checks run on it."
                      % path, file=sys.stderr)
            if path.endswith(".json"):
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError as exc:
                    print("warning: %s is not valid JSON (%s)" % (path, exc), file=sys.stderr)
                    failed += 1
                    continue
                if "_locales" in os.path.normpath(path).split(os.sep) and isinstance(data, dict):
                    # Chrome extension format: message is the string, the rest metadata
                    data = {k: v.get("message") if isinstance(v, dict) else v
                            for k, v in data.items()}
                found = []
                walk_json(data, "", found)
                items.extend((path, k, v) for k, v in found)
            elif path.endswith((".yml", ".yaml")):
                try:
                    import yaml  # optional, not stdlib
                except ImportError:
                    print("warning: %s needs PyYAML (pip install pyyaml). Skipped."
                          % path, file=sys.stderr)
                    failed += 1
                    continue
                try:
                    data = yaml.safe_load(raw)
                except yaml.YAMLError as exc:
                    print("warning: %s is not valid YAML (%s)" % (path, exc), file=sys.stderr)
                    failed += 1
                    continue
                found = []
                walk_json(data, "", found)
                items.extend((path, k, v) for k, v in found)
            else:
                for i, line in enumerate(raw.splitlines(), 1):
                    if line.strip():
                        items.append((path, "line%d" % i, line.strip()))
    return items, failed


def learn_proper_nouns(items, allow):
    """Words capitalized mid-string across prose entries are probably names.

    A backstop, not a guarantee: a brand that only ever opens a string is
    invisible here. Pass --allow with the project's brand list.
    """
    seen = defaultdict(lambda: [0, 0])  # lower -> [capitalized, total]
    for _, key, text in items:
        if classify(key, text) != "prose":
            continue
        ws = words_of(text)
        caps = sum(core(w)[:1].isupper() for w in ws[1:])
        if len(ws) > 3 and caps > 0.6 * (len(ws) - 1):
            continue  # title-cased prose is the fault, not evidence of names
        for prev, w in zip(ws, ws[1:]):
            c = core(w)
            if prev.endswith((".", "!", "?", ":")):
                continue
            if not c or c[0].isdigit() or is_acronym(c, allow) or has_inner_caps(c):
                continue
            rec = seen[c.lower()]
            rec[1] += 1
            if c[0].isupper():
                rec[0] += 1
    return {w for w, (cap, total) in seen.items() if total >= 2 and cap / total >= 0.8}


# --------------------------------------------------------------------------
# Locale checks
# --------------------------------------------------------------------------

def inflect(base):
    """Cheap inflection set for a base word or two-word phrase."""
    if " " in base:
        return {base, base + "s"}
    forms = {base, base + "s", base + "es", base + "ing", base + "ed",
             base + "d", base + "r", base + "rs"}
    if base.endswith("e"):
        stem = base[:-1]
        forms |= {stem + "ing", stem + "ed", stem + "es"}
    if base.endswith("y"):
        forms.add(base[:-1] + "ies")
    return forms


def spelling_map(locale):
    """Map wrong form -> preferred form for the target locale."""
    out = {}
    for row in SPELLING:
        want = row[locale]
        for loc in LOCALES:
            other = row[loc]
            if other == want:
                continue
            for form in inflect(other):
                if form not in inflect(want) and form not in SHARED_FORMS:
                    out.setdefault(form, want)
    return out


def locale_findings(text, locale, spell):
    found = []
    lowered = clean(text).lower()
    for wrong, right in spell.items():
        if " " in wrong:
            if wrong in lowered:
                found.append(("warn", "locale-spelling",
                              "%s is not %s, use %s" % (wrong, locale, right)))
            continue
        for w in words_of(text):
            if core(w).lower() == wrong:
                found.append(("warn", "locale-spelling",
                              "%s is not %s, use %s" % (core(w), locale, right)
                              + (" for the noun" if right == "licence" else "")))
    if locale in NO_PERIOD_HONORIFIC:
        for h in HONORIFICS:
            if h in text:
                found.append(("warn", "locale-punctuation",
                              "%s takes no period in %s" % (h, locale)))
    if locale == "en-US":
        if INTL_DATE_RE.search(text):
            found.append(("warn", "locale-date", "day-first date format in en-US"))
    elif US_DATE_RE.search(text):
        found.append(("warn", "locale-date", "month-first date format in %s" % locale))
    return found


# --------------------------------------------------------------------------
# Main checks
# --------------------------------------------------------------------------

def detect_mode(items, style, allow):
    """Return (counts, strings per bucket). A string that fits both styles
    ("Save") is `either`, one that fits neither is `mixed`."""
    counts = {"%s_%s" % (b, c): 0 for b in ("chrome", "label")
              for c in ("title", "sentence", "either", "mixed")}
    counts.update(prose=0, unknown=0)
    members = defaultdict(list)
    for source, key, text in items:
        if not clean(text) or not is_english_source(source):
            continue
        kind = classify(key, text)
        if kind in ("prose", "unknown"):
            counts[kind] += 1
            continue
        title = not title_case_errors(text, style, allow)
        sentence = not sentence_case_errors(text, set(), allow)
        name = "%s_%s" % ("chrome" if kind == "chrome" else "label",
                          "either" if title and sentence else "title" if title
                          else "sentence" if sentence else "mixed")
        counts[name] += 1
        members[name].append((source, key, text))
    return counts, members


def duplicate_casings(items, mode=None, label_variant="sentence"):
    """Same string in two casings. Two casings that the mode asks for, such as
    a sentence-case label and a title-case heading, do not collide."""
    variants = defaultdict(lambda: defaultdict(dict))
    for source, key, text in items:
        stripped = clean(text)
        if stripped:
            english = is_english_source(source)
            want = expected_case(classify(key, text), mode, label_variant) \
                if mode and english else None
            variants[(stripped.lower(), "" if english else source)][stripped][want] = key
    out = []
    for _, forms in sorted(variants.items()):
        wants = [set(w) for w in forms.values()]
        if any(None in a or None in b or a & b
               for i, a in enumerate(wants) for b in wants[i + 1:]):
            keys = sorted({k for w in forms.values() for k in w.values()})
            out.append({
                "severity": "error", "rule": "duplicate-casing",
                "source": "-", "key": "-", "text": " | ".join(sorted(forms)),
                "detail": "same string shipped in %d casings: %s"
                          % (len(forms), ", ".join(keys)),
            })
    return out


def check(items, mode, locale, style, label_variant, allow):
    findings = duplicate_casings(items, mode, label_variant)
    proper = learn_proper_nouns(items, allow)
    spell = spelling_map(locale) if locale else {}

    for source, key, text in items:
        stripped = clean(text)
        if not stripped:
            continue
        kind = classify(key, text)
        row = {"source": source, "key": key, "text": text}

        letters = DATE_FORMAT_RE.sub("", stripped)
        if letters.isupper() and len(letters) > 3 \
                and not all_known_acronyms(text, allow):
            findings.append(dict(row, severity="error", rule="all-caps",
                                 detail="use CSS text-transform, keep the source cased"))

        stray_period = (classify_key(key, containers=False) in ("chrome", "label", "checkbox")
                        and stripped.endswith(".") and not stripped.endswith("..."))
        if stray_period:
            findings.append(dict(row, severity="error", rule="trailing-period",
                                 detail="controls and labels take no final period"))

        # A stray period demoted this string to prose, so its case verdict
        # would be wrong. Drop the period and re-run instead. Case rules are
        # English rules, so other languages get the neutral checks only.
        want = None if (stray_period or not is_english_source(source)) \
            else expected_case(kind, mode, label_variant)
        if want == "title":
            bad = title_case_errors(text, style, allow)
            if bad:
                findings.append(dict(row, severity="error", rule="title-case",
                                     detail="; ".join("%s %s" % (w, why) for w, why in bad)))
        elif want == "sentence":
            bad = sentence_case_errors(text, proper, allow)
            if bad:
                findings.append(dict(row, severity="error", rule="sentence-case",
                                     detail="; ".join("%s %s" % (w, why) for w, why in bad)))
        elif kind == "unknown" and is_english_source(source):
            findings.append(dict(row, severity="info", rule="unclassified",
                                 detail="key gives no element type, review by hand"))

        for sev, rule, detail in locale_findings(text, locale, spell) \
                if locale and is_english_source(source) else []:
            findings.append(dict(row, severity=sev, rule=rule, detail=detail))

    findings.sort(key=lambda f: (SEVERITY_ORDER[f["severity"]], f["rule"], f["source"], f["key"]))
    return findings


def report(findings, counts, total, as_json, quiet, lean=None):
    if as_json:
        out = {"scanned": total, "distribution": counts, "findings": findings}
        if lean:
            out["lean"] = lean
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return
    by_rule = defaultdict(int)
    for f in findings:
        by_rule[f["rule"]] += 1
    if counts:
        print("Distribution")
        for k, v in counts.items():
            print("  %-18s %d" % (k, v))
        print()
    if not quiet:
        for f in findings:
            print("[%s] %s  %s:%s" % (f["severity"], f["rule"], f["source"], f["key"]))
            print("    %s" % f["text"])
            print("    %s" % f["detail"])
    print("\nScanned %d strings, %d findings" % (total, len(findings)))
    for rule, n in sorted(by_rule.items(), key=lambda kv: -kv[1]):
        print("  %-18s %d" % (rule, n))
    if lean:
        print("\nChrome strings lean: %s" % lean)


def main(argv=None):
    p = argparse.ArgumentParser(description="Audit UI strings for capitalization consistency.")
    p.add_argument("paths", nargs="*",
                   help="JSON or YAML i18n files, text files, or globs")
    p.add_argument("--stdin", action="store_true", help="read newline-delimited strings")
    p.add_argument("--mode", choices=["sentence", "hybrid", "title"], help="target mode")
    p.add_argument("--detect", action="store_true", help="report the current split, judge nothing")
    p.add_argument("--locale", choices=LOCALES, help="target regional English")
    p.add_argument("--title-style", default="apple",
                   choices=["apple", "chicago18", "chicago17", "ap", "apa"])
    p.add_argument("--label-variant", default="sentence", choices=["sentence", "title"],
                   help="mode hybrid: casing for form field labels")
    p.add_argument("--allow", help="file of terms to leave alone, one per line")
    p.add_argument("--json", action="store_true", dest="as_json")
    p.add_argument("--quiet", action="store_true", help="summary only")
    p.add_argument("--strict", action="store_true",
                   help="exit 1 on warnings too (locale spelling, punctuation)")
    args = p.parse_args(argv)

    if not args.paths and not args.stdin:
        p.error("give paths or --stdin")
    if not args.mode and not args.detect:
        p.error("give --mode or --detect")

    allow = set()
    if args.allow:
        try:
            with open(args.allow, "r", encoding="utf-8-sig") as fh:
                allow = {ln.strip() for ln in fh if ln.strip() and not ln.startswith("#")}
        except OSError as exc:
            p.error("cannot read --allow file: %s" % exc)
        allow |= {a.lower() for a in allow}

    items, failed = load(args.paths, args.stdin)
    if not items:
        print("no strings found", file=sys.stderr)
        return 2

    if args.detect:
        counts, members = detect_mode(items, args.title_style, allow)
        title, sentence = counts["chrome_title"], counts["chrome_sentence"]
        findings = [dict(f, severity="info") for f in duplicate_casings(items)]
        lean = "unknown, no button, title, or tab string shows a style"
        if title + sentence:
            share = title / (title + sentence)
            lean = "%s (%.0f%% title case)" % (
                "title-first" if share > 0.7 else
                "sentence-first" if share < 0.3 else "split, decide", share * 100)
            minority = "sentence" if share >= 0.5 else "title"
            findings += [{"severity": "info", "rule": "minority-case", "source": s,
                          "key": k, "text": t, "detail": "%s case, against the lean" % minority}
                         for s, k, t in members["chrome_" + minority]]
        report(findings, counts, len(items), args.as_json, args.quiet, lean)
        return 2 if failed else 0

    findings = check(items, args.mode, args.locale, args.title_style,
                     args.label_variant, allow)
    report(findings, None, len(items), args.as_json, args.quiet)
    if failed:
        print("%d input(s) not read, result is incomplete" % failed, file=sys.stderr)
        return 2
    fails = {"error", "warn"} if args.strict else {"error"}
    return 1 if any(f["severity"] in fails for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
