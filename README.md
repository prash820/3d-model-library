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

## Status

Scaffold only. Next steps:

- [ ] First collector (Poly Haven: CC0, no key needed)
- [ ] Sketchfab collector (needs an API token and the host allowed in the environment)
- [ ] Catalog validator against `catalog/schema.json`
- [ ] Name lookup with alias and category fallback
