// Turn a catalog record into a file the caller can use.
//
// Open sources: the file comes from its original host (multi-file glTF is packed into one .glb here).
// Sketchfab: its terms require each person downloading to be signed in to their own account, and bar
// building a copy of its content for others to download. So the caller's own token goes to Sketchfab
// for this one request, Sketchfab's short-lived link is handed back, and nothing is stored.

import { licenseInfo, creditLine, aiUse, siteName, deliveredAs } from "./license.js";
import { packGlb, TooLarge } from "./glb.js";

const USER_AGENT = "3d-model-library-api/1.0 (+https://github.com/prash820/3d-model-library)";
const HOSTS = new Set(["raw.githubusercontent.com", "api.polyhaven.com", "dl.polyhaven.org", "fuel.gazebosim.org",
  "opengameart.org", "api.sketchfab.com"]);
export const RESOLUTIONS = ["1k", "2k", "4k"];
const MAX_PACK = 60e6; // a Worker has 128 MB of memory

export class ApiError extends Error {
  constructor(status, code, message, extra = {}) {
    super(message);
    Object.assign(this, { status, code, extra });
  }
}

async function get(url, { headers, cache } = {}) {
  if (!HOSTS.has(new URL(url).hostname)) throw new ApiError(502, "unexpected_host", "The source pointed to a host this API doesn't use.");
  let res;
  try {
    res = await fetch(url, {
      headers: { "User-Agent": USER_AGENT, ...headers },
      ...(cache ? { cf: { cacheEverything: true, cacheTtl: 86400 } } : {}),
    });
  } catch {
    throw new ApiError(502, "source_unreachable", `${new URL(url).hostname} didn't answer. Try again shortly.`);
  }
  return res;
}

async function getOk(url, opts) {
  let res = await get(url, opts);
  if ([502, 503, 504].includes(res.status)) { // usually passes in a moment
    await new Promise((r) => setTimeout(r, 500));
    res = await get(url, opts);
  }
  if (!res.ok) throw new ApiError(502, "source_error", `${new URL(url).hostname} answered ${res.status} for this file.`);
  return res;
}

