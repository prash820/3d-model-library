"""Shared helpers: paths, catalog entry I/O, HTTP, name normalisation."""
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
