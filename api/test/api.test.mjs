// Runs the Worker's own code against the real index, with the outside world faked.
//   npm run index && npm test
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { Client, StreamableHTTPClientTransport } from "@modelcontextprotocol/client";
import validator from "gltf-validator";
import worker from "../src/index.js";
import { licenseInfo } from "../src/license.js";

const INDEX = new URL("../index/", import.meta.url);
const assets = {
  fetch: async (req) => {
    const file = new URL(new URL(req.url).pathname.slice(1), INDEX);
    return fs.existsSync(file) ? new Response(fs.readFileSync(file)) : new Response("", { status: 404 });
  },
};
const env = { ASSETS: assets };
const meta = JSON.parse(fs.readFileSync(new URL("meta.json", INDEX)));
const TOKEN = "0123456789abcdef0123456789abcdef";

let outside = {}; // url -> response, or a function of the request
const calls = [];
globalThis.fetch = async (url, init) => {
  const req = new Request(url, init);
  calls.push(req);
  const hit = outside[req.url];
  if (!hit) return new Response("", { status: 404 });
  return typeof hit === "function" ? hit(req) : new Response(hit instanceof Uint8Array ? hit : JSON.stringify(hit));
};

const call = (path, headers = {}, e = env) => worker.fetch(new Request(`https://api.test${path}`, { headers }), e);
const get = async (path, headers, e) => {
  const res = await call(path, headers, e);
  return { status: res.status, headers: res.headers, body: await res.json() };
};
const firstOf = async (q) => (await get(`/v1/search?${q}`)).body.results[0];

test("search ranks an exact name first and carries license, flags and credit", async () => {
  const { status, body } = await get("/v1/search?q=wooden+chairs&commercial=true&limit=5");
  assert.equal(status, 200);
  assert.equal(body.results.length, 5);
  const r = body.results[0];
  assert.equal(r.name.toLowerCase(), "wooden chair");
  assert.equal(r.good_match, true);
  assert.equal(r.license.commercial_use, true);
  assert.match(r.credit, new RegExp(`^"${r.name}" by .+ \\(https://.+\\), license: ${r.license.id}$`));
});

test("filters hold for every result", async () => {
  for (const [q, ok] of [
    ["open_only=1", (r) => !r.needs_sketchfab_token], ["glb_only=1", (r) => r.delivered_as === "glb"],
    ["source=nasa", (r) => r.source === "nasa"], ["animated=1", (r) => r.animated],
    ["max_faces=2000", (r) => !r.faces || r.faces <= 2000], ["commercial=1", (r) => r.license.commercial_use],
  ]) {
    const { body } = await get(`/v1/search?q=space+robot&limit=20&${q}`);
    assert.ok(body.count > 0, q);
    assert.ok(body.results.every(ok), q);
  }
});

test("a non-commercial model is hidden by commercial=true and refused at download", async () => {
  assert.equal((await firstOf("q=damaged+helmet")).license.commercial_use, false);
  assert.notEqual((await firstOf("q=damaged+helmet&commercial=true")).id, "khronos-DamagedHelmet");
  const { status, body } = await get("/v1/models/khronos-DamagedHelmet/download?commercial=true");
  assert.deepEqual([status, body.error], [403, "license"]);
});

test("unknown and custom licenses never count as commercial", () => {
  for (const slug of ["unknown", "scea", "licenseref-adobe-stock", "something-new"]) {
    const l = licenseInfo({ license: slug, url: "https://x" }, meta);
    assert.deepEqual([l.commercial_use, l.modifications, l.credit_required], [false, false, true]);
    assert.ok(l.note);
  }
});

async function noaiModel() {
  for (let n = 0; ; n++) {
    const hit = JSON.parse(fs.readFileSync(new URL(`r/${n}.json`, INDEX))).find((r) => r.noai && /^[a-z]{4,} [a-z]{4,}$/i.test(r.name));
    if (hit) return hit;
  }
}

test("NoAI models are left out of search and refused at download", async () => {
  const m = await noaiModel();
  const q = `q=${encodeURIComponent(m.name)}&limit=20`;
  assert.ok(!(await get(`/v1/search?${q}`)).body.results.some((r) => r.id === m.id));
  assert.ok((await get(`/v1/search?${q}&include_noai=true`)).body.results.every((r) => r.ai_use));
  const { status, body } = await get(`/v1/models/${m.id}/download`, { "X-Sketchfab-Token": TOKEN });
  assert.deepEqual([status, body.error], [403, "noai"]);
});

test("Sketchfab needs the caller's token, and by-name download falls back to open models", async () => {
  const s = await firstOf("q=wooden+chair&source=sketchfab");
  const { status, body } = await get(`/v1/models/${s.id}/download`);
  assert.deepEqual([status, body.error, body.model.id], [401, "sketchfab_token_required", s.id]);
  const named = await get("/v1/download?q=wooden+chair");
  assert.equal(named.status, 200);
  assert.equal(named.body.source, "polyhaven");
  assert.equal(named.body.powered_by, "Poly Haven");
});