const safeName = (s) => s.replace(/[^A-Za-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60) || "model";

/** Everything a pipeline needs to use a model: where the file is, its format, license and credit. */
export async function download(rec, meta, { origin, token, resolution = "1k", commercial, modifiable, allow_noai } = {}) {
  let live = rec, file, extra = {};
  if (rec.source === "sketchfab") {
    refuseNoAi(rec, allow_noai);
    if (!token) throw needsToken(rec, meta, token === null);
    ({ live, file } = await sketchfab(rec, token));
    refuseNoAi(live, allow_noai); // the creator may have added the tag since the catalog was built
    if (live.license !== rec.license) extra.license_changed_since_indexed = true;
  } else {
    file = openFile(rec, origin, resolution);
  }
  const license = licenseInfo(live, meta);
  if (commercial && !license.commercial_use) throw licenseError(live, license, "commercial use");
  if (modifiable && !license.modifications) throw licenseError(live, license, "modification");
  if (rec.source === "polyhaven") extra.powered_by = "Poly Haven";
  return { id: rec.id, name: live.name, source: rec.source, page: live.url, file, license, credit: creditLine(live, license), ai_use: aiUse(live), ...extra };
}

function openFile(rec, origin, resolution) {
  const name = safeName(rec.name);
  const as = deliveredAs(rec);
  if (rec.format === "gltf") {
    const q = rec.source === "polyhaven" ? `?resolution=${resolution}` : "";
    return { url: `${origin}/v1/models/${encodeURIComponent(rec.id)}/file${q}`, filename: `${name}.glb`, format: "glb", self_contained: true };
  }
  if (as.startsWith("zip")) {
    return {
      url: fuelZip(rec) ?? rec.download, filename: `${name}.zip`, format: "zip", contains: rec.format, self_contained: true,
      note: `Unzip it and import the .${rec.format}. If textures look missing, copy the images from materials/textures next to it.`
        + (rec.format === "dae" ? " Blender 5 no longer imports .dae, so use Blender 4.x or convert it." : ""),
    };
  }
  return { url: rec.download, filename: `${name}.${rec.format}`, format: rec.format, self_contained: ["glb", "stl", "blend"].includes(rec.format) };
}

// Gazebo Fuel serves mesh, materials and textures together as <model>/<version>/<model>.zip.
function fuelZip(rec) {
  const m = /^(https:\/\/fuel\.gazebosim\.org\/1\.0\/[^/]+\/models\/([^/]+)\/\d+)\/files\//.exec(rec.download);
  return m && `${m[1]}/${m[2]}.zip`;
}

async function sketchfab(rec, token) {
  const uid = rec.uid;
  const headers = { Authorization: token };
  const api = `https://api.sketchfab.com/v3/models/${uid}`;
  const [info, links] = await Promise.all([get(api, { headers }), get(`${api}/download`, { headers })]);
  for (const res of [links, info]) {
    if (res.ok) continue;
    if (res.status === 401 || res.status === 403) throw new ApiError(401, "sketchfab_token_rejected", "Sketchfab didn't accept this token for this model. Check it at https://sketchfab.com/settings/password.");
    if (res.status === 404) throw new ApiError(404, "gone_from_sketchfab", "This model is no longer downloadable on Sketchfab.");
    if (res.status === 429) throw new ApiError(429, "sketchfab_rate_limited", "Sketchfab is rate-limiting this account. Wait before trying again.", { retry_after: Number(res.headers.get("Retry-After")) || 60 });
    throw new ApiError(502, "source_error", `Sketchfab answered ${res.status}.`);
  }
  const [m, l] = [await info.json(), await links.json()];
  if (!l.glb?.url) throw new ApiError(404, "no_glb", "Sketchfab offers no .glb for this model.");
  const live = {
    ...rec,
    name: m.name ?? rec.name,
    author: m.user?.displayName || m.user?.username || rec.author,
    url: m.viewerUrl ?? rec.url,
    license: m.license?.slug ?? rec.license,
    noai: rec.noai || (m.tags ?? []).some((t) => /^no-?ai$/i.test(t.slug ?? t.name ?? "")),
  };
  return { live, file: { url: l.glb.url, filename: `${safeName(live.name)}.glb`, format: "glb", bytes: l.glb.size, expires_in_seconds: l.glb.expires, self_contained: true } };
}

/** The file itself: packed .glb bytes, or a redirect to where the file already lives. */
export async function fileResponse(rec, meta, opts) {
  const info = await download(rec, meta, opts);
  const headers = {
    "X-Model-License": info.license.id,
    "X-Model-Credit": encodeURIComponent(info.credit), // percent-encoded: names can hold any character
    ...(info.license.url ? { Link: `<${info.license.url}>; rel="license"` } : {}),
  };
  if (rec.format !== "gltf") return new Response(null, { status: 302, headers: { ...headers, Location: info.file.url, "Cache-Control": "no-store" } });
  let glb;
  try {
    glb = await (rec.source === "polyhaven" ? packPolyHaven(rec, opts.resolution ?? "1k") : packFrom(rec.download, (uri) => new URL(uri, rec.download).href));
  } catch (e) {
    if (e instanceof TooLarge) throw new ApiError(413, "too_large_to_pack", "This model is too large to pack into one file. Ask for a lower resolution.");
    throw e;
  }
  const queue = glb.parts.values();
  const body = new ReadableStream({
    pull(c) {
      const { value, done } = queue.next();
      if (done) c.close();
      else if (value.length) c.enqueue(value);
      else return this.pull(c);
    },
  });
  const { readable, writable } = typeof FixedLengthStream === "function" ? new FixedLengthStream(glb.size) : new TransformStream();
  body.pipeTo(writable).catch(() => {}); // the client hung up
  return new Response(readable, {
    headers: {
      ...headers, "Content-Type": "model/gltf-binary", "Content-Length": String(glb.size),
      "Content-Disposition": `attachment; filename="${info.file.filename}"`, "Cache-Control": "private, max-age=86400",
    },
  });
}

async function packPolyHaven(rec, resolution) {
  const files = await (await getOk(`https://api.polyhaven.com/files/${encodeURIComponent(rec.uid)}`, { cache: true })).json();
  const main = files.gltf?.[resolution]?.gltf;
  if (!main) throw new ApiError(404, "no_such_resolution", `Poly Haven has no ${resolution} glTF for this model. Available: ${Object.keys(files.gltf ?? {}).join(", ") || "none"}.`);
  const include = main.include ?? {};
  const total = Object.values(include).reduce((n, f) => n + (f.size ?? 0), 0);
  if (total > MAX_PACK) throw new TooLarge(total);
  return packFrom(main.url, (uri) => (include[uri] ?? include[decodeURIComponent(uri)])?.url ?? new URL(uri, main.url).href);
}

async function packFrom(url, resolve) {
  const gltf = await (await getOk(url, { cache: true })).json();
  let total = 0;
  return packGlb(gltf, async (uri) => {
    const res = await getOk(resolve(uri), { cache: true });
    total += Number(res.headers.get("Content-Length")) || 0;
    if (total > MAX_PACK) throw new TooLarge(total);
    return new Uint8Array(await res.arrayBuffer());
  }, MAX_PACK);
}

function refuseNoAi(rec, allow) {
  if (rec.noai && !allow) throw new ApiError(403, "noai", `${aiUse(rec).note} If no AI tool will take it as input, send allow_noai=true.`);
}

const licenseError = (rec, lic, what) => new ApiError(403, "license", `"${rec.name}" is under ${lic.id}, which doesn't allow ${what}.`);

function needsToken(rec, meta, malformed) {
  const license = licenseInfo(rec, meta);
  return new ApiError(401, "sketchfab_token_required",
    (malformed ? "The X-Sketchfab-Token header doesn't hold a Sketchfab token. " : "")
    + "This model is on Sketchfab, which requires each person downloading to use their own free account. "
    + "Send your own Sketchfab API token in the X-Sketchfab-Token header (find it at https://sketchfab.com/settings/password), "
    + "or search with open_only=true for models that need no account.",
    { model: { id: rec.id, name: rec.name, page: rec.url, license, credit: creditLine(rec, license) } });
}

export { siteName };
