"""Validate, review, index and query the catalog.

  python3 scripts/catalog.py validate
  python3 scripts/catalog.py list [--status candidate]
  python3 scripts/catalog.py approve <id> [--note "..."] [--alias "Veyron" ...]
  python3 scripts/catalog.py reject <id> [--note "..."]
  python3 scripts/catalog.py index                      # (re)build catalog/index.sqlite
  python3 scripts/catalog.py search "bugatti veyron" [--top 10] [filters]
  python3 scripts/catalog.py lookup "Bugatti Veyron" [--category vehicle] [--fetch] [filters]
  python3 scripts/catalog.py fetch <id-or-sketchfab-uid>

There are two kinds of records:
  * curated entries, catalog/entries/*.json, with a review status;
  * bulk harvested records, catalog/sketchfab/<license>/*.jsonl.gz (unreviewed).
`index` merges both into a local SQLite full-text index (git-ignored, rebuild any time).

Lookup picks one model: approved > unreviewed > rejected (never returned), then best
name match, then popularity (likes). With no index it only searches approved entries.
If nothing matches well enough it falls back to an approved entry tagged "generic"
in --category.

Filters: --commercial (exclude NC licenses), --modifiable (exclude ND licenses),
         --max-faces N, --animated
"""
import argparse
import gzip
import json
import math
import re
import sqlite3
import sys

import jsonschema

from lib import (LICENSES, MODELS, NO_DERIVATIVES, NON_COMMERCIAL, ROOT, SCHEMA, download,
                 entry_path, http_json, load_entries, normalize, save_entry, sketchfab_headers,
                 tokens)

MIN_SCORE = 0.6
INDEX = ROOT / "catalog" / "index.sqlite"
BULK = ROOT / "catalog" / "sketchfab"
LICENSE_IDS = {slug: lid for slug, (lid, _) in LICENSES.items()}
SLUG_FOR_ID = {lid: slug for slug, lid in LICENSE_IDS.items()}
UID_RE = re.compile(r"([0-9a-f]{32})")
CATEGORY_MAP = {"cars-vehicles": "vehicle", "animals-pets": "animal", "furniture-home": "furniture",
                "food-drink": "food", "electronics-gadgets": "electronics",
                "weapons-military": "military", "nature-plants": "nature"}


def cmd_validate(_):
    schema = json.loads(SCHEMA.read_text())
    validator = jsonschema.Draft202012Validator(schema)
    bad = 0
    seen = set()
    for e in load_entries():
        errors = [f"{'/'.join(map(str, err.path)) or '.'}: {err.message}" for err in validator.iter_errors(e)]
        if e.get("id") in seen:
            errors.append("duplicate id")
        seen.add(e.get("id"))
        if not entry_path(e.get("id", "")).exists():
            errors.append("file name does not match id")
        for msg in errors:
            print(f"{e.get('id')}: {msg}")
        bad += bool(errors)
    print(f"{len(seen)} entries, {bad} invalid")
    return 1 if bad else 0


def cmd_list(args):
    for e in load_entries():
        if args.status and e["status"] != args.status:
            continue
        print(f"{e['status']:9} {e['id']:60} [{e['license']['id']}] {e['name']}")
    return 0


def set_status(args, status):
    path = entry_path(args.id)
    if not path.exists():
        print(f"no entry {args.id}", file=sys.stderr)
        return 1
    e = json.loads(path.read_text())
    e["status"] = status
    if args.note:
        e["review_notes"] = args.note
    for alias in getattr(args, "alias", None) or []:
        if alias not in e["aliases"]:
            e["aliases"].append(alias)
    save_entry(e, overwrite=True)
    print(f"{args.id}: {status}")
    return 0


def score(query, entry):
    """Jaccard overlap, or 1.0 when a multi-word query is fully contained in a name
    ("Bugatti Veyron" -> "Bugatti Veyron 16.4"). A single word never gets containment
    credit, so "Bugatti" alone does not pick an arbitrary Bugatti."""
    q = tokens(query)
    best = 0.0
    for name in [entry["name"], *entry["aliases"]]:
        n = tokens(name)
        if not (q and n):
            continue
        s = len(q & n) / len(q | n)
        if len(q) >= 2 and q <= n:
            s = 1.0
        best = max(best, s)
    return best


def lookup(query, entries, category=None):
    """Return (entry, how) or (None, None)."""
    nq = normalize(query)
    for e in entries:
        if nq in {normalize(x) for x in [e["name"], *e["aliases"]]}:
            return e, "exact"
    ranked = sorted(((score(query, e), e) for e in entries), key=lambda x: -x[0])
    if ranked and ranked[0][0] >= MIN_SCORE:
        return ranked[0][1], f"fuzzy ({ranked[0][0]:.2f})"
    if category:
        for e in entries:
            if e["category"].startswith(category) and "generic" in e.get("tags", []):
                return e, "category fallback"
    return None, None