function fakeSketchfab(uid, over = {}) {
  const api = `https://api.sketchfab.com/v3/models/${uid}`;
  outside = {
    [api]: { name: "Live name", user: { displayName: "Maker" }, viewerUrl: `https://sketchfab.com/3d-models/live-${uid}`, license: { slug: "by" }, tags: [], ...over },
    [`${api}/download`]: { glb: { url: "https://cdn.example/x.glb?sig=1", size: 1234, expires: 300 } },
  };
}

test("Sketchfab download passes the caller's token on and returns Sketchfab's own link", async () => {
  const s = await firstOf("q=wooden+chair&source=sketchfab");
  fakeSketchfab(s.id.slice(10));
  calls.length = 0;
  const res = await call(`/v1/models/${s.id}/download`, { "X-Sketchfab-Token": TOKEN });
  const text = await res.text();
  const body = JSON.parse(text);
  assert.equal(res.headers.get("cache-control"), "no-store");
  assert.deepEqual(body.file, { url: "https://cdn.example/x.glb?sig=1", filename: "Live-name.glb", format: "glb", bytes: 1234, expires_in_seconds: 300, self_contained: true });
  assert.ok(calls.length === 2 && calls.every((c) => c.headers.get("authorization") === `Token ${TOKEN}`));
  assert.ok(!text.includes(TOKEN));

  // License or NoAI tag changed since the catalog was built: the live answer wins.
  fakeSketchfab(s.id.slice(10), { license: { slug: "by-nc" } });
  const nc = await get(`/v1/models/${s.id}/download`, { "X-Sketchfab-Token": TOKEN });
  assert.deepEqual([nc.body.license.commercial_use, nc.body.license_changed_since_indexed], [false, true]);
  assert.equal((await get(`/v1/models/${s.id}/download?commercial=1`, { "X-Sketchfab-Token": TOKEN })).status, 403);
  fakeSketchfab(s.id.slice(10), { tags: [{ slug: "noai", name: "NoAI" }] });
  assert.equal((await get(`/v1/models/${s.id}/download`, { "X-Sketchfab-Token": TOKEN })).body.error, "noai");
});

test("Sketchfab refusals come back as clear errors", async () => {
  const s = await firstOf("q=wooden+chair&source=sketchfab");
  const api = `https://api.sketchfab.com/v3/models/${s.id.slice(10)}`;
  for (const [status, want, error] of [[401, 401, "sketchfab_token_rejected"], [404, 404, "gone_from_sketchfab"], [429, 429, "sketchfab_rate_limited"], [500, 502, "source_error"]]) {
    outside = Object.fromEntries([api, `${api}/download`].map((u) => [u, () => new Response("{}", { status, headers: { "Retry-After": "42" } })]));
    const r = await get(`/v1/models/${s.id}/download`, { "X-Sketchfab-Token": TOKEN });
    assert.deepEqual([r.status, r.body.error], [want, error]);
    if (status === 429) assert.equal(r.headers.get("retry-after"), "42");
  }
});

test("a multi-file Poly Haven model is packed into one valid .glb", async () => {
  // One triangle, a 1x1 texture: the same file layout Poly Haven serves.
  const bin = new Uint8Array(new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 1]).buffer);
  const png = Uint8Array.from(atob("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="), (c) => c.charCodeAt(0));
  const base = "https://dl.polyhaven.org/file/ph-assets/Models/";
  outside = {
    "https://api.polyhaven.com/files/WoodenChair_01": { gltf: { "1k": { gltf: { url: `${base}gltf/1k/c.gltf`, size: 1, include: {
      "textures/a b.png": { url: `${base}png/1k/ab.png`, size: png.length }, "c.bin": { url: `${base}gltf/4k/c.bin`, size: bin.length } } } } } },
    [`${base}gltf/1k/c.gltf`]: {
      asset: { version: "2.0" }, scene: 0, scenes: [{ nodes: [0] }], nodes: [{ mesh: 0 }],
      meshes: [{ primitives: [{ attributes: { POSITION: 0, TEXCOORD_0: 1 }, material: 0 }] }],
      materials: [{ pbrMetallicRoughness: { baseColorTexture: { index: 0 } } }], textures: [{ source: 0 }], images: [{ uri: "textures/a%20b.png" }],
      accessors: [{ bufferView: 0, componentType: 5126, count: 3, type: "VEC3", min: [0, 0, 0], max: [1, 1, 0] }, { bufferView: 1, componentType: 5126, count: 3, type: "VEC2" }],
      bufferViews: [{ buffer: 0, byteLength: 36, target: 34962 }, { buffer: 0, byteOffset: 36, byteLength: 24, target: 34962 }], buffers: [{ uri: "c.bin", byteLength: 60 }],
    },
    [`${base}png/1k/ab.png`]: png, [`${base}gltf/4k/c.bin`]: bin,
  };
  const id = "polyhaven-WoodenChair_01";
  const info = (await get(`/v1/models/${id}/download`)).body;
  assert.equal(info.file.url, `https://api.test/v1/models/${id}/file?resolution=1k`);
  const res = await call(new URL(info.file.url).pathname + "?resolution=1k");
  assert.equal(res.headers.get("content-type"), "model/gltf-binary");
  assert.equal(res.headers.get("x-model-license"), "CC0-1.0");
  const glb = new Uint8Array(await res.arrayBuffer());
  const report = await validator.validateBytes(glb);
  assert.equal(report.issues.numErrors, 0, JSON.stringify(report.issues.messages));
  assert.equal(report.info.totalTriangleCount, 1);
  assert.equal(report.info.resources.filter((r) => r.storage === "buffer-view").length, 1);
  assert.equal((await get(`/v1/models/${id}/file?resolution=4k`)).body.error, "no_such_resolution");
  assert.ok(calls.at(-1).headers.get("user-agent").startsWith("3d-model-library"));
});

