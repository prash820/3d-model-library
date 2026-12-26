# 3D Model Library API and MCP server

Ask for a 3D model by name and get back its file, license and credit line. Works from any video or
editing pipeline: over plain HTTP, or as an MCP server for AI agents.

A ready model saves the modelling. The video still has to be rendered, for example in Blender, or the
model given to a video tool as a reference.

## Connect a pipeline

The live server is `https://3d-model-library.slides-site.workers.dev`. If you run your own copy, put its address
in place of that one.

### Your key

Searching the library is free, on [its website](https://prash820.github.io/3d-model-library/) and in this
repository. The hosted API and MCP server are for people with a key, which the owner gives out. Send it as the
`X-Api-Key` header. A key has a monthly limit of delivered models, and 20 searches for each of them. `/v1/usage`
shows what it has used, and counts start again on the 1st of each month (UTC).

### AI agents (MCP)

The server is at `https://3d-model-library.slides-site.workers.dev/mcp` (Streamable HTTP).

Claude Code:

```bash
claude mcp add --transport http 3d-models https://3d-model-library.slides-site.workers.dev/mcp \
  --header "X-Api-Key: $MODEL_LIBRARY_KEY" \
  --header "X-Sketchfab-Token: $SKETCHFAB_TOKEN"
```

Cursor and most other clients, in their MCP settings file:

```json
{ "mcpServers": { "3d-models": {
    "type": "http",
    "url": "https://3d-model-library.slides-site.workers.dev/mcp",
    "headers": { "X-Api-Key": "your key", "X-Sketchfab-Token": "your own token" } } } }
```

Leave the Sketchfab header out if you only want models that need no account. For a client that can't send
headers, put the key in the address: `https://3d-model-library.slides-site.workers.dev/mcp?key=your-key`. Treat that
address like a password.

| Tool | What it does |
|---|---|
| `search_models` | Finds models by name, with filters. Each result has its license, flags and credit line |
| `get_model` | Details of one model |
| `download_model` | A link to the file, by id or straight from a name |

### Plain HTTP

```bash
export MODEL_LIBRARY_KEY=...        # your key
curl -H "X-Api-Key: $MODEL_LIBRARY_KEY" "https://3d-model-library.slides-site.workers.dev/v1/search?q=vintage+car&commercial=true"
curl -H "X-Api-Key: $MODEL_LIBRARY_KEY" "https://3d-model-library.slides-site.workers.dev/v1/download?q=toy+car&commercial=true"         # best match for a name
curl -H "X-Api-Key: $MODEL_LIBRARY_KEY" "https://3d-model-library.slides-site.workers.dev/v1/models/khronos-ToyCar/download"             # a model you picked
curl -L -o car.glb -H "X-Api-Key: $MODEL_LIBRARY_KEY" "https://3d-model-library.slides-site.workers.dev/v1/models/khronos-ToyCar/file"   # the file itself
```

`/openapi.json` describes all of it, for tools that import an API that way.

| Filter | Keeps only |
|---|---|
| `commercial=true` | licenses that allow commercial use |
| `modifiable=true` | licenses that allow changes |
| `open_only=true` | models that need no Sketchfab account |
| `glb_only=true` | models delivered as one `.glb` |
| `animated=true`, `max_faces=50000`, `source=polyhaven` | as named |

A download answer looks like this:

```json
{
  "id": "khronos-ToyCar",
  "file": { "url": "https://…/ToyCar.glb", "filename": "Toy-Car.glb", "format": "glb", "self_contained": true },
  "license": { "id": "CC0-1.0", "commercial_use": true, "modifications": true, "share_alike": false, "credit_required": false },
  "credit": "\"Toy Car\" by Eric Chadwick, Guido Odendahl, from Khronos glTF Sample Assets (…), license: CC0-1.0",
  "ai_use": { "allowed": true },
  "usage": { "models_used": 12, "models_limit": 100, "searches_used": 40, "searches_limit": 2000, "resets_at": "…" }
}
```

`file.url` needs no key. When it points back to this server, it works for an hour.

Errors have a short `error` code and a plain `message`. For keys: `api_key_required`, `api_key_invalid`,
`api_key_off` and `monthly_limit_reached`. A download that fails isn't counted.

### Python and Blender

`client/fetch_model.py` needs no packages. It downloads the model, unpacks it if needed, saves the license
next to it and keeps a `CREDITS.txt` for the video's caption.

```bash
export MODEL_LIBRARY_KEY=...
python3 fetch_model.py "toy car" --commercial --out props
```

In a Blender script:

```python
import sys; sys.path.append("/path/to/api/client")
import bpy
from fetch_model import fetch_model

path, info = fetch_model("toy car", commercial=True, glb_only=True)
bpy.ops.import_scene.gltf(filepath=str(path))
```

## Rules a pipeline has to follow

- **Check the match.** Names can mislead. Look at `thumbnail` or `page` before using a model, and treat
  `good_match: false` as a guess.
- **Show the credit.** When `credit_required` is true, `credit` has to appear where the video's viewers can see it.
- **Sketchfab models need your own token.** Sketchfab requires each person downloading to use their own free
  account. The token is in your Sketchfab settings, under Password & API. This server passes it to Sketchfab for
  that one request, and neither stores nor logs it. The link that comes back expires in minutes.
- **NoAI models stay out of AI tools.** Some Sketchfab creators tag their work NoAI, and Sketchfab's terms bar
  using it as input to generative AI. Search leaves those models out, and downloads refuse them.
  `allow_noai=true` is for work where no AI tool takes the model as input.

## What comes from where

| Source | Models | Account | File |
|---|---|---|---|
| Sketchfab | about 158,000 | your own token | `.glb`, from Sketchfab |
| Poly Haven | 522 | none | `.glb`, packed here from Poly Haven's glTF; `resolution=1k`, `2k` or `4k` |
| Khronos | 153 | none | `.glb` |
| NASA | 319 | none | mostly `.glb`, some `.stl` |
| Google Scanned Objects, Gazebo | 1,920 | none | `.zip` with the mesh and its textures; a few `.glb` |
| OpenGameArt | 9 | none | `.zip` |

Blender 5 dropped `.dae`, which about 550 of the Gazebo models use. `glb_only=true` avoids them.
Some NASA files are Draco-compressed. The `bpy` 5.3.1 package from pip lacks the decoder for those.

Nothing is served from the project's own bucket. Sketchfab's terms (section 5) bar collecting its content for
others to download, so a shared copy isn't an option without its permission.

## Put it live

It runs as one [Cloudflare Worker](https://developers.cloudflare.com/workers/), because the search index is
small enough to ship with it: no separate database and no bucket. The free plan allows 100,000 requests a day.

`.github/workflows/deploy-api.yml` tests and deploys it on every push to `main` that changes the API or the
catalog, so the API always matches the catalog. It needs one repository secret, `CLOUDFLARE_API_TOKEN`: a
Cloudflare token for the one account, with **Workers Scripts: Edit** and **Account Settings: Read**. The address is in
the run's summary, together with what a check of the live server found.

From a terminal instead: `cd api && npm install && npm run deploy`.

### Keys

`https://3d-model-library.slides-site.workers.dev/admin` is where the owner makes keys, sees each one's usage, sets limits and
switches keys off. It opens with the admin key: a repository secret named `LIBRARY_ADMIN_KEY`, any random text of
20 characters or more, which the deploy passes on to Cloudflare as `ADMIN_KEY`. To change it, change the secret
and run the deploy again.

`KEYS_REQUIRED` in `wrangler.jsonc` decides whether calls need a key. Keys are stored as hashes, with their
monthly counts, in the Worker's own SQLite storage (a Durable Object, included in Cloudflare's free plan). Delivered
models and searches are counted apart.

The same from a script, with `Authorization: Bearer <admin key>`:

| Call | What it does |
|---|---|
| `GET /admin/keys` | every key with its usage, and the last 12 months |
| `POST /admin/keys` `{"name": "Ravi", "monthly_limit": 50}` | makes a key; the answer is the only place it's shown |
| `PATCH /admin/keys/{id}` `{"active": false}` | switches it off or on, or changes `name` or `monthly_limit` |
| `DELETE /admin/keys/{id}` | removes it and its counts |
| `PATCH /admin/settings` `{"default_monthly_limit": 100}` | the limit for keys without their own |

Besides that, each address may make 60 requests a minute (`wrangler.jsonc`).

## Work on it

```bash
cd api && npm install
npm run index    # build the search index from the catalog
npm test
npm run dev      # http://localhost:8787; put ADMIN_KEY=... in api/.dev.vars to try keys
node test/live.mjs http://localhost:8787   # try a running server, with real downloads
```

`scripts/build_api_index.py` turns the catalog into static files, with the license rules from `scripts/lib.py`.
`src/catalog.js` searches them, `src/download.js` gets files, `src/mcp.js` and `src/index.js` are the two front doors.
`src/ledger.js` holds the keys and counts, `src/access.js` checks them and `src/admin.js` is the page for managing them.