def aliases_for(name):
    stripped = re.sub(r"^\s*(19|20)\d{2}\s+", "", name).strip()  # "2009 Bugatti Veyron"
    return [stripped] if stripped and stripped != name else []


def bulk_records():
    for path in sorted(BULK.glob("*/*.jsonl.gz")):
        with gzip.open(path, "rt") as f:
            for line in f:
                if line.strip():
                    yield json.loads(line)


def cmd_index(_):
    tmp = INDEX.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    db.executescript("""
        CREATE TABLE models (id TEXT PRIMARY KEY, uid TEXT, source TEXT, name TEXT, aliases TEXT,
            tags TEXT, category TEXT, license TEXT, author TEXT, url TEXT, likes INT, views INT,
            faces INT, glb_bytes INT, animated INT, thumb TEXT, status TEXT, entry TEXT);
        CREATE INDEX models_uid ON models(uid);
        CREATE VIRTUAL TABLE fts USING fts5(name, aliases, tags, content='models', content_rowid='rowid');
    """)
    curated = {}
    for e in load_entries():
        m = UID_RE.search(e["source"]["url"]) if e["source"]["site"] == "sketchfab" else None
        uid = m.group(1) if m else None
        if uid:
            curated[uid] = e
        f = e.get("file") or {}
        db.execute("INSERT OR REPLACE INTO models VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            e["id"], uid, e["source"]["site"], e["name"], " | ".join(e["aliases"]),
            " ".join(e.get("tags", [])), e["category"], SLUG_FOR_ID.get(e["license"]["id"], e["license"]["id"]),
            e["source"]["author"], e["source"]["url"], 0, 0, f.get("triangles"), f.get("size_bytes"),
            0, None, e["status"], json.dumps(e)))
    n = 0
    for r in bulk_records():
        n += 1
        cur = curated.get(r["uid"])
        if cur:  # curated entry wins on status/aliases; take popularity from the harvest
            db.execute("UPDATE models SET likes=?, views=?, thumb=?, animated=?, faces=COALESCE(faces, ?),"
                       " glb_bytes=COALESCE(glb_bytes, ?) WHERE id=?",
                       (r["likes"], r["views"], r["thumb"], int(r["animated"]), r["faces"], r["glb_bytes"], cur["id"]))
            continue
        cats = r.get("categories") or []
        category = next((CATEGORY_MAP.get(c, c) for c in cats), "uncategorized")
        db.execute("INSERT OR IGNORE INTO models VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            f"sketchfab-{r['uid']}", r["uid"], "sketchfab", r["name"], " | ".join(aliases_for(r["name"])),
            " ".join(r["tags"]), category, r["license"], r["author"],
            f"https://sketchfab.com/3d-models/{r['uid']}", r["likes"], r["views"], r["faces"],
            r["glb_bytes"], int(r["animated"]), r["thumb"], "candidate", None))
    db.execute("INSERT INTO fts(rowid, name, aliases, tags) SELECT rowid, name, aliases, tags FROM models")
    db.commit()
    total = db.execute("SELECT COUNT(*) FROM models").fetchone()[0]
    db.close()
    tmp.replace(INDEX)
    print(f"indexed {total} models ({n} harvested records, {len(curated)} curated Sketchfab entries)")
    return 0


STATUS_RANK = {"approved": 2, "candidate": 1}


def filters_sql(args):
    where, params = ["status != 'rejected'"], []
    if args.commercial:
        where.append(f"license NOT IN ({','.join('?' * len(NON_COMMERCIAL))})")
        params += sorted(NON_COMMERCIAL)
    if args.modifiable:
        where.append(f"license NOT IN ({','.join('?' * len(NO_DERIVATIVES))})")
        params += sorted(NO_DERIVATIVES)
    if args.max_faces:
        where.append("(faces IS NULL OR faces <= ?)")
        params.append(args.max_faces)
    if args.animated:
        where.append("animated = 1")
    return " AND ".join(where), params


def search_index(query, args, limit):
    """Ranked rows for a free-text query, best first."""
    words = normalize(query).split()
    if not words:
        return []
    db = sqlite3.connect(INDEX)
    db.row_factory = sqlite3.Row
    where, params = filters_sql(args)
    rows = []
    # Prefer names/aliases containing every word; fall back to any field, then any word.
    q = [f'"{w}"' for w in words]
    for match in (f"{{name aliases}} : ({' '.join(q)})", " ".join(q), " OR ".join(q)):
        rows = db.execute(f"SELECT m.* FROM fts JOIN models m ON m.rowid = fts.rowid "
                          f"WHERE fts MATCH ? AND {where} ORDER BY bm25(fts) LIMIT 2000",
                          [match, *params]).fetchall()
        if rows:
            break
    db.close()

    def key(r):
        s = score(query, {"name": r["name"], "aliases": [a for a in (r["aliases"] or "").split(" | ") if a]})
        return (s >= MIN_SCORE, STATUS_RANK.get(r["status"], 0), round(s, 2), math.log1p(r["likes"] or 0))

    ranked = sorted(rows, key=key, reverse=True)
    return [(r, key(r)) for r in ranked[:limit]]


