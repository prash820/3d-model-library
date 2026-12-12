"""Collect candidate models from the Sketchfab Data API.

Usage:
  python3 scripts/collect_sketchfab.py "bugatti veyron" [--count 10] [--allow-nc] [--download]

Only downloadable models with an allowed license are kept. Entries are written as
status "candidate"; approve them with scripts/catalog.py after review.
"""
import argparse
import re
import sys
import urllib.parse

from lib import (LICENSES, MODELS, NON_COMMERCIAL, download, http_json, save_entry,
                 sketchfab_headers, slugify)

API = "https://api.sketchfab.com/v3"

CATEGORY_MAP = {
    "cars-vehicles": "vehicle",
    "animals-pets": "animal",
    "architecture": "architecture",
    "furniture-home": "furniture",
    "food-drink": "food",
    "electronics-gadgets": "electronics",
    "weapons-military": "military",
    "people": "people",
    "nature-plants": "nature",
}


# Search results carry the license label (not its slug).
LABEL_TO_SLUG = {
    "CC0 Public Domain": "cc0",
    "CC Attribution": "by",
    "CC Attribution-ShareAlike": "by-sa",
    "CC Attribution-NonCommercial": "by-nc",
    "CC Attribution-NonCommercial-ShareAlike": "by-nc-sa",
    "CC Attribution-NoDerivs": "by-nd",
    "CC Attribution-NonCommercial-NoDerivs": "by-nc-nd",
    "Free Standard": "free-st",
}


def license_slug(m):
    lic = m.get("license") or {}
    return lic.get("slug") or LABEL_TO_SLUG.get(lic.get("label"))


def aliases_for(name):
    out = set()
    stripped = re.sub(r"^\s*(19|20)\d{2}\s+", "", name).strip()  # "2009 Bugatti Veyron"
    if stripped and stripped != name:
        out.add(stripped)
    return sorted(out)


def to_entry(m):
    lic_slug = license_slug(m)
    lic_id, lic_url = LICENSES[lic_slug]
    user = m["user"]
    cats = [c.get("slug") or c.get("name") for c in m.get("categories") or []]
    cats = [c for c in cats if c]
    category = next((CATEGORY_MAP[c] for c in cats if c in CATEGORY_MAP), cats[0] if cats else "uncategorized")
    return {
        "id": f"sketchfab-{slugify(m['name'])}-{m['uid'][:8]}",
        "name": m["name"].strip(),
        "aliases": aliases_for(m["name"]),
        "category": category,
        "tags": sorted({t["name"] for t in m.get("tags") or []})[:30],
        "source": {
            "site": "sketchfab",
            "url": m["viewerUrl"],
            "author": user.get("displayName") or user["username"],
            "author_url": user["profileUrl"],
        },
        "license": {
            "id": lic_id,
            "url": lic_url,
            "attribution": f"\"{m['name'].strip()}\" by {user.get('displayName') or user['username']} "
                           f"({m['viewerUrl']}), licensed under {lic_id}",
        },
        "status": "candidate",
    }


def search(query, count, allowed):
    # The API takes only one license per query, so filter licenses here instead.
    params = {"type": "models", "q": query, "downloadable": "true", "count": 24}
    url = f"{API}/search?{urllib.parse.urlencode(params)}"
    found = []
    while url and len(found) < count:
        page = http_json(url, sketchfab_headers())
        for m in page.get("results", []):
            if license_slug(m) in allowed:
                found.append(m)
        url = page.get("next")
    return found[:count]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("query")
    ap.add_argument("--count", type=int, default=10)
    ap.add_argument("--allow-nc", action="store_true", help="also keep non-commercial licenses")
    ap.add_argument("--download", action="store_true", help="download the .glb of each model")
    args = ap.parse_args()

    allowed = set(LICENSES) - (set() if args.allow_nc else NON_COMMERCIAL)
    models = search(args.query, args.count, allowed)
    if not models:
        print("no matching downloadable models with an allowed license", file=sys.stderr)
        return 1
    for m in models:
        entry = to_entry(m)
        if args.download:
            links = http_json(f"{API}/models/{m['uid']}/download", sketchfab_headers())
            glb = links.get("glb")
            if glb:
                rel = f"{entry['id']}.glb"
                sha, size = download(glb["url"], MODELS / rel)
                entry["file"] = {"path": rel, "format": "glb", "sha256": sha, "size_bytes": size}
        if m.get("faceCount"):
            entry.setdefault("file", {})["triangles"] = m["faceCount"]
        wrote = save_entry(entry)
        print(f"{'saved  ' if wrote else 'kept   '} {entry['id']}  [{entry['license']['id']}]  {entry['name']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
