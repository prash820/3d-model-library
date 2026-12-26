# Licensing policy

**Collect everything free; filter at use time.** The harvest records every free,
downloadable Sketchfab model with its license. Whether a given product may use a model
is decided when it is looked up (`--commercial`, `--modifiable`), not at collection.

| Sketchfab slug | License                     | Commercial | Modify | Attribution |
|----------------|-----------------------------|------------|--------|-------------|
| `cc0`          | CC0 Public Domain           | yes        | yes    | no          |
| `by`           | CC Attribution              | yes        | yes    | **yes**     |
| `by-sa`        | CC Attribution-ShareAlike   | yes        | yes, share alike | **yes** |
| `by-nd`        | CC Attribution-NoDerivs     | yes        | **no** | **yes**     |
| `free-st`      | Sketchfab Free Standard     | yes, see terms | see terms | no  |
| `by-nc`        | CC Attribution-NonCommercial| **no**     | yes    | **yes**     |
| `by-nc-sa`     | CC BY-NC-ShareAlike         | **no**     | yes, share alike | **yes** |
| `by-nc-nd`     | CC BY-NC-NoDerivs           | **no**     | **no** | **yes**     |

Paid Sketchfab licenses (`st` Standard, `ed` Editorial) are never collected.

Rules for using a model:

- Commercial product: `lookup --commercial` (drops all `nc` licenses).
- Retopology, rescaling, recoloring, kitbashing: also `--modifiable` (drops `nd`).
- Show the `attribution` string returned by `lookup` wherever the model is shown.
- Free Standard: read https://sketchfab.com/licenses before shipping; it restricts
  redistributing the model file itself.

## NoAI

Sketchfab creators can tag a model NoAI. Sketchfab's terms (sections 5 and 15) bar using those models as input to
generative AI, or in datasets for it. The API leaves them out of search and refuses to deliver them unless the
caller says no AI tool is involved.

## Sources

Official APIs only; no HTML scraping. Requests are paced and back off on HTTP 429.
Model files are fetched on demand (`catalog.py fetch`), not mirrored in bulk.

- Sketchfab Data API: bulk metadata harvest (`harvest_sketchfab.py`).
- Poly Haven: CC0 (`collect_polyhaven.py`).

## Trademarks

Real branded products (e.g. Bugatti Veyron) can be indexed by name. Showing them
prominently in a commercial product is a separate legal question from the model's
copyright license: get it reviewed before launch.
