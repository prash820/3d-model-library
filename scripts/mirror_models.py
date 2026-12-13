"""Copy model files into our own S3-compatible bucket (Cloudflare R2 or AWS S3).

  python3 scripts/mirror_models.py [--max-mb 50] [--limit N] [--max-hours H] [--dest-dir DIR]

Most-liked models go first, so whatever budget you stop at covers the best models.
Each file is stored as  <source>/<uid>.<ext>  (e.g. sketchfab/0d0ad1cd....glb) and
recorded in an immutable manifest shard  catalog/mirror/<run-timestamp>.jsonl.gz :
  {"id": "sketchfab-<uid>", "key": "sketchfab/<uid>.glb", "bytes": n, "sha256": "..."}
build_site.py points the Download button at MIRROR_PUBLIC_URL/<key> for mirrored models.

Only single-file models are mirrored (Sketchfab .glb, NASA/Khronos direct files);
multi-file Poly Haven glTFs keep their original links.

Bucket settings come from the environment:
  MIRROR_BUCKET        bucket name
  MIRROR_ENDPOINT      S3 endpoint; for R2: https://<account-id>.r2.cloudflarestorage.com
                       (leave unset for AWS S3)
  AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY   bucket credentials (R2 API tokens use these too)
  SKETCHFAB_TOKEN      Sketchfab API token (needed for Sketchfab download links)
--dest-dir writes files to a local folder instead of the bucket (for testing).
"""
import argparse
import gzip
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from lib import ROOT, USER_AGENT, iter_catalog, sketchfab_headers

MANIFESTS = ROOT / "catalog" / "mirror"
CONTENT_TYPES = {"glb": "model/gltf-binary", "stl": "model/stl", "blend": "application/x-blender",
                 "3ds": "application/x-3ds", "obj": "model/obj", "fbx": "application/octet-stream"}


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def mirrored_ids():
    done = set()
    for path in MANIFESTS.glob("*.jsonl.gz"):
        with gzip.open(path, "rt") as f:
            done.update(json.loads(line)["id"] for line in f)
    return done


def request(url, headers=None, timeout=60):
    """urlopen with backoff on 429/5xx; returns the open response."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    for attempt in range(8):
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                wait = int(e.headers.get("Retry-After") or 0) or min(1800, 60 * 2 ** attempt)
                log(f"HTTP {e.code} from {url.split('?')[0]}: waiting {wait}s")
                time.sleep(wait)
                continue
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            wait = min(300, 5 * 2 ** attempt)
            log(f"network error {e}: waiting {wait}s")
            time.sleep(wait)
    raise RuntimeError(f"giving up on {url.split('?')[0]}")


def source_url(r):
    """(url, extension) of the single file to mirror, or None."""
    dl = r["download"] or ""
    if dl.startswith("sketchfab:"):
        with request(f"https://api.sketchfab.com/v3/models/{dl.split(':', 1)[1]}/download",
                     sketchfab_headers()) as resp:
            links = json.load(resp)
        return (links["glb"]["url"], "glb") if "glb" in links else None
    if dl.startswith("http"):
        ext = dl.rsplit(".", 1)[-1].lower()
        return (dl, ext) if ext in CONTENT_TYPES else None
    return None


def fetch_to(url, path):
    h, size = hashlib.sha256(), 0
    with request(url, timeout=600) as resp, open(path, "wb") as out:
        while chunk := resp.read(1 << 20):
            h.update(chunk)
            size += len(chunk)
            out.write(chunk)
    return h.hexdigest(), size


class Store:
    def __init__(self, dest_dir):
        self.dest = Path(dest_dir) if dest_dir else None
        if not self.dest:
            import boto3  # only needed for real uploads
            self.bucket = os.environ["MIRROR_BUCKET"]
            self.s3 = boto3.client("s3", endpoint_url=os.environ.get("MIRROR_ENDPOINT") or None,
                                   region_name=os.environ.get("MIRROR_REGION") or "auto")

    def put(self, path, key, ext):
        if self.dest:
            (self.dest / key).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, self.dest / key)
        else:
            self.s3.upload_file(str(path), self.bucket, key, ExtraArgs={
                "ContentType": CONTENT_TYPES.get(ext, "application/octet-stream"),
                "CacheControl": "public, max-age=31536000, immutable"})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-mb", type=float, default=50, help="skip models whose file is larger than this")
    ap.add_argument("--limit", type=int, default=0, help="stop after mirroring this many; 0 = no limit")
    ap.add_argument("--max-hours", type=float, default=0, help="stop after this long; 0 = no limit")
    ap.add_argument("--delay", type=float, default=2.0, help="seconds between Sketchfab API calls")
    ap.add_argument("--flush-every", type=int, default=200, help="models per manifest shard")
    ap.add_argument("--dest-dir", help="write to this folder instead of the bucket")
    args = ap.parse_args()
    stop_at = time.time() + args.max_hours * 3600 if args.max_hours else None
    store = Store(args.dest_dir)
    done = mirrored_ids()
    max_bytes = args.max_mb * 1e6

    todo = [r for r in iter_catalog()
            if r["id"] not in done and r["status"] != "rejected"
            and (r["glb_bytes"] or 0) <= max_bytes
            and ((r["download"] or "").startswith(("sketchfab:", "http")))]
    todo.sort(key=lambda r: (r["status"] != "approved", -(r["likes"] or 0), -(r["views"] or 0)))
    log(f"{len(done)} already mirrored, {len(todo)} candidates up to {args.max_mb:g} MB")

    MANIFESTS.mkdir(parents=True, exist_ok=True)
    rows, total, n, skipped = [], 0, 0, 0
    run_id = time.strftime("%Y%m%d-%H%M%S")

    def flush():
        nonlocal rows
        if rows:
            path = MANIFESTS / f"{run_id}-{n:06d}.jsonl.gz"
            with open(path, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", mtime=0) as gz:
                gz.write(("\n".join(json.dumps(x, separators=(",", ":")) for x in rows) + "\n").encode())
            rows = []

    with tempfile.TemporaryDirectory() as tmp:
        for r in todo:
            if (stop_at and time.time() > stop_at) or (args.limit and n >= args.limit):
                break
            try:
                if r["source"] == "sketchfab":
                    time.sleep(args.delay)
                src = source_url(r)
                if not src:
                    skipped += 1
                    continue
                url, ext = src
                path = Path(tmp) / f"file.{ext}"
                sha, size = fetch_to(url, path)
                if size > max_bytes:
                    skipped += 1
                    continue
                key = f"{r['source']}/{r['uid']}.{ext}"
                store.put(path, key, ext)
                path.unlink()
            except Exception as e:  # one bad model shouldn't stop the run
                log(f"{r['id']}: {e}")
                skipped += 1
                continue
            rows.append({"id": r["id"], "key": key, "bytes": size, "sha256": sha})
            n += 1
            total += size
            if n % 25 == 0:
                log(f"{n} mirrored, {total / 1e9:.2f} GB, {skipped} skipped")
            if len(rows) >= args.flush_every:
                flush()
    flush()
    log(f"done: {n} mirrored ({total / 1e9:.2f} GB), {skipped} skipped")


if __name__ == "__main__":
    sys.exit(main())
