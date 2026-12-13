"""Shared helpers: paths, catalog entry I/O, HTTP, name normalisation."""
import gzip
import hashlib
import json
import os
import re
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENTRIES = ROOT / "catalog" / "entries"
SCHEMA = ROOT / "catalog" / "schema.json"
MODELS = ROOT / "models"

USER_AGENT = "3d-model-library/0.1"

# Every free license we record: slug -> (schema id, terms URL).
# Use-time filters decide what a product may use (see LICENSING.md).
LICENSES = {
    "cc0": ("CC0-1.0", "https://creativecommons.org/publicdomain/zero/1.0/"),
    "by": ("CC-BY-4.0", "https://creativecommons.org/licenses/by/4.0/"),
    "by-sa": ("CC-BY-SA-4.0", "https://creativecommons.org/licenses/by-sa/4.0/"),
    "by-nd": ("CC-BY-ND-4.0", "https://creativecommons.org/licenses/by-nd/4.0/"),
    "by-nc": ("CC-BY-NC-4.0", "https://creativecommons.org/licenses/by-nc/4.0/"),
    "by-nc-sa": ("CC-BY-NC-SA-4.0", "https://creativecommons.org/licenses/by-nc-sa/4.0/"),
    "by-nc-nd": ("CC-BY-NC-ND-4.0", "https://creativecommons.org/licenses/by-nc-nd/4.0/"),
    "free-st": ("Sketchfab-Free-Standard", "https://sketchfab.com/licenses"),
}
NON_COMMERCIAL = {"by-nc", "by-nc-sa", "by-nc-nd"}
NO_DERIVATIVES = {"by-nd", "by-nc-nd"}