def row_summary(r):
    lic = r["license"]
    flags = [x for x, on in (("NC", lic in NON_COMMERCIAL), ("ND", lic in NO_DERIVATIVES)) if on]
    size = f"{r['glb_bytes'] / 1e6:.0f}MB" if r["glb_bytes"] else "?"
    return (f"{r['status']:9} {r['name'][:48]:48} {LICENSE_IDS.get(lic, lic):24} "
            f"{'/'.join(flags):5} likes={r['likes'] or 0:<6} faces={r['faces'] or '?':<8} glb={size:6} {r['url']}")


def cmd_search(args):
    if not INDEX.exists():
        print("no index yet: run `catalog.py index`", file=sys.stderr)
        return 1
    hits = search_index(args.query, args, args.top)
    for r, _ in hits:
        print(row_summary(r))
    if not hits:
        print("no match", file=sys.stderr)
    return 0 if hits else 1


def as_result(r, how):
    lic = r["license"]
    lid, terms = LICENSES.get(lic, (lic, None))
    out = {"match": how, "id": r["id"], "name": r["name"], "status": r["status"],
           "category": r["category"], "url": r["url"], "author": r["author"],
           "license": {"id": lid, "url": terms, "commercial_use": lic not in NON_COMMERCIAL,
                       "modifications": lic not in NO_DERIVATIVES},
           "likes": r["likes"], "faces": r["faces"], "glb_bytes": r["glb_bytes"], "thumbnail": r["thumb"]}
    if lic != "cc0":
        out["license"]["attribution"] = f"\"{r['name']}\" by {r['author']} ({r['url']}), licensed under {lid}"
    return out


def cmd_lookup(args):
    if INDEX.exists():
        hits = search_index(args.query, args, 1)
        if hits and hits[0][1][0]:
            r, k = hits[0]
            result = as_result(r, f"{'exact' if k[2] >= 1 else 'fuzzy'} ({k[2]:.2f})")
            if args.fetch:
                result["file"] = str(fetch(r["id"]))
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0
    entries = [e for e in load_entries() if args.all or e["status"] == "approved"]
    e, how = lookup(args.query, entries, args.category)
    if not e:
        print("no match", file=sys.stderr)
        return 1
    if args.fetch and e["source"]["site"] == "sketchfab":
        e = {**e, "fetched_file": str(fetch(e["id"]))}
    print(json.dumps({"match": how, **e}, indent=2, ensure_ascii=False))
    return 0


def resolve_uid(ident):
    m = UID_RE.search(ident)
    if m:
        return m.group(1)
    path = entry_path(ident)
    if path.exists():
        m = UID_RE.search(json.loads(path.read_text())["source"]["url"])
        if m:
            return m.group(1)
    raise SystemExit(f"cannot find a Sketchfab model for {ident!r}")


def fetch(ident):
    """Download a Sketchfab model's .glb into the models/ cache (once) and return its path."""
    uid = resolve_uid(ident)
    dest = MODELS / "sketchfab" / f"{uid}.glb"
    if dest.exists() and dest.stat().st_size:
        return dest
    links = http_json(f"https://api.sketchfab.com/v3/models/{uid}/download", sketchfab_headers())
    if not links.get("glb"):
        raise SystemExit(f"no .glb download offered for {uid} (formats: {', '.join(links)})")
    download(links["glb"]["url"], dest)
    return dest


def cmd_fetch(args):
    print(fetch(args.id))
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("validate")
    p = sub.add_parser("list")
    p.add_argument("--status", choices=["candidate", "approved", "rejected"])
    for name in ("approve", "reject"):
        p = sub.add_parser(name)
        p.add_argument("id")
        p.add_argument("--note")
        if name == "approve":
            p.add_argument("--alias", action="append")
    sub.add_parser("index")
    for name in ("search", "lookup"):
        p = sub.add_parser(name)
        p.add_argument("query")
        p.add_argument("--commercial", action="store_true", help="exclude non-commercial licenses")
        p.add_argument("--modifiable", action="store_true", help="exclude no-derivatives licenses")
        p.add_argument("--max-faces", type=int)
        p.add_argument("--animated", action="store_true")
        if name == "search":
            p.add_argument("--top", type=int, default=10)
        else:
            p.add_argument("--category")
            p.add_argument("--fetch", action="store_true", help="download the .glb of the match")
            p.add_argument("--all", action="store_true", help="without an index: include candidates")
    p = sub.add_parser("fetch")
    p.add_argument("id", help="entry id, sketchfab-<uid>, a Sketchfab URL or a uid")
    args = ap.parse_args()
    return {
        "validate": cmd_validate,
        "list": cmd_list,
        "approve": lambda a: set_status(a, "approved"),
        "reject": lambda a: set_status(a, "rejected"),
        "index": cmd_index,
        "search": cmd_search,
        "lookup": cmd_lookup,
        "fetch": cmd_fetch,
    }[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
