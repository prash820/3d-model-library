// Runs the Worker's own code against the real index, with the outside world faked.
//   npm run index && npm test
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { Client, StreamableHTTPClientTransport } from "@modelcontextprotocol/client";
import validator from "gltf-validator";
import worker from "../src/index.js";
import { licenseInfo } from "../src/license.js";
import { Ledger } from "../src/ledger.js";

const INDEX = new URL("../index/", import.meta.url);
const assets = {
  fetch: async (req) => {
    const file = new URL(new URL(req.url).pathname.slice(1), INDEX);
    return fs.existsSync(file) ? new Response(fs.readFileSync(file)) : new Response("", { status: 404 });
  },
};
// The same key logic as in production, on an in-memory SQLite in place of the Durable Object's.
let today = new Date("2027-01-15T12:00:00Z");
function keyStore() {
  const db = new DatabaseSync(":memory:");
  const ledger = new Ledger({ exec: (query, ...values) => { const rows = db.prepare(query).all(...values); return { toArray: () => rows }; } }, () => today);
  return { idFromName: () => "keys", get: () => ledger };
}
const env = { ASSETS: assets, KEYS: keyStore(), KEYS_REQUIRED: "false" };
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

test("rate limit by address", async () => {
  const limited = await get("/v1/search?q=car", {}, { ...env, LIMITER: { limit: async () => ({ success: false }) } });
  assert.deepEqual([limited.status, limited.headers.get("retry-after")], [429, "60"]);
});

const ADMIN = "a-long-enough-admin-key-0123";
const locked = () => ({ ASSETS: assets, KEYS: keyStore(), KEYS_REQUIRED: "true", ADMIN_KEY: ADMIN });
async function manage(e, method, path, data, admin = ADMIN) {
  const res = await worker.fetch(new Request(`https://api.test/admin${path}`, { method, headers: { Authorization: `Bearer ${admin}` }, body: data && JSON.stringify(data) }), e);
  return { status: res.status, headers: res.headers, body: res.headers.get("content-type").includes("json") ? await res.json() : await res.text() };
}
const makeKey = async (e, data) => (await manage(e, "POST", "/keys", { name: "Test", ...data })).body;
const usageOf = async (e, id) => (await manage(e, "GET", "/keys")).body.keys.find((k) => k.id === id);

test("keys: missing and wrong ones are refused on every search and download", async () => {
  const e = locked();
  for (const path of ["/v1/search?q=car", "/v1/download?q=toy+car", "/v1/models/khronos-ToyCar", "/v1/models/khronos-ToyCar/download", "/v1/models/khronos-ToyCar/file", "/v1/usage"]) {
    assert.deepEqual([(await get(path, {}, e)).status, (await get(path, {}, e)).body.error], [401, "api_key_required"], path);
    for (const key of ["m3d_wrong", "x".repeat(5000), "' OR 1=1 --"]) {
      const r = await get(path, { "X-Api-Key": key }, e);
      assert.deepEqual([r.status, r.body.error], [401, "api_key_invalid"], path);
    }
  }
  assert.equal((await get("/v1/search?q=car&key=anything", {}, e)).status, 401);
  assert.equal((await get("/", {}, e)).body.key_required, true);
  assert.equal((await get("/openapi.json", {}, e)).status, 200);
});

test("keys: searches and delivered models are counted apart, failures aren't counted", async () => {
  const e = locked();
  const { key, id } = await makeKey(e);
  assert.match(key, /^m3d_[A-Za-z0-9]{32}$/);
  const h = { "X-Api-Key": key };
  await get("/v1/search?q=car", h, e);
  await get("/v1/search?q=chair", h, e);
  await get("/v1/models/khronos-ToyCar", h, e);
  const got = await get("/v1/download?q=toy+car", h, e);
  assert.equal(got.body.usage.models_used, 1);
  assert.equal((await get("/v1/download?q=zzqqxxyy", h, e)).status, 404);
  assert.equal((await get("/v1/models/khronos-DamagedHelmet/download?commercial=1", h, e)).status, 403);
  assert.equal((await get("/v1/search", h, e)).status, 400);
  const u = await usageOf(e, id);
  assert.deepEqual([u.models_used, u.searches_used, u.models_limit, u.searches_limit], [1, 2, 100, 2000]);
  assert.deepEqual((await get("/v1/usage", h, e)).body, { models_used: 1, models_limit: 100, searches_used: 2, searches_limit: 2000, resets_at: "2027-02-01T00:00:00.000Z" });
});

