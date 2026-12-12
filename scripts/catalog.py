"""Validate, review and query the catalog.

  python3 scripts/catalog.py validate
  python3 scripts/catalog.py list [--status candidate]
  python3 scripts/catalog.py approve <id> [--note "..."] [--alias "Veyron" ...]
  python3 scripts/catalog.py reject <id> [--note "..."]
  python3 scripts/catalog.py lookup "Bugatti Veyron" [--category vehicle] [--all]

Lookup only returns approved entries (use --all to include candidates):
  1. exact match on name or alias (case and punctuation ignored)
  2. best token overlap with name/aliases, if strong enough
  3. fallback: an approved entry tagged "generic" in --category
"""
import argparse
import json
import sys

import jsonschema

from lib import SCHEMA, entry_path, load_entries, normalize, save_entry, tokens

MIN_SCORE = 0.6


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


def cmd_lookup(args):
    entries = [e for e in load_entries() if args.all or e["status"] == "approved"]
    e, how = lookup(args.query, entries, args.category)
    if not e:
        print("no match", file=sys.stderr)
        return 1
    print(json.dumps({"match": how, **e}, indent=2, ensure_ascii=False))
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
    p = sub.add_parser("lookup")
    p.add_argument("query")
    p.add_argument("--category")
    p.add_argument("--all", action="store_true", help="include unreviewed candidates")
    args = ap.parse_args()
    return {
        "validate": cmd_validate,
        "list": cmd_list,
        "approve": lambda a: set_status(a, "approved"),
        "reject": lambda a: set_status(a, "rejected"),
        "lookup": cmd_lookup,
    }[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
