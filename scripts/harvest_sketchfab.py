"""Harvest metadata for every free, downloadable Sketchfab model.

  python3 scripts/harvest_sketchfab.py [--licenses cc0 by ...] [--workers 1] [--delay 1.5]
                                       [--push-every 20] [--max-hours 0]

How it covers everything despite the API's ~10,000-results-per-query cap:
  * one query per free license (the search endpoint honors the license filter),
  * each license split into face-count ranges; a range whose results reach the cap
    is halved (geometric midpoint) until every range fits under it,
  * each range is paged oldest-first, so models published mid-harvest don't shift pages.

Output: one immutable gzip JSONL shard per finished range,
  catalog/sketchfab/<license>/<min>-<max>.jsonl.gz
Finished shards are skipped on restart, so the harvest is resumable. Model files are
NOT downloaded here; fetch them on demand with `catalog.py fetch`.
"""
import argparse
import gzip
import json
import math
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from lib import ROOT, USER_AGENT, sketchfab_headers

API = "https://api.sketchfab.com/v3/search"
OUT = ROOT / "catalog" / "sketchfab"
FREE_LICENSES = ["cc0", "by", "by-sa", "by-nd", "by-nc", "by-nc-sa", "by-nc-nd", "free-st"]
PAGE = 24
CAP_PROBE = 9960          # a non-empty page here means the range is too big to page fully
MAX_FACES = 2**31 - 1
SORTS_FOR_DENSE = ["publishedAt", "-publishedAt", "-likeCount", "-viewCount"]

git_lock = threading.Lock()
stats_lock = threading.Lock()
stats = {"requests": 0, "models": 0, "shards": 0, "skipped_age": 0}
stop_at = None


class Stop(Exception):
    pass


# Shared pacing: every worker waits for `next_slot`, and a 429 pushes it out for all
# of them, so the whole process backs off together instead of each worker retrying.
pace_lock = threading.Lock()
next_slot = 0.0
backoff = 0.0


def wait_for_slot(delay):
    global next_slot
    while True:
        with pace_lock:
            now = time.time()
            if now >= next_slot:
                next_slot = now + delay + backoff
                return
            pause = next_slot - now
        if stop_at and time.time() + pause > stop_at:
            raise Stop()
        time.sleep(min(pause, 30))


def rate_limited(seconds):
    """Push every worker's next request out, doubling the extra spacing (max 10 s)."""
    global next_slot, backoff
    with pace_lock:
        next_slot = max(next_slot, time.time() + seconds)
        backoff = min(10.0, max(1.0, backoff * 2))


def get(params, delay):
    global backoff
    url = f"{API}?{urllib.parse.urlencode({'type': 'models', 'downloadable': 'true', 'count': PAGE, **params})}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **sketchfab_headers()})
    for attempt in range(12):
        if stop_at and time.time() > stop_at:
            raise Stop()
        wait_for_slot(delay)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.load(resp)
            with stats_lock:
                stats["requests"] += 1
            with pace_lock:  # recover slowly after rate limiting
                backoff = max(0.0, backoff * 0.98 - 0.01)
            return data
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                wait = int(e.headers.get("Retry-After") or 0) or min(1800, 60 * 2 ** min(attempt, 5))
                log(f"HTTP {e.code}: pausing all workers {wait}s (extra spacing now {backoff * 2 or 1:.1f}s)")
                rate_limited(wait)
                continue
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            wait = min(300, 5 * 2 ** attempt)
            log(f"network error {e}, waiting {wait}s")
            time.sleep(wait)
    raise RuntimeError(f"giving up on {url}")


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def record(m, lic):
    thumbs = sorted((m.get("thumbnails") or {}).get("images") or [], key=lambda t: t.get("width", 0))
    thumb = next((t["url"] for t in thumbs if t.get("width", 0) >= 200), thumbs[-1]["url"] if thumbs else None)
    glb = (m.get("archives") or {}).get("glb") or {}
    return {
        "uid": m["uid"],
        "name": (m.get("name") or "").strip(),
        "tags": [t["name"] for t in (m.get("tags") or [])][:15],
        "categories": [c.get("slug") or c.get("name") for c in (m.get("categories") or [])],
        "license": lic,
        "author": (m.get("user") or {}).get("username"),
        "likes": m.get("likeCount", 0),
        "views": m.get("viewCount", 0),
        "faces": m.get("faceCount"),
        "glb_bytes": glb.get("size"),
        "animated": bool(m.get("animationCount")),
        "published": (m.get("publishedAt") or "")[:10],
        "thumb": thumb,
    }


