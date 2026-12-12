"""Collect candidate models from Poly Haven (all CC0).

Usage:
  python3 scripts/collect_polyhaven.py [--query chair] [--download] [--res 1k]

Downloads are glTF (one .gltf plus its .bin and textures) into models/<id>/.
"""
import argparse
import sys

from lib import LICENSES, MODELS, download, http_json, save_entry, slugify, tokens

API = "https://api.polyhaven.com"


def to_entry(asset_id, info):
    lic_id, lic_url = LICENSES["cc0"]
    authors = ", ".join(info.get("authors") or {}) or "Poly Haven"
    cats = info.get("categories") or []
    return {
        "id": f"polyhaven-{slugify(asset_id)}",
        "name": info["name"],
        "aliases": [],
        "category": cats[0] if cats else "uncategorized",
        "tags": sorted(set(info.get("tags") or []) | set(cats)),
        "source": {
            "site": "polyhaven",
            "url": f"https://polyhaven.com/a/{asset_id}",
            "author": authors,
        },
        "license": {"id": lic_id, "url": lic_url},
        "status": "candidate",
    }


def fetch_gltf(asset_id, entry, res):
    files = http_json(f"{API}/files/{asset_id}")
    gltf = files["gltf"].get(res) or next(iter(files["gltf"].values()))
    main = gltf["gltf"]
    folder = MODELS / entry["id"]
    sha, size = download(main["url"], folder / f"{asset_id}.gltf")
    for rel, inc in (main.get("include") or {}).items():
        _, inc_size = download(inc["url"], folder / rel)
        size += inc_size
    entry["file"] = {"path": f"{entry['id']}/{asset_id}.gltf", "format": "gltf",
                     "sha256": sha, "size_bytes": size}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--query", help="only keep assets whose name, tags or categories match")
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--res", default="1k", help="texture resolution: 1k, 2k, 4k")
    args = ap.parse_args()

    assets = http_json(f"{API}/assets?t=models")
    want = tokens(args.query) if args.query else None
    count = 0
    for asset_id, info in sorted(assets.items()):
        hay = tokens(" ".join([info["name"], *(info.get("tags") or []), *(info.get("categories") or [])]))
        if want and not want <= hay:
            continue
        entry = to_entry(asset_id, info)
        if args.download:
            fetch_gltf(asset_id, entry, args.res)
        wrote = save_entry(entry)
        count += 1
        print(f"{'saved  ' if wrote else 'kept   '} {entry['id']}  {entry['name']}")
    print(f"{count} asset(s)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