test("Gazebo and Google scans come as the zip that includes their textures", async () => {
  const m = await firstOf("q=vending+machine&source=gazebo");
  const { file } = (await get(`/v1/models/${m.id}/download`)).body;
  assert.equal(file.format, "zip");
  assert.match(file.url, /^https:\/\/fuel\.gazebosim\.org\/1\.0\/\w+\/models\/([^/]+)\/\d+\/\1\.zip$/);
});

test("bad input gets a clear 4xx, never a 500", async () => {
  for (const [path, status] of [["/v1/search", 400], ["/v1/search?q=x&limit=abc", 400], ["/v1/search?q=x&commercial=maybe", 400],
    ["/v1/download?q=zzqqxxyy", 404], ["/v1/models/nope", 404], ["/v1/models/nope/file", 404], ["/v1/models/%E0%A4%A/file", 400],
    ["/v1/models/__proto__", 404], ["/v1/models/khronos-Fox/download?resolution=9k", 400], ["/nothing", 404]]) {
    const r = await get(path);
    assert.equal(r.status, status, path);
    assert.ok(r.body.message, path);
  }
  assert.equal((await get("/v1/search?q=constructor")).status, 200);
  assert.equal((await get("/v1/search?q=%F0%9F%9A%97")).body.count, 0);
  const unfilled = { "X-Sketchfab-Token": "${SKETCHFAB_TOKEN}" };
  assert.equal((await get("/v1/search?q=x", unfilled)).status, 200);
  assert.match((await get(`/v1/models/${(await firstOf("q=chair&source=sketchfab")).id}/download`, unfilled)).body.message, /doesn't hold a Sketchfab token/);
});

test("optional API keys and rate limit", async () => {
  const keyed = { ...env, API_KEYS: "one, two" };
  assert.equal((await get("/v1/search?q=car", {}, keyed)).status, 401);
  assert.equal((await get("/v1/search?q=car", { "X-Api-Key": "two" }, keyed)).status, 200);
  const limited = await get("/v1/search?q=car", {}, { ...env, LIMITER: { limit: async () => ({ success: false }) } });
  assert.deepEqual([limited.status, limited.headers.get("retry-after")], [429, "60"]);
});

test("every path in openapi.json is served", async () => {
  const { body } = await get("/openapi.json");
  for (const path of Object.keys(body.paths)) {
    const r = await call(path.replace("{id}", "khronos-Fox") + (path.includes("{") ? "" : "?q=fox&open_only=1"));
    assert.ok(r.status < 400, `${path} ${r.status}`);
  }
});

test("MCP: list tools, search, download, errors", async () => {
  const client = new Client({ name: "test", version: "1" });
  await client.connect(new StreamableHTTPClientTransport(new URL("https://api.test/mcp"), {
    fetch: (url, init) => worker.fetch(new Request(url, init), env), requestInit: { headers: { "X-Sketchfab-Token": TOKEN } } }));
  assert.deepEqual((await client.listTools()).tools.map((t) => t.name), ["search_models", "get_model", "download_model"]);

  const found = await client.callTool({ name: "search_models", arguments: { query: "wooden chair", commercial: true, limit: 3 } });
  assert.equal(found.structuredContent.count, 3);
  const id = found.structuredContent.results[0].id;
  assert.equal((await client.callTool({ name: "get_model", arguments: { id } })).structuredContent.id, id);

  fakeSketchfab(id.slice(10));
  const got = await client.callTool({ name: "download_model", arguments: { id } });
  assert.equal(got.structuredContent.file.url, "https://cdn.example/x.glb?sig=1");
  assert.equal(got.content.find((c) => c.type === "resource_link").uri, got.structuredContent.file.url);
  assert.ok(!JSON.stringify(got).includes(TOKEN));

  const bad = await client.callTool({ name: "download_model", arguments: {} });
  assert.equal(bad.isError, true);
  await client.close();
});
