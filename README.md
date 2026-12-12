# 3D Model Library

A curated, name-indexed library of existing 3D models, so a request for a specific
object ("Bugatti Veyron") resolves to a real model of that object instead of a
generic stand-in ("car").

## How it works

1. **Collect** candidate models from sources with clear licensing, through their
   official APIs (see `LICENSING.md` for which sources and licenses are allowed).
2. **Record** each accepted model as one JSON entry in `catalog/entries/`, following
   `catalog/schema.json`: canonical name, aliases, category, source, author, license,
   file info and review status.
3. **Review** each candidate before it becomes the match for a name. Search by name
   returns replicas, toys and wrong trims, so only `status: "approved"` entries are
   returned by lookups.
4. **Resolve** a name: exact canonical name or alias first, then the category
   fallback (e.g. `vehicle/car/generic`).

## Layout

```
catalog/schema.json     JSON Schema for one catalog entry
catalog/entries/*.json  one file per model
models/                 downloaded model files (git-ignored; large)
scripts/                collectors, validator and lookup
```

## Usage

```bash
pip install -r requirements.txt

# 1. Collect candidates (metadata only; add --download to fetch model files)
python3 scripts/collect_sketchfab.py "bugatti veyron" --count 10
python3 scripts/collect_polyhaven.py --query car

# 2. Review
python3 scripts/catalog.py list --status candidate
python3 scripts/catalog.py approve sketchfab-bugatti-veyron-16-4-f5e9b76a --alias "Veyron"
python3 scripts/catalog.py reject polyhaven-leather-cleaner-can --note "not a car"
python3 scripts/catalog.py validate

# 3. Look up
python3 scripts/catalog.py lookup "Bugatti Veyron" --category vehicle
```

A generic fallback is any approved entry tagged `generic` whose category starts with
the `--category` given (e.g. a plain car under `vehicle/car`).

### Sketchfab token

In the `3d-model-library` cloud environment the token is saved as a network secret and
injected by the proxy; nothing to set. Locally, export `SKETCHFAB_TOKEN`. Never commit it.

## Status

- [x] Poly Haven collector (CC0, no key)
- [x] Sketchfab collector (license-filtered, optional .glb download)
- [x] Catalog validator against `catalog/schema.json`
- [x] Name lookup: exact/alias, then token match, then category fallback
- [ ] Review the 10 starter candidates in `catalog/entries/`
- [ ] Preview renders to speed up review
- [ ] More sources (Smithsonian, Objaverse)
- [ ] Storage for model files (they are git-ignored; one Veyron .glb is ~113 MB)
