#!/usr/bin/env python3
"""Replicate runner: create prediction, poll, download outputs, log job record.
usage: rep.py <owner/model> <input.json|-> <out_prefix>
jobs/jobs.jsonl gets a "submitted" record right after creation and a "final" record at the end (count calls by "event": "final").
Inputs are logged as sent: ints and lists stay, data: URIs are elided, prompts become a sha256 plus the path of the .in.json that holds them."""
import http.client, json, os, sys, time, urllib.request, pathlib, datetime, hashlib
TOK = os.environ["REPLICATE_API_TOKEN"]
H = {"Authorization": f"Bearer {TOK}", "Content-Type": "application/json", "Prefer": "wait=5", "User-Agent": "gsb-pipeline/1.0 (python)"}
ROOT = pathlib.Path(__file__).resolve().parent.parent

def req(url, data=None):
    r = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None, headers=H)
    for i in range(3):
        try:
            with urllib.request.urlopen(r, timeout=120) as f: return json.load(f)
        except urllib.error.HTTPError as e:
            body = e.read().decode()[:500]
            if e.code in (429, 502, 503, 504) and i < 2: time.sleep(10 * (i + 1)); continue
            raise SystemExit(f"HTTP {e.code}: {body}")
        except (OSError, http.client.HTTPException) as e:  # dropped connection: repeat reads only, because a repeated submit could pay twice
            if data is None and i < 2: time.sleep(10 * (i + 1)); continue
            raise SystemExit(f"network error on {url}: {e}")

def to_uri(v):
    # local file paths -> data URIs
    if isinstance(v, str) and os.path.isfile(v):
        import base64, mimetypes
        mt = mimetypes.guess_type(v)[0] or "application/octet-stream"
        return f"data:{mt};base64," + base64.b64encode(open(v, "rb").read()).decode()
    if isinstance(v, list): return [to_uri(x) for x in v]
    return v

def log_input(raw, src):
    def el(v):
        if isinstance(v, str) and v.startswith("data:"): return f"<data URI, {len(v)} chars>"
        if isinstance(v, list): return [el(x) for x in v]
        if isinstance(v, dict): return {k: el(x) for k, x in v.items()}
        return v
    out = {}
    for k, v in raw.items():
        if "prompt" in k and isinstance(v, str): out[k + "_sha256"] = hashlib.sha256(v.encode()).hexdigest(); out[k + "_chars"] = len(v)
        else: out[k] = el(v)
    out["in_json"] = src; return out

def log(rec):
    (ROOT / "jobs").mkdir(exist_ok=True)
    with open(ROOT / "jobs/jobs.jsonl", "a") as f: f.write(json.dumps(rec, ensure_ascii=False) + "\n")

def run(model, inp, prefix, src=None):
    if not src or src == "-":  # stdin input: keep a copy so the logged prompt hash resolves
        src = prefix + ".in.json"; pathlib.Path(src).parent.mkdir(parents=True, exist_ok=True); pathlib.Path(src).write_text(json.dumps(inp, ensure_ascii=False))
    logged = log_input(inp, src); base = {"provider": "replicate", "model": model, "prefix": prefix}
    inp = {k: to_uri(v) for k, v in inp.items()}
    pid = None
    try:
        m = req(f"https://api.replicate.com/v1/models/{model}")
        if m.get("latest_version") and m["owner"] not in ("google","openai","kwaivgi","bytedance","minimax","black-forest-labs","elevenlabs","runwayml","xai"):
            p = req("https://api.replicate.com/v1/predictions", {"version": m["latest_version"]["id"], "input": inp})
        else:
            try: p = req(f"https://api.replicate.com/v1/models/{model}/predictions", {"input": inp})
            except SystemExit as ex:
                if "HTTP 404" not in str(ex) or not m.get("latest_version"): raise
                p = req("https://api.replicate.com/v1/predictions", {"version": m["latest_version"]["id"], "input": inp})
        pid = p["id"]; t0 = time.time()
        log({"ts": datetime.datetime.now().isoformat(), "event": "submitted", **base, "id": pid, "input": logged})
        while p["status"] not in ("succeeded", "failed", "canceled"):
            time.sleep(4); p = req(f"https://api.replicate.com/v1/predictions/{pid}")
            if time.time() - t0 > float(os.environ.get("REP_TIMEOUT", 1800)):
                req(f"https://api.replicate.com/v1/predictions/{pid}/cancel", {}); p["status"] = "failed"; p["error"] = "watchdog timeout, canceled"; break
    except SystemExit as ex:  # HTTP errors (401, 402, 403, 422...) still leave a final record
        log({"ts": datetime.datetime.now().isoformat(), "event": "final", **base, "id": pid, "status": "failed", "error": str(ex)[:500], "input": logged, "files": []})
        raise
    rec = {"ts": datetime.datetime.now().isoformat(), "event": "final", **base, "id": pid, "status": p["status"],
           "error": p.get("error"), "metrics": p.get("metrics"), "input": logged}
    out = p.get("output"); files = []
    if p["status"] == "succeeded":
        urls = out if isinstance(out, list) else [out]
        for i, u in enumerate(urls):
            if isinstance(u, str) and u.startswith("http"):
                ext = os.path.splitext(u.split("?")[0])[1] or ".bin"
                fn = f"{prefix}{'' if len(urls)==1 else '_'+str(i)}{ext}"
                pathlib.Path(fn).parent.mkdir(parents=True, exist_ok=True)
                urllib.request.urlretrieve(u, fn); files.append(fn)
        if not files: 
            fn = prefix + ".json"; json.dump(out, open(fn, "w"), indent=1); files.append(fn)
    rec["files"] = files
    log(rec)
    print(json.dumps({"id": pid, "status": p["status"], "files": files, "error": p.get("error")}))
    return rec

if __name__ == "__main__":
    model, src, prefix = sys.argv[1:4]
    inp = json.load(sys.stdin if src == "-" else open(src))
    sys.exit(0 if run(model, inp, prefix, src)["status"] == "succeeded" else 1)
