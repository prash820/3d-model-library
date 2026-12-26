"""Get a 3D model by name from the library and save it, ready to import. No packages needed.

  export MODEL_LIBRARY_KEY=...      # the key you were given
  export SKETCHFAB_TOKEN=...        # optional: your own, for the Sketchfab models
  export MODEL_LIBRARY_URL=...      # optional: another copy of the server

  python3 fetch_model.py "toy car" --commercial
  python3 fetch_model.py khronos-ToyCar --out props

Saves the model, a <name>.license.json next to it, and adds a line to CREDITS.txt. Prints the
path of the file to import. From Python: from fetch_model import fetch_model.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

SERVER = "https://3d-model-library.slides-site.workers.dev"
ID = re.compile(r"(sketchfab|polyhaven|khronos|nasa|gso|gazebo|opengameart)-\S")
AGENT = {"User-Agent": "3d-model-library-client/1.0"}


class ModelError(Exception):
    pass


def _open(url, headers=None):
    try:
        return urllib.request.urlopen(urllib.request.Request(url, headers={**AGENT, **(headers or {})}), timeout=300)
    except urllib.error.HTTPError as e:
        try:
            message = json.load(e)["message"]
        except Exception:
            message = f"HTTP {e.code} from {urllib.parse.urlsplit(url).hostname}"
        raise ModelError(message) from None


def fetch_model(name_or_id, out="models", *, server=None, sketchfab_token=None, api_key=None, **filters):
    """Return (path to import, info). filters: commercial, modifiable, animated, open_only, glb_only, max_faces, source, resolution."""
    server = (server or os.environ.get("MODEL_LIBRARY_URL") or SERVER).rstrip("/")
    token = sketchfab_token or os.environ.get("SKETCHFAB_TOKEN")
    key = {k: v for k, v in {"X-Api-Key": api_key or os.environ.get("MODEL_LIBRARY_KEY")}.items() if v}
    query = {k: ("true" if v is True else v) for k, v in filters.items() if v}
    if ID.match(name_or_id):
        path = f"/v1/models/{urllib.parse.quote(name_or_id, safe='')}/download"
    else:
        path, query = "/v1/download", {"q": name_or_id, **query}
    with _open(f"{server}{path}?{urllib.parse.urlencode(query)}", {**key, **({"X-Sketchfab-Token": token} if token else {})}) as r:
        info = json.load(r)

    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    f = info["file"]
    stem = f"{Path(f['filename']).stem}-{hashlib.sha256(info['id'].encode()).hexdigest()[:6]}"  # two models can share a name
    dest = out / f"{stem}{Path(f['filename']).suffix}"
    part = dest.with_name(dest.name + ".part")
    # Tokens go to the library only, never to the host the file comes from.
    with _open(f["url"], key if f["url"].startswith(server + "/") else None) as r, open(part, "wb") as w:
        shutil.copyfileobj(r, w)
    part.replace(dest)
    if f["format"] == "zip":
        dest = unzip(dest, f["contains"])

    (out / f"{stem}.license.json").write_text(json.dumps(info, indent=1, ensure_ascii=False), encoding="utf-8")
    credits = out / "CREDITS.txt"
    lines = credits.read_text(encoding="utf-8").splitlines() if credits.exists() else []
    if info["credit"] not in lines:
        credits.write_text("\n".join([*lines, info["credit"]]) + "\n", encoding="utf-8")
    return dest, info


def unzip(path, ext):
    folder = path.with_suffix("")
    with zipfile.ZipFile(path) as z:
        z.extractall(folder)  # zipfile drops absolute paths and ".." itself
    path.unlink()
    meshes = sorted((p for p in folder.rglob("*") if p.suffix.lower() == f".{ext}"), key=lambda p: -p.stat().st_size)
    if not meshes:
        raise ModelError(f"No .{ext} inside {path.name}.")
    # Google's scans name their texture as if it sat beside the mesh, but keep it in materials/textures.
    for img in folder.glob("**/materials/textures/*"):
        beside = meshes[0].parent / img.name
        if img.is_file() and not beside.exists():
            shutil.copyfile(img, beside)
    return meshes[0]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name", help="what to find, or an id from a search")
    ap.add_argument("--out", default="models")
    for flag in ("commercial", "modifiable", "animated", "open-only", "glb-only"):
        ap.add_argument(f"--{flag}", action="store_true")
    ap.add_argument("--max-faces", type=int)
    ap.add_argument("--source")
    ap.add_argument("--resolution", choices=["1k", "2k", "4k"])
    args = vars(ap.parse_args())
    try:
        path, info = fetch_model(args.pop("name"), args.pop("out"), **args)
    except ModelError as e:
        sys.exit(str(e))
    print(path)
    print(info["credit"], file=sys.stderr)


if __name__ == "__main__":
    main()