def page_all(params, delay):
    """Page one query from offset 0 up to the cap. Returns {uid: raw model}."""
    out = {}
    cursor = 0
    while cursor <= CAP_PROBE:
        data = get({**params, "cursor": cursor}, delay)
        results = data.get("results") or []
        for m in results:
            out[m["uid"]] = m
        if not results or not data.get("next"):
            break
        cursor += PAGE
    return out


def shard_path(lic, lo, hi):
    return OUT / lic / f"{lo}-{hi}.jsonl.gz"


def write_shard(lic, lo, hi, models, partial):
    path = shard_path(lic, lo, hi)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for m in sorted(models.values(), key=lambda m: m["uid"]):
        if m.get("isAgeRestricted"):
            with stats_lock:
                stats["skipped_age"] += 1
            continue
        rows.append(json.dumps(record(m, lic), ensure_ascii=False, separators=(",", ":")))
    tmp = path.with_suffix(".tmp")
    with open(tmp, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", mtime=0) as gz:
        gz.write(("\n".join(rows) + ("\n" if rows else "")).encode())
    tmp.rename(path)
    if partial:
        (OUT / lic / f"{lo}-{hi}.partial").write_text("range too dense to page completely\n")
    with stats_lock:
        stats["models"] += len(rows)
        stats["shards"] += 1
    log(f"{lic:9} faces {lo}-{hi}: {len(rows)} models{' (partial)' if partial else ''}")


def harvest_range(lic, lo, hi, delay):
    if shard_path(lic, lo, hi).exists():
        return
    base = {"license": lic, "min_face_count": lo, "max_face_count": hi, "sort_by": "publishedAt"}
    too_big = bool(get({**base, "cursor": CAP_PROBE}, delay).get("results"))
    if not too_big:
        write_shard(lic, lo, hi, page_all(base, delay), partial=False)
        return
    if lo < hi:
        mid = max(lo, min(hi - 1, int(math.sqrt((lo + 1) * (hi + 1))) - 1))
        harvest_range(lic, lo, mid, delay)
        harvest_range(lic, mid + 1, hi, delay)
        return
    # One exact face count with >10k models: union several orderings, best effort.
    models = {}
    for sort in SORTS_FOR_DENSE:
        models.update(page_all({**base, "sort_by": sort}, delay))
    write_shard(lic, lo, hi, models, partial=True)


def harvest_license(lic, delay):
    try:
        harvest_range(lic, 0, MAX_FACES, delay)
        log(f"{lic}: done")
    except Stop:
        log(f"{lic}: stopped (time limit)")


def git_push(reason):
    with git_lock:
        run = lambda *a: subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True)
        run("add", "catalog/sketchfab")
        if run("diff", "--cached", "--quiet").returncode == 0:
            return
        with stats_lock:
            msg = f"Harvest Sketchfab metadata ({reason}): {stats['shards']} shards, {stats['models']} models this run"
        run("-c", "user.name=Claude", "-c", "user.email=noreply@anthropic.com", "commit", "-q", "-m",
            msg + "\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\n"
                  "Claude-Session: https://claude.ai/code/session_0116KvefLjaEDYnaYWJpCgkQ")
        for attempt in range(4):
            r = run("-c", "push.negotiate=true", "push", "origin", "HEAD")
            if r.returncode == 0:
                log(f"pushed: {msg}")
                return
            time.sleep(5 * 2 ** attempt)
        log(f"push failed: {r.stderr.strip()[-300:]}")


def main():
    global stop_at
    ap = argparse.ArgumentParser()
    ap.add_argument("--licenses", nargs="+", default=FREE_LICENSES, choices=FREE_LICENSES)
    ap.add_argument("--workers", type=int, default=1, help="licenses harvested in parallel")
    ap.add_argument("--delay", type=float, default=1.5, help="minimum seconds between any two requests")
    ap.add_argument("--push-every", type=float, default=20, help="minutes between git commit+push; 0 = never")
    ap.add_argument("--max-hours", type=float, default=0, help="stop after this long; 0 = no limit")
    args = ap.parse_args()
    if args.max_hours:
        stop_at = time.time() + args.max_hours * 3600

    done = threading.Event()

    def pusher():
        while not done.wait(args.push_every * 60):
            git_push("progress")

    if args.push_every:
        threading.Thread(target=pusher, daemon=True).start()
    start = time.time()
    with ThreadPoolExecutor(args.workers) as pool:
        for f in [pool.submit(harvest_license, lic, args.delay) for lic in args.licenses]:
            f.result()
    done.set()
    if args.push_every:
        git_push("final")
    log(f"finished in {(time.time() - start) / 60:.1f} min: {stats}")


if __name__ == "__main__":
    sys.exit(main())
