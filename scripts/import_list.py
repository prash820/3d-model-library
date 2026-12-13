"""Import a ranked list of free 3D models (CSV) into the catalog.

  python3 scripts/import_list.py LIST.csv [--name instinct-22422]

Expected columns (the "free-3d-models-22422" list format):
  rank, score, name, author, library, licence, format, triangles, animated, category,
  download_url, source_page, credit_line, ...

What gets written:
  * Sketchfab rows we don't already have -> catalog/sketchfab/import/<name>.jsonl.gz
  * rows from libraries we don't harvest ourselves (Google Scanned Objects, Fuel/Gazebo,
    OpenGameArt) -> catalog/<source>/<name>.jsonl.gz
Rows from sources we already collect directly (Poly Haven, NASA, Khronos) are skipped:
our own collectors have richer data for those. Only free licenses are accepted.
"""
import argparse
import csv
import gzip
import json
import re
import sys
from collections import Counter
from urllib.parse import unquote, urlparse

from lib import ROOT, iter_catalog

LIBRARIES = {"Sketchfab": "sketchfab", "Google Scanned Objects": "gso",
             "Fuel / Gazebo": "gazebo", "OpenGameArt": "opengameart"}
LICENCES = {"CC0 1.0": "cc0", "Public domain": "cc0", "CC-BY 4.0": "by", "CC-BY 3.0": "by-3"}
FORMATS = [("glb", "glb"), ("gltf", "gltf"), ("dae", "dae"), ("collada", "dae"), ("obj", "obj")]
# List category labels -> Sketchfab category slugs (what the rest of the catalog uses).
CATEGORIES = [
    ("animal", "animals-pets"), ("architecture", "architecture"), ("art", "art-abstract"),
    ("decor", "art-abstract"), ("car", "cars-vehicles"), ("vehicle", "cars-vehicles"),
    ("character", "characters-creatures"), ("people", "people"), ("action figure", "characters-creatures"),
    ("heritage", "cultural-heritage-history"), ("electronic", "electronics-gadgets"),
    ("appliance", "electronics-gadgets"), ("camera", "electronics-gadgets"), ("keyboard", "electronics-gadgets"),
    ("mouse", "electronics-gadgets"), ("headphone", "electronics-gadgets"), ("fashion", "fashion-style"),
    ("apparel", "fashion-style"), ("shoe", "fashion-style"), ("hat", "fashion-style"), ("bag", "fashion-style"),
    ("food", "food-drink"), ("bottle", "food-drink"), ("furniture", "furniture-home"),
    ("lighting", "furniture-home"), ("music", "music"), ("nature", "nature-plants"),
    ("places", "places-travel"), ("science", "science-technology"), ("robot", "science-technology"),
    ("space", "science-technology"), ("sport", "sports-fitness"), ("weapon", "weapons-military"),
    ("news", "news-politics"), ("toy", "toys"), ("lego", "toys"), ("board game", "toys"),
]


def slug_from_page(url):
    path = unquote(urlparse(url).path).rstrip("/")
    return re.sub(r"[^A-Za-z0-9._-]+", "_", path.split("/models/", 1)[-1] if "/models/" in path
                  else path.rsplit("/", 1)[-1]).strip("_")


def category(label):
    low = label.lower()
    return next((slug for key, slug in CATEGORIES if key in low), None)


def fmt(label):
    low = label.lower()
    return next((f for key, f in FORMATS if key in low), None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--name", default="instinct-22422", help="output file name (no extension)")
    args = ap.parse_args()

    have = {r["id"] for r in iter_catalog()}
    have_uids = {r["uid"] for r in iter_catalog() if r["source"] == "sketchfab"}
    out, skipped = {}, Counter()
    for row in csv.DictReader(open(args.csv, encoding="utf-8")):
        source = LIBRARIES.get(row["library"])
        lic = LICENCES.get(row["licence"])
        if not source:
            skipped["source we collect ourselves"] += 1
            continue
        if not lic:
            skipped[f"licence {row['licence']}"] += 1
            continue
        if source == "sketchfab":
            m = re.search(r"([0-9a-f]{32})", row["source_page"])
            if not m:
                skipped["no sketchfab id"] += 1
                continue
            uid = m.group(1)
            if uid in have_uids:
                skipped["already in catalog"] += 1
                continue
            have_uids.add(uid)
        else:
            uid = slug_from_page(row["source_page"])
            if f"{source}-{uid}" in have:
                skipped["already in catalog"] += 1
                continue
            have.add(f"{source}-{uid}")
        cat = category(row["category"])
        rec = {
            "source": source, "uid": uid, "name": row["name"].strip(),
            "tags": [t for t in (row["category"].lower(),) if t and t != "uncategorised"],
            "categories": [cat] if cat else [],
            "license": lic,
            "author": re.sub(r"\s*\(Google Scanned Objects\)$", "", row["author"]) or None,
            "likes": 0, "views": 0,
            "faces": int(row["triangles"]) if row["triangles"].isdigit() else None,
            "glb_bytes": None, "animated": row["animated"] == "Yes", "published": "", "thumb": None,
            "list_rank": int(row["rank"]), "list_score": float(row["score"] or 0),
        }
        if source != "sketchfab":
            rec.update(url=row["source_page"], download=row["download_url"] or None, format=fmt(row["format"]))
        out.setdefault(source, []).append(rec)

    for source, rows in out.items():
        path = ROOT / "catalog" / source / ("import" if source == "sketchfab" else "") / f"{args.name}.jsonl.gz"
        path.parent.mkdir(parents=True, exist_ok=True)
        rows.sort(key=lambda r: r["list_rank"])
        with open(path, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", mtime=0) as gz:
            gz.write(("\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows) + "\n").encode())
        print(f"{source:12} {len(rows):6} new -> {path.relative_to(ROOT)}")
    for why, n in skipped.most_common():
        print(f"skipped {n:6}: {why}")


if __name__ == "__main__":
    sys.exit(main())