test("keys: the limit stops a key, and a new month starts it again", async () => {
  const e = locked();
  const { key, id } = await makeKey(e, { monthly_limit: 2 });
  const h = { "X-Api-Key": key };
  const statuses = await Promise.all([1, 2, 3, 4].map(async () => (await get("/v1/models/khronos-ToyCar/download", h, e)).status));
  assert.deepEqual(statuses.sort(), [200, 200, 429, 429]); // at once, and still exactly two
  const over = await get("/v1/models/khronos-ToyCar/download", h, e);
  assert.equal(over.body.error, "monthly_limit_reached");
  assert.match(over.body.message, /used its 2 models.*2027-02-01/);
  assert.ok(+over.headers.get("retry-after") > 0);
  assert.equal((await get("/v1/search?q=car", h, e)).status, 200); // searches have their own allowance
  await manage(e, "PATCH", `/keys/${id}`, { monthly_limit: 3 });
  assert.equal((await get("/v1/models/khronos-ToyCar/download", h, e)).status, 200);
  for (let i = 0; i < 59; i++) await e.KEYS.get().use((await usageHash(key)), "searches");
  assert.equal((await get("/v1/search?q=car", h, e)).body.error, "monthly_limit_reached");
  today = new Date("2027-02-01T00:00:01Z");
  assert.equal((await get("/v1/models/khronos-ToyCar/download", h, e)).status, 200);
  assert.deepEqual((await usageOf(e, id)).history, [{ month: "2027-02", models: 1, searches: 0 }, { month: "2027-01", models: 3, searches: 60 }]);
  today = new Date("2027-01-15T12:00:00Z");
});
const usageHash = async (key) => Buffer.from(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(key))).toString("hex");

test("keys: switched off at once, and back on", async () => {
  const e = locked();
  const { key, id } = await makeKey(e);
  const h = { "X-Api-Key": key };
  assert.equal((await get("/v1/search?q=car", h, e)).status, 200);
  await manage(e, "PATCH", `/keys/${id}`, { active: false });
  const off = await get("/v1/search?q=car", h, e);
  assert.deepEqual([off.status, off.body.error], [403, "api_key_off"]);
  await manage(e, "PATCH", `/keys/${id}`, { active: true });
  assert.equal((await get("/v1/search?q=car", h, e)).status, 200);
});

test("keys: a packed file's link works without the key, for that file, for an hour", async () => {
  const e = locked();
  const { key, id } = await makeKey(e);
  const base = "https://raw.githubusercontent.com/KhronosGroup/glTF-Sample-Assets/main/Models/AnimatedCube/glTF/AnimatedCube.gltf";
  outside = { [base]: { asset: { version: "2.0" } } };
  const { file } = (await get("/v1/models/khronos-AnimatedCube/download", { "X-Api-Key": key }, e)).body;
  const link = new URL(file.url);
  const open = (u) => worker.fetch(new Request(u), e);
  assert.equal((await open(link)).status, 200);
  assert.equal((await open(link)).status, 200);
  assert.equal((await usageOf(e, id)).models_used, 1);
  for (const change of [(u) => { u.pathname = "/v1/models/khronos-ToyCar/file"; }, (u) => u.searchParams.set("expires", "9999999999"), (u) => u.searchParams.set("signature", "AAAA"), (u) => u.searchParams.set("signature", "%%%"), (u) => u.searchParams.set("resolution", "4k")]) {
    const u = new URL(link);
    change(u);
    assert.equal((await open(u)).status, 401, u.href);
  }
  const clock = Date.now;
  Date.now = () => clock() + 3601e3;
  try { assert.equal((await open(link)).status, 401); } finally { Date.now = clock; }
  assert.equal((await call("/v1/models/khronos-AnimatedCube/file", { "X-Api-Key": key }, e)).status, 200);
  assert.equal((await usageOf(e, id)).models_used, 2);
});

