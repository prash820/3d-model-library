# 3D Model Library

A name-indexed library of free 3D models, so a request for a specific object
("Bugatti Veyron") resolves to a real model of that object instead of a generic
stand-in ("car").

## How it works

1. **Harvest** metadata for every free, downloadable Sketchfab model (all free
   licenses; see `LICENSING.md`) into compact shards under `catalog/sketchfab/`.
2. **Curate** where it matters: `catalog/entries/*.json` hold hand-reviewed models
   (approved / rejected, extra aliases). Curated status overrides harvested data.
3. **Index** both into a local SQLite full-text index (`catalog/index.sqlite`, git-ignored).
4. **Look up** a name: approved models first, then the best name match among
   unreviewed ones, ranked by popularity; rejected models never come back. If nothing
   matches, fall back to an approved `generic` model for the category.
5. **Fetch on demand**: the `.glb` is downloaded from Sketchfab the first time a model
   is used and cached in `models/`. Files are not mirrored in bulk (that would be
   terabytes); the catalog is the asset.

## Layout

```
catalog/sketchfab/<license>/<minFaces>-<maxFaces>.jsonl.gz   harvested metadata (immutable shards)
catalog/entries/*.json      curated entries (schema: catalog/schema.json)
catalog/index.sqlite        search index, rebuilt by `catalog.py index` (git-ignored)
models/                     fetched model files (git-ignored)
scripts/                    harvester, collectors, catalog tool
```

## Usage

```bash
pip install -r requirements.txt

# Harvest (resumable; skips finished shards; commits + pushes every 20 min)
python3 scripts/harvest_sketchfab.py --workers 3

# Index and search
python3 scripts/catalog.py index
python3 scripts/catalog.py search "bugatti veyron" --top 10 --commercial
python3 scripts/catalog.py lookup "Bugatti Veyron" --commercial --fetch

# Curate
python3 scripts/collect_sketchfab.py "bugatti veyron" --count 10   # pull into entries/
python3 scripts/catalog.py approve sketchfab-bugatti-veyron-16-4-f5e9b76a --alias "Veyron"
python3 scripts/catalog.py reject polyhaven-leather-cleaner-can --note "not a car"
python3 scripts/catalog.py validate
```

Lookup filters: `--commercial` (no NC licenses), `--modifiable` (no ND licenses),
`--max-faces N`, `--animated`. Lookup output includes the license terms and the
attribution text to display.

### Sketchfab token

In the `3d-model-library` cloud environment the token is saved as a network secret and
injected by the proxy; nothing to set. Locally, export `SKETCHFAB_TOKEN`. Never commit it.

### Harvest limits worth knowing

- Search returns at most ~10,000 results per query, so the harvester splits each
  license into face-count ranges until every range fits.
- `/v3/models` ignores the license filter; the harvester uses `/v3/search`, which honors it.
- Age-restricted models are skipped.

## Status

- [x] Sketchfab bulk metadata harvester (all free licenses)
- [x] SQLite full-text index, ranked search, license filters, on-demand fetch
- [x] Poly Haven collector, curated entries, validator
- [ ] Finish the first full harvest
- [ ] Review starter candidates; mark generic fallbacks per category
- [ ] Periodic incremental harvest (newly published models)
- [ ] More sources (Poly Haven bulk, Smithsonian, Objaverse)
