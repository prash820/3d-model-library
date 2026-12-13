"""Build the static catalog browser for GitHub Pages into _site/.

  python3 scripts/build_site.py [--out _site]

Output
  index.html, app.js, style.css   copied from site/
  data/meta.json                  totals, sources, licenses, chunk size, build time
  data/flags.txt                  one character per model: filter bits (see FLAG_* below)
  data/r/<n>.json                 model records, CHUNK per file, most popular first
  data/t/<xx>.json                word index for words starting with <xx>:
                                  {word: [name_ids, tag_ids]}, ids delta-encoded

Record ids are positions in popularity order, so smaller id = more popular, and
search results come out ranked by simply sorting ids.
"""
import argparse
import gzip
import json
import os
import re
import shutil
import time
from collections import Counter, defaultdict
from pathlib import Path

from lib import COMMERCIAL_OK, LICENSES, MODIFIABLE_OK, ROOT, iter_catalog

CHUNK = 500
MAX_POSTINGS = 5000          # per word and field; keeps the most popular models
SOURCES = ["sketchfab", "polyhaven", "khronos", "nasa", "gso", "gazebo", "opengameart"]
# flags char = chr(48 + bits): bits 0-2 source index, 3 commercial ok, 4 modifiable, 5 animated
WORD = re.compile(r"[a-z0-9]+")
STATUS_ORDER = {"approved": 0, "candidate": 1}


def words(text):
    return {w for w in WORD.findall((text or "").lower()) if len(w) > 1 or w.isdigit()}


def shard_key(word, n=2):
    return word[:n] if len(word) >= n else word + "_" * (n - len(word))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "_site"))
    ap.add_argument("--chunk", type=int, default=CHUNK, help="records per data/r file")
    ap.add_argument("--shard-len", type=int, default=2, choices=[1, 2],
                    help="word-prefix length per index file (1 = fewer, larger files)")
    args = ap.parse_args()
    out = Path(args.out)
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(ROOT / "site", out)
    (out / "data" / "r").mkdir(parents=True)
    (out / "data" / "t").mkdir(parents=True)

    models = [r for r in iter_catalog() if r["status"] != "rejected"]
    # Models copied into our own bucket download from there (scripts/mirror_models.py).
    mirror_base = (os.environ.get("MIRROR_PUBLIC_URL") or "").rstrip("/")
    mirrored = {}
    if mirror_base:
        for path in sorted((ROOT / "catalog" / "mirror").glob("*.jsonl.gz")):
            with gzip.open(path, "rt") as f:
                for line in f:
                    m = json.loads(line)
                    mirrored[m["id"]] = m["key"]
    models.sort(key=lambda r: (STATUS_ORDER.get(r["status"], 2), -(r["likes"] or 0), -(r["views"] or 0), r["name"].lower()))

    flags = []
    by_source, by_license = Counter(), Counter()
    postings = defaultdict(lambda: ([], []))
    for i, r in enumerate(models):
        src = SOURCES.index(r["source"]) if r["source"] in SOURCES else 7
        bits = src | (8 if r["license"] in COMMERCIAL_OK else 0) | (16 if r["license"] in MODIFIABLE_OK else 0) \
            | (32 if r["animated"] else 0)
        flags.append(chr(48 + bits))
        by_source[r["source"]] += 1
        by_license[r["license"]] += 1
        name_words = words(r["name"]) | set().union(*(words(a) for a in r["aliases"]))
        for w in name_words:
            postings[w][0].append(i)
        for w in words(" ".join(r["tags"]) + " " + r["category"]) - name_words:
            postings[w][1].append(i)

    chunk = args.chunk
    for n in range(0, len(models), chunk):
        rows = []
        for r in models[n:n + chunk]:
            default_url = r["source"] == "sketchfab" and r["url"] == f"https://sketchfab.com/3d-models/{r['uid']}"
            direct = r["download"] if (r["download"] or "").startswith("http") else ""
            if r["id"] in mirrored:
                direct = "~" + mirrored[r["id"]]
            rows.append([r["name"], r["source"], r["uid"], r["license"], r["author"] or "", r["likes"],
                         r["faces"], r["thumb"] or "", "" if default_url else r["url"], direct,
                         r["format"] or "", r["glb_bytes"], r["status"]])
        (out / "data" / "r" / f"{n // chunk}.json").write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")))

    shards = defaultdict(dict)
    for w, (name_ids, tag_ids) in postings.items():
        enc = []
        for ids in (name_ids[:MAX_POSTINGS], tag_ids[:MAX_POSTINGS]):
            prev, d = 0, []
            for x in ids:
                d.append(x - prev)
                prev = x
            enc.append(d)
        shards[shard_key(w, args.shard_len)][w] = enc
    for key, table in shards.items():
        (out / "data" / "t" / f"{key}.json").write_text(json.dumps(table, separators=(",", ":")))

    (out / "data" / "flags.txt").write_text("".join(flags))
    meta = {
        "total": len(models), "chunk": chunk, "shard_len": args.shard_len, "built": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
        "sources": SOURCES, "by_source": dict(by_source.most_common()),
        "licenses": {slug: {"label": LICENSES.get(slug, (slug, None))[0], "url": LICENSES.get(slug, (None, None))[1],
                            "commercial": slug in COMMERCIAL_OK, "modifiable": slug in MODIFIABLE_OK,
                            "attribution": slug not in ("cc0", "nasa", "free-st"), "count": c}
                     for slug, c in by_license.most_common()},
        "shards": sorted(shards),
        "mirror": mirror_base, "mirrored": len(mirrored),
    }
    (out / "data" / "meta.json").write_text(json.dumps(meta, indent=1))
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    print(f"built {out}: {len(models)} models, {len(postings)} words, {len(shards)} index shards, {size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