test("admin: closed without the admin key, and never repeats a key", async () => {
  const e = locked();
  for (const [method, path] of [["GET", "/keys"], ["POST", "/keys"], ["PATCH", "/keys/abcdefghij"], ["DELETE", "/keys/abcdefghij"], ["PATCH", "/settings"]]) {
    const r = await manage(e, method, path, method === "GET" ? undefined : { name: "x" }, "wrong");
    assert.deepEqual([r.status, r.body.error, r.headers.get("access-control-allow-origin")], [401, "admin_key_wrong", null], path);
    assert.equal((await manage({ ...e, ADMIN_KEY: undefined }, method, path, undefined, "")).status, 503);
    assert.equal((await manage({ ...e, ADMIN_KEY: "short" }, method, path, undefined, "short")).status, 503);
  }
  const { key, id } = await makeKey(e, { name: "Ragul <script>" });
  const text = JSON.stringify((await manage(e, "GET", "/keys")).body);
  assert.ok(!text.includes(key) && text.includes(key.slice(-4)));
  assert.ok(!JSON.stringify(e.KEYS.get().rows("SELECT * FROM keys")).includes(key));
  for (const bad of [{ name: "" }, { name: "x".repeat(81) }, { name: 5 }, { monthly_limit: 0 }, { monthly_limit: 1.5 }, { monthly_limit: "9" }]) assert.equal((await manage(e, "POST", "/keys", { name: "ok", ...bad })).status, 400, JSON.stringify(bad));
  assert.equal((await manage(e, "PATCH", `/keys/${id}`, { active: "no" })).status, 400);
  assert.equal((await manage(e, "PATCH", "/keys/abcdefghij", { active: false })).status, 404);
  assert.equal((await manage(e, "PATCH", "/settings", { default_monthly_limit: 7 })).status, 200);
  assert.equal((await usageOf(e, id)).models_limit, 7);
  assert.equal((await manage(e, "DELETE", `/keys/${id}`)).status, 200);
  assert.equal((await get("/v1/search?q=car", { "X-Api-Key": key }, e)).status, 401);
});

test("admin page: opens for anyone but holds nothing, and its script is valid", async () => {
  const { status, headers, body } = await manage(locked(), "GET", "", undefined, "");
  assert.equal(status, 200);
  const nonce = /script-src 'nonce-([^']+)'/.exec(headers.get("content-security-policy"))[1];
  const script = new RegExp(`<script nonce="${nonce.replace(/[+/=]/g, "\\$&")}">([^]*)</script>`).exec(body)[1];
  new Function(script); // throws on a syntax error
  assert.ok(!body.includes(ADMIN));
});

test("keys over MCP: connecting is open, tools need a key, by header or address", async () => {
  const e = locked();
  const { key, id } = await makeKey(e, { monthly_limit: 1 });
  const connect = async (address, headers = {}) => {
    const c = new Client({ name: "test", version: "1" });
    await c.connect(new StreamableHTTPClientTransport(new URL(address), { fetch: (url, init) => worker.fetch(new Request(url, init), e), requestInit: { headers } }));
    return async (name, args) => { const r = await c.callTool({ name, arguments: args }); return r.isError ? JSON.parse(r.content[0].text).error : r.structuredContent; };
  };
  const none = await connect("https://api.test/mcp");
  for (const [tool, args] of [["search_models", { query: "car" }], ["get_model", { id: "khronos-ToyCar" }], ["download_model", { query: "toy car" }]]) assert.equal(await none(tool, args), "api_key_required");
  assert.equal(await (await connect("https://api.test/mcp", { "X-Api-Key": "m3d_nope" }))("search_models", { query: "car" }), "api_key_invalid");
  const header = await connect("https://api.test/mcp", { "X-Api-Key": key });
  assert.equal((await header("search_models", { query: "car" })).count, 10);
  const address = await connect(`https://api.test/mcp?key=${key}`);
  assert.equal((await address("download_model", { query: "toy car" })).usage.models_used, 1);
  assert.equal(await address("download_model", { query: "toy car" }), "monthly_limit_reached");
  await manage(e, "PATCH", `/keys/${id}`, { active: false });
  assert.equal(await header("search_models", { query: "car" }), "api_key_off");
});

test("every path in openapi.json is served", async () => {
  const { body } = await get("/openapi.json");
  for (const path of Object.keys(body.paths)) {
    const r = await call(path.replace("{id}", "khronos-Fox") + (path.includes("{") ? "" : "?q=fox&open_only=1"));
    assert.ok(r.status < 400 || path === "/v1/usage", `${path} ${r.status}`); // usage always needs a key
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