def http_json(url, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def download(url, dest: Path):
    """Download url to dest; return (sha256, size)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    h = hashlib.sha256()
    size = 0
    with urllib.request.urlopen(req, timeout=300) as resp, open(dest, "wb") as out:
        while chunk := resp.read(1 << 16):
            out.write(chunk)
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


def slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:80] or "model"


def normalize(text):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower()).split())


def tokens(text):
    return set(normalize(text).split())


def load_entries():
    return [json.loads(p.read_text()) for p in sorted(ENTRIES.glob("*.json"))]


def entry_path(entry_id):
    return ENTRIES / f"{entry_id}.json"


def save_entry(entry, overwrite=False):
    """Write an entry. A reviewed entry is never clobbered unless overwrite=True;
    only newly downloaded file info is merged into it. Returns True if fully written."""
    path = entry_path(entry["id"])
    if path.exists() and not overwrite:
        existing = json.loads(path.read_text())
        if existing.get("status") != "candidate":
            if entry.get("file", {}).get("path"):
                existing["file"] = {**existing.get("file", {}), **entry["file"]}
                path.write_text(json.dumps(existing, indent=2, ensure_ascii=False) + "\n")
            return False
    ENTRIES.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entry, indent=2, ensure_ascii=False) + "\n")
    return True


def sketchfab_headers():
    # In the cloud environment the proxy injects the token for api.sketchfab.com.
    # Locally, set SKETCHFAB_TOKEN.
    token = os.environ.get("SKETCHFAB_TOKEN")
    return {"Authorization": f"Token {token}"} if token else {}


# --- unified catalog view -------------------------------------------------------------
# Licenses cleared for commercial use / modification. Anything not listed (custom EULAs,
# "unknown") is excluded by those filters.
COMMERCIAL_OK = {"cc0", "by", "by-3", "by-sa", "by-nd", "free-st", "nasa"}
MODIFIABLE_OK = {"cc0", "by", "by-3", "by-sa", "by-nc", "by-nc-sa", "free-st", "nasa"}
LICENSES["by-3"] = ("CC-BY-3.0", "https://creativecommons.org/licenses/by/3.0/")
LICENSES["nasa"] = ("NASA-Media-Usage", "https://www.nasa.gov/nasa-brand-center/images-and-media/")

CATEGORY_MAP = {"cars-vehicles": "vehicle", "animals-pets": "animal", "furniture-home": "furniture",
                "food-drink": "food", "electronics-gadgets": "electronics",
                "weapons-military": "military", "nature-plants": "nature"}
_UID_RE = re.compile(r"([0-9a-f]{32})")


def license_label(slug):
    return LICENSES.get(slug, (slug, None))[0]


def aliases_for(name):
    stripped = re.sub(r"^\s*(19|20)\d{2}\s+", "", name).strip()  # "2009 Bugatti Veyron"
    return [stripped] if stripped and stripped != name else []


def bulk_shards():
    """Every harvested shard: catalog/<source>/**/*.jsonl.gz (catalog/mirror holds file manifests, not models)."""
    return sorted(p for p in (ROOT / "catalog").glob("**/*.jsonl.gz")
                  if p.relative_to(ROOT / "catalog").parts[0] != "mirror")


def _curated_key(source, url):
    if source == "sketchfab":
        m = _UID_RE.search(url or "")
        return ("sketchfab", m.group(1)) if m else None
    return (source, (url or "").rstrip("/"))


def iter_catalog():
    """Yield one normalized dict per model across all sources, curated entries merged in.

    Keys: id uid source name aliases tags category license author url likes views faces
          glb_bytes animated published thumb download format status
    """
    curated = {}
    for e in load_entries():
        curated[_curated_key(e["source"]["site"], e["source"]["url"])] = e
    seen = set()
    for path in bulk_shards():
        with gzip.open(path, "rt") as f:
            for line in f:
                if not line.strip():
                    continue
                r = json.loads(line)
                source = r.get("source", "sketchfab")
                url = r.get("url") or f"https://sketchfab.com/3d-models/{r['uid']}"
                rec = {
                    "id": f"{source}-{r['uid']}", "uid": r["uid"], "source": source,
                    "name": r["name"] or "(untitled)", "aliases": aliases_for(r["name"] or ""),
                    "tags": r.get("tags") or [],
                    "category": next((CATEGORY_MAP.get(c, c) for c in r.get("categories") or []), "uncategorized"),
                    "license": r.get("license") or "unknown", "author": r.get("author"), "url": url,
                    "likes": r.get("likes") or 0, "views": r.get("views") or 0, "faces": r.get("faces"),
                    "glb_bytes": r.get("glb_bytes"), "animated": bool(r.get("animated")),
                    "published": r.get("published") or "", "thumb": r.get("thumb"),
                    "download": r.get("download") or (f"sketchfab:{r['uid']}" if source == "sketchfab" else None),
                    "format": r.get("format") or ("glb" if source == "sketchfab" else None),
                    "status": "candidate",
                }
                cur = curated.pop(_curated_key(source, url), None)
                if cur:  # curated entry wins on identity, status, aliases, license
                    rec.update(id=cur["id"], name=cur["name"], status=cur["status"], category=cur["category"],
                               aliases=sorted(set(cur["aliases"]) | set(rec["aliases"])))
                if rec["id"] in seen:
                    continue
                seen.add(rec["id"])
                yield rec
    for e in curated.values():  # curated entries with no harvested record
        f = e.get("file") or {}
        site = e["source"]["site"]
        m = _UID_RE.search(e["source"]["url"]) if site == "sketchfab" else None
        slug = {v[0]: k for k, v in LICENSES.items()}.get(e["license"]["id"], e["license"]["id"])
        yield {
            "id": e["id"], "uid": m.group(1) if m else e["id"], "source": site, "name": e["name"],
            "aliases": e["aliases"], "tags": e.get("tags", []), "category": e["category"],
            "license": slug, "author": e["source"]["author"], "url": e["source"]["url"], "likes": 0,
            "views": 0, "faces": f.get("triangles"), "glb_bytes": f.get("size_bytes"), "animated": False,
            "published": "", "thumb": None,
            "download": f"sketchfab:{m.group(1)}" if m else (f"polyhaven:{e['source']['url'].rstrip('/').rsplit('/', 1)[-1]}" if site == "polyhaven" else None),
            "format": f.get("format") or ("glb" if m else None), "status": e["status"],
        }
