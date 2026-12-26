# 3D Model Library

A name-indexed library of free 3D models, so a request for a specific object
("Bugatti Veyron") resolves to a real model of that object instead of a generic
stand-in ("car").

**Browse and search the catalog:** https://prash820.github.io/3d-model-library/

Sources: Sketchfab (every free license), Poly Haven (CC0), Khronos glTF Sample Assets,
NASA 3D Resources.

## Use it from a video pipeline or an AI agent

[`api/`](api/README.md) is an HTTP API and MCP server over this catalog: ask for a model by name and get
its file, license and credit line. The hosted one needs a key; this library and its website stay free. It includes a small Python client for Blender.

To make a scene built from these models look less CG, the [`blender-effects`](.claude/skills/blender-effects/SKILL.md) skill adds ten effects one at a time with test renders.

## How it works

1. **Harvest** metadata for every free, downloadable model from each source (all free
   licenses; see `LICENSING.md`) into compact shards under `catalog/<source>/`.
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
catalog/sketchfab/<license>/<minFaces>-<maxFaces>.jsonl.gz   Sketchfab metadata (immutable shards)
catalog/{polyhaven,khronos,nasa}/all.jsonl.gz                 other sources
site/                       catalog browser (GitHub Pages); built by scripts/build_site.py
catalog/entries/*.json      curated entries (schema: catalog/schema.json)
catalog/index.sqlite        search index, rebuilt by `catalog.py index` (git-ignored)
models/                     fetched model files (git-ignored)
scripts/                    harvester, collectors, catalog tool
```

## Usage

```bash
pip install -r requirements.txt

# Harvest (resumable; skips finished shards; commits + pushes every 20 min)
python3 scripts/harvest_sketchfab.py
python3 scripts/collect_sources.py            # Poly Haven, Khronos, NASA

# Website (also built and deployed by .github/workflows/pages.yml on every push)
python3 scripts/build_site.py && (cd _site && python3 -m http.server)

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
- The search endpoint is rate-limited (HTTP 429 after a few hundred quick requests).
  The harvester runs one request every 1.5 s by default and pauses all workers on 429.
- `/v3/models` ignores the license filter; the harvester uses `/v3/search`, which honors it.
- Age-restricted models are skipped.

## Status

- [x] Sketchfab bulk metadata harvester (all free licenses)
- [x] SQLite full-text index, ranked search, license filters, on-demand fetch
- [x] Poly Haven, Khronos and NASA sources
- [x] GitHub Pages catalog browser with search and license filters
- [x] Curated entries, validator
- [ ] Finish the first full harvest
- [ ] Review starter candidates; mark generic fallbacks per category
- [ ] Periodic incremental harvest (newly published models)
- [ ] More sources needing API keys: Smithsonian Open Access (api.data.gov key),
      Poly Pizza, Thingiverse

## Hosting the model files ourselves

`scripts/mirror_models.py` copies model files into our own S3-compatible bucket, most-liked first. Cloudflare R2 is recommended because downloads are free; AWS S3 also works. Each file is stored as `<source>/<uid>.glb` and recorded in `catalog/mirror/*.jsonl.gz`. The site's Download button then serves the bucket copy instead of sending people to Sketchfab.

The **Mirror model files** workflow runs this every 6 hours once these are set under *Settings → Secrets and variables → Actions*:

| Kind | Name | Value |
|---|---|---|
| Secret | `SKETCHFAB_TOKEN` | Sketchfab API token |
| Secret | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | bucket credentials (an R2 API token gives both) |
| Variable | `MIRROR_BUCKET` | bucket name |
| Variable | `MIRROR_ENDPOINT` | R2 only: `https://<account-id>.r2.cloudflarestorage.com` |
| Variable | `MIRROR_PUBLIC_URL` | public base URL of the bucket, e.g. `https://pub-xxxx.r2.dev` |
| Variable | `MIRROR_MAX_MB` | optional size cap per file, default 50 |

## Imported lists

`scripts/import_list.py LIST.csv` merges a ranked list of free models (the "free-3d-models-22422" format) into the catalog. It adds Sketchfab models we hadn't harvested and models from libraries we don't collect directly: Google Scanned Objects, Gazebo Fuel and OpenGameArt. Each imported row keeps its `list_rank` and `list_score`.
