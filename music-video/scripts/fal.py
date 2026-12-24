#!/usr/bin/env python3
"""fal.py <endpoint> <input.json> <out_prefix>
Local file paths in the input (strings, or lists of strings) are uploaded to fal storage once (cached by sha256).
Logs every job to jobs/jobs.jsonl: a "submitted" record right after submit, a "final" record at the end (count calls by "event": "final").
Inputs are logged as sent: ints and lists stay, data: URIs are elided, prompts become a sha256 plus the .in.json path.
Watchdog: FAL_TIMEOUT seconds (default 900) -> cancel + fail. Submit errors (401/403, exhausted balance) print as "HTTP <code>: ..." for pool.py."""
import os, sys, json, time, hashlib, pathlib, datetime, urllib.request, fcntl
import fal_client
ROOT = pathlib.Path(__file__).resolve().parent.parent
CACHE = ROOT / "jobs/fal_uploads.json"; LOCK = ROOT / "jobs/fal_uploads.lock"; CACHE.parent.mkdir(exist_ok=True)
def disk():
    try: return json.loads(CACHE.read_text()) if CACHE.exists() else {}
    except ValueError: return {}  # half-written by an old writer; uploads are only a cache
cache = disk()
def up(v):
    if isinstance(v, list): return [up(x) for x in v]
    if isinstance(v, str) and os.path.isfile(v):
        h = hashlib.sha256(open(v, "rb").read()).hexdigest()
        if h not in cache: cache.update(disk())  # another agent may have uploaded it since we started
        if h not in cache:
            url = fal_client.upload_file(v)
            with open(LOCK, "a") as lk:  # one writer at a time: re-read, merge, then replace atomically, so parallel agents keep each other's entries
                fcntl.flock(lk, fcntl.LOCK_EX)
                merged = {**disk(), **cache, h: url}; cache.update(merged)
                tmp = CACHE.with_suffix(f".{os.getpid()}.tmp"); tmp.write_text(json.dumps(merged, indent=1)); os.replace(tmp, CACHE)
        return cache[h]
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
    with open(ROOT / "jobs/jobs.jsonl", "a") as f: f.write(json.dumps(rec, ensure_ascii=False) + "\n")
def run(ep, inp, prefix, src=None):
    if not src:
        src = prefix + ".in.json"; pathlib.Path(src).parent.mkdir(parents=True, exist_ok=True); pathlib.Path(src).write_text(json.dumps(inp, ensure_ascii=False))
    logged = log_input(inp, src); base = {"provider": "fal", "model": ep, "prefix": prefix}
    t0 = time.time(); status = "failed"; err = None; res = None; rid = None
    try:
        inp = {k: up(v) for k, v in inp.items()}
        h = fal_client.submit(ep, arguments=inp); rid = h.request_id; t0 = time.time()
        log({"ts": datetime.datetime.now().isoformat(), "event": "submitted", **base, "id": rid, "input": logged})
        tmo = float(os.environ.get("FAL_TIMEOUT", 900)); drops = 0
        while True:
            try: st = fal_client.status(ep, rid); drops = 0
            except Exception:  # a dropped poll must not abandon a job that is already paid for
                drops += 1
                if drops > 3: raise
                time.sleep(6); continue
            name = type(st).__name__
            if name == "Completed":
                try: res = fal_client.result(ep, rid); status = "succeeded"
                except Exception as e: err = str(e)[:400]
                break
            if time.time() - t0 > tmo:
                try: fal_client.cancel(ep, rid)
                except Exception: pass
                err = "watchdog timeout, canceled"; break
            time.sleep(6)
    except Exception as e:  # upload, submit or status errors still leave a final record
        code = getattr(getattr(e, "response", None), "status_code", None)
        err = (f"HTTP {code}: " if code else "") + f"{type(e).__name__}: {str(e)[:400]}"
    files = []
    if res:
        urls = []
        for key in ("video", "image", "images", "videos"):
            v = res.get(key)
            if isinstance(v, dict) and v.get("url"): urls.append(v["url"])
            if isinstance(v, list): urls += [x["url"] for x in v if isinstance(x, dict) and x.get("url")]
        for i, u in enumerate(urls):
            ext = os.path.splitext(u.split("?")[0])[1] or ".bin"
            fn = f"{prefix}{'' if len(urls) == 1 else '_' + str(i)}{ext}"
            pathlib.Path(fn).parent.mkdir(parents=True, exist_ok=True); urllib.request.urlretrieve(u, fn); files.append(fn)
    log({"ts": datetime.datetime.now().isoformat(), "event": "final", **base, "id": rid, "status": status, "error": err,
         "seconds": round(time.time() - t0, 1), "input": logged, "files": files})
    print(json.dumps({"id": rid, "status": status, "files": files, "error": err}))
    return status
if __name__ == "__main__":
    ep, src, prefix = sys.argv[1:4]; sys.exit(0 if run(ep, json.load(open(src)), prefix, src) == "succeeded" else 1)
