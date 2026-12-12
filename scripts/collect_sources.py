"""Bulk-collect metadata from non-Sketchfab sources into catalog/<source>/all.jsonl.gz.

  python3 scripts/collect_sources.py [polyhaven] [khronos] [nasa]     # default: all

Every record uses the same shape as the Sketchfab harvest, plus `source`, `url`,
`download` (direct file URL, or a source-specific fetch hint) and `format`.

Sources
  polyhaven  Poly Haven models, all CC0 (api.polyhaven.com)
  khronos    Khronos glTF Sample Assets, per-model licenses (GitHub)
  nasa       NASA 3D Resources: .glb models and .stl print files (GitHub)
"""
import gzip
import json
import subprocess
import sys
import tempfile
import urllib.parse
from datetime import datetime, timezone

from lib import ROOT, http_json

OUT = ROOT / "catalog"
RAW = "https://raw.githubusercontent.com"


def write(source, records):
    path = OUT / source / "all.jsonl.gz"
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [json.dumps({"source": source, **r}, ensure_ascii=False, separators=(",", ":"))
            for r in sorted(records, key=lambda r: r["uid"])]
    tmp = path.with_suffix(".tmp")
    with open(tmp, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", mtime=0) as gz:
        gz.write(("\n".join(rows) + "\n").encode())
    tmp.rename(path)
    print(f"{source}: {len(rows)} models -> {path.relative_to(ROOT)}")


def base(uid, name, **kw):
    rec = {"uid": uid, "name": name, "tags": [], "categories": [], "license": None, "author": None,
           "likes": 0, "views": 0, "faces": None, "glb_bytes": None, "animated": False,
           "published": "", "thumb": None, "url": None, "download": None, "format": None}
    rec.update(kw)
    return rec


def polyhaven():
    assets = http_json("https://api.polyhaven.com/assets?t=models")
    out = []
    for aid, a in assets.items():
        cats = a.get("categories") or []
        out.append(base(
            aid, a["name"],
            tags=sorted(set(a.get("tags") or []))[:15], categories=cats, license="cc0",
            author=", ".join(a.get("authors") or {}) or "Poly Haven",
            faces=a.get("polycount"),
            published=datetime.fromtimestamp(a.get("date_published", 0), timezone.utc).strftime("%Y-%m-%d"),
            thumb=f"https://cdn.polyhaven.com/asset_img/thumbs/{aid}.png?width=256&height=256",
            url=f"https://polyhaven.com/a/{aid}", download=f"polyhaven:{aid}", format="gltf"))
    write("polyhaven", out)


def khronos_slug(name):
    """Map a Khronos (mostly SPDX) license id to our slug; None for trademark notices."""
    n = name.strip().lower().replace(" ", "-")
    if n.startswith("licenseref-legalmark"):  # trademark notice, not a license
        return None
    n = n.removesuffix("-international").removesuffix("-4.0").removesuffix("-1.0")
    return {"cc0": "cc0", "cc-by": "by", "cc-by-sa": "by-sa", "cc-by-nd": "by-nd", "cc-by-nc": "by-nc",
            "cc-by-nc-sa": "by-nc-sa", "cc-by-nc-nd": "by-nc-nd"}.get(n, n or "unknown")


def khronos():
    repo = f"{RAW}/KhronosGroup/glTF-Sample-Assets/main/Models"
    index = http_json(f"{repo}/model-index.json")
    out = []
    for m in index:
        name = m["name"]
        try:
            meta = http_json(f"{repo}/{name}/metadata.json")
        except Exception:
            meta = {}
        legal = meta.get("legal") or []
        lic_names = [l.get("license", "") for l in legal]
        slugs = [s for s in (khronos_slug(n) for n in lic_names) if s]
        # The most restrictive part wins: any NC/ND/other part decides the whole asset.
        order = ["cc0", "by", "by-sa", "by-nd", "by-nc", "by-nc-sa", "by-nc-nd"]
        known = [s for s in slugs if s in order]
        unknown = [s for s in slugs if s not in order]
        lic = unknown[0] if unknown else (max(known, key=order.index) if known else "unknown")
        variants = m.get("variants") or {}
        glb = variants.get("glTF-Binary")
        gltf = variants.get("glTF")
        download, fmt = (None, None)
        if glb:
            download, fmt = f"{repo}/{name}/glTF-Binary/{glb}", "glb"
        elif gltf:
            download, fmt = f"{repo}/{name}/glTF/{gltf}", "gltf"
        out.append(base(
            name, m.get("label") or name, tags=m.get("tags") or [], categories=["sample-assets"],
            license=lic, author=", ".join(sorted({l.get("artist") or l.get("owner") or "" for l in legal} - {""})) or "Khronos",
            thumb=f"{repo}/{name}/{m['screenshot']}" if m.get("screenshot") else None,
            url=f"https://github.com/KhronosGroup/glTF-Sample-Assets/tree/main/Models/{name}",
            download=download, format=fmt))
    write("khronos", out)


def nasa():
    repo_url = "https://github.com/nasa/NASA-3D-Resources"
    with tempfile.TemporaryDirectory() as tmp:
        # Blobless clone: lists every path without downloading any model file.
        subprocess.run(["git", "clone", "-q", "--depth", "1", "--filter=blob:none", "--no-checkout",
                        repo_url, tmp], check=True)
        branch = subprocess.run(["git", "-C", tmp, "rev-parse", "--abbrev-ref", "HEAD"],
                                capture_output=True, text=True, check=True).stdout.strip()
        paths = subprocess.run(["git", "-C", tmp, "ls-tree", "-r", "--name-only", "HEAD"],
                               capture_output=True, text=True, check=True).stdout.splitlines()
    by_folder = {}
    for p in paths:
        parts = p.split("/")
        if len(parts) >= 3 and parts[0] in ("3D Models", "3D Printing"):
            by_folder.setdefault((parts[0], parts[1]), []).append(p)
    q = lambda p: urllib.parse.quote(p)
    out = []
    for (kind, folder), files in sorted(by_folder.items()):
        model = next((f for f in files if f.lower().endswith(".glb")), None) \
            or next((f for f in files if f.lower().endswith(".stl")), None) \
            or next((f for f in files if f.lower().endswith((".obj", ".fbx", ".3ds", ".blend"))), None)
        if not model:
            continue
        thumb = next((f for f in files if f.lower().endswith((".png", ".jpg", ".jpeg"))), None)
        printing = kind == "3D Printing"
        out.append(base(
            f"{'print' if printing else 'model'}-{folder}", folder,
            tags=["nasa", "space"] + (["3d-printing"] if printing else []),
            categories=["science-technology"], license="nasa", author="NASA",
            thumb=f"{RAW}/nasa/NASA-3D-Resources/{branch}/{q(thumb)}" if thumb else None,
            url=f"{repo_url}/tree/{branch}/{q(kind)}/{q(folder)}",
            download=f"{RAW}/nasa/NASA-3D-Resources/{branch}/{q(model)}",
            format=model.rsplit(".", 1)[-1].lower()))
    write("nasa", out)


SOURCES = {"polyhaven": polyhaven, "khronos": khronos, "nasa": nasa}


def main():
    names = sys.argv[1:] or list(SOURCES)
    for n in names:
        if n not in SOURCES:
            sys.exit(f"unknown source {n!r}; choose from {', '.join(SOURCES)}")
        SOURCES[n]()


if __name__ == "__main__":
    main()
