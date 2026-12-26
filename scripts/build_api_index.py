"""Build the search index that the API and MCP server (api/) ship with.

  python3 scripts/build_api_index.py [--out api/index]

Runs on every deploy, so the API always serves the catalog that is in this repo. Same
records, license rules and name scoring as catalog.py; only the storage differs: small
static files that a Cloudflare Worker can read in a few milliseconds, with no database.

Models are numbered in popularity order (approved first, then likes, then views).
  meta.json        totals, sources, licenses, sizes used by the reader
  rank.bin         8 bytes per model: flags u16, name words u8, shortest alias words u8,
                   likes u8 (log scale), faces u24 (0 = unknown). Little-endian.
  w/<bucket>.json  {word: [ids by name, ids by tag]}, ids delta-encoded
  i/<bucket>.json  {model id: number}
  r/<n>.json       full records, CHUNK per file
"""
import argparse
import json
import math
import re
import shutil
import struct
import time
from collections import Counter, defaultdict
from pathlib import Path

from lib import COMMERCIAL_OK, LICENSES, MODIFIABLE_OK, ROOT, iter_catalog, tokens

CHUNK = 64
BUCKETS = 2048
SOURCES = ["sketchfab", "polyhaven", "khronos", "nasa", "gso", "gazebo", "opengameart"]
STATUS_ORDER = {"approved": 0, "candidate": 1}
COMMERCIAL, MODIFIABLE, ANIMATED, APPROVED, NOAI, OPEN, GLB = (1 << b for b in range(3, 10))


def bucket(text):
    """FNV-1a, mirrored by bucket() in api/src/catalog.js."""
    h = 0x811C9DC5
    for b in text.encode():
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h % BUCKETS


def is_noai(r):
    """Sketchfab's terms bar NoAI-tagged models from being used as input to generative AI."""
    return r["source"] == "sketchfab" and any(re.sub(r"[^a-z]", "", t.lower()) == "noai" for t in r["tags"])


def delivers_glb(r):
    # Multi-file glTF (Poly Haven, some Khronos) is packed into one .glb by the API.
    return r["format"] in ("glb", "gltf")


def flags(r):
    bits = SOURCES.index(r["source"])
    for on, bit in ((r["license"] in COMMERCIAL_OK, COMMERCIAL), (r["license"] in MODIFIABLE_OK, MODIFIABLE),
                    (r["animated"], ANIMATED), (r["status"] == "approved", APPROVED), (is_noai(r), NOAI),
                    (r["source"] != "sketchfab", OPEN), (delivers_glb(r), GLB)):
        if on:
            bits |= bit
    return bits


def deltas(ids):
    prev, out = 0, []
    for x in ids:
        out.append(x - prev)
        prev = x
    return out


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "api" / "index"))
    out = Path(ap.parse_args().out)
    if out.exists():
        shutil.rmtree(out)
    for d in "wir":
        (out / d).mkdir(parents=True)

    models = [r for r in iter_catalog() if r["status"] != "rejected" and r["download"] and r["source"] in SOURCES]
    models.sort(key=lambda r: (STATUS_ORDER.get(r["status"], 2), -r["likes"], -r["views"], r["name"].lower(), r["id"]))

    rank = bytearray()
    words, ids = defaultdict(lambda: ([], [])), defaultdict(dict)
    for n, r in enumerate(models):
        name = tokens(r["name"])
        split = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", r["name"])  # "VendingMachine" -> "Vending Machine"
        aliases = [t for t in map(tokens, [*r["aliases"], *([split] if split != r["name"] else [])]) if t]
        name_words = name.union(*aliases)
        for w in name_words:
            words[w][0].append(n)
        for w in tokens(" ".join(r["tags"]) + " " + r["category"]) - name_words:
            words[w][1].append(n)
        ids[bucket(r["id"])][r["id"]] = n
        rank += struct.pack("<HBBBBH", flags(r), min(len(name), 255), min((len(a) for a in aliases), default=0),
                            min(255, round(20 * math.log2(1 + r["likes"]))),
                            min(r["faces"] or 0, 0xFFFFFF) & 0xFF, min(r["faces"] or 0, 0xFFFFFF) >> 8)
    (out / "rank.bin").write_bytes(rank)

    for n in range(0, len(models), CHUNK):
        dump(out / "r" / f"{n // CHUNK}.json", [
            {"id": r["id"], "uid": r["uid"], "source": r["source"], "name": r["name"], "author": r["author"],
             "license": r["license"], "url": r["url"], "download": r["download"], "format": r["format"],
             "category": r["category"], "tags": r["tags"], "faces": r["faces"], "bytes": r["glb_bytes"],
             "animated": r["animated"], "likes": r["likes"], "thumbnail": r["thumb"], "status": r["status"],
             "noai": is_noai(r)} for r in models[n:n + CHUNK]])

    tables = [{} for _ in range(BUCKETS)]
    for w, (by_name, by_tag) in words.items():
        tables[bucket(w)][w] = [deltas(by_name), deltas(by_tag)]
    for b in range(BUCKETS):
        dump(out / "w" / f"{b}.json", tables[b])
        dump(out / "i" / f"{b}.json", ids.get(b, {}))

    licenses = Counter(r["license"] for r in models)
    dump(out / "meta.json", {
        "total": len(models), "chunk": CHUNK, "buckets": BUCKETS, "sources": SOURCES,
        "built": time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime()),
        "by_source": dict(Counter(r["source"] for r in models).most_common()),
        "noai": sum(map(is_noai, models)),
        "licenses": {s: {"id": LICENSES.get(s, (s, None))[0], "url": LICENSES.get(s, (s, None))[1],
                         "commercial": s in COMMERCIAL_OK, "modifiable": s in MODIFIABLE_OK, "models": c}
                     # every license, not only those in use: Sketchfab authors can change theirs
                     for s, c in {**dict.fromkeys(LICENSES, 0), **licenses}.items()},
    })
    files = [p for p in out.rglob("*") if p.is_file()]
    print(f"built {out}: {len(models)} models, {len(words)} words, {len(files)} files, "
          f"{sum(p.stat().st_size for p in files) / 1e6:.1f} MB, largest {max(p.stat().st_size for p in files) / 1e3:.0f} KB")


if __name__ == "__main__":
    main()
