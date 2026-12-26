// Tries a running server for real: node test/live.mjs https://YOUR-SERVER
// Fails if the server itself is wrong. A source site that is down is only reported.
import { Client, StreamableHTTPClientTransport } from "@modelcontextprotocol/client";
import validator from "gltf-validator";
import { inflateRawSync } from "node:zlib";

const base = process.argv[2]?.replace(/\/+$/, "");
if (!base) throw new Error("usage: node test/live.mjs https://YOUR-SERVER");
let failed = false;

async function check(name, fn, { source = false } = {}) {
  try {
    console.log(`- ok: ${name}: ${await fn()}`);
  } catch (e) {
    if (!source) failed = true;
    console.log(`- ${source ? "SOURCE PROBLEM" : "FAILED"}: ${name}: ${e.message}`);
  }
}
const must = (ok, what) => { if (!ok) throw new Error(what); };
const get = async (path, headers) => {
  const res = await fetch(base + path, { headers });
  return { status: res.status, body: await res.json() };
};
async function bytes(url) {
  const res = await fetch(url);
  must(res.ok, `HTTP ${res.status} ${res.headers.get("content-type")?.includes("json") ? (await res.json()).message : ""}`);
  return new Uint8Array(await res.arrayBuffer());
}
async function glb(url) {
  const data = await bytes(url);
  const report = await validator.validateBytes(data);
  must(report.issues.numErrors === 0, `${report.issues.numErrors} glTF errors`);
  return `${(data.length / 1e6).toFixed(1)} MB, ${report.info.totalTriangleCount} triangles, valid .glb`;
}
/** {name: () => contents} for the files in a zip, read from its central directory. */
function unzip(data) {
  const b = Buffer.from(data);
  const end = b.lastIndexOf(Buffer.from([0x50, 0x4b, 5, 6]));
  must(b[0] === 0x50 && end > 0, "not a zip");
  const files = {};
  for (let i = 0, at = b.readUInt32LE(end + 16); i < b.readUInt16LE(end + 10); i++) {
    const [method, size, name, extra, note, start] = [b.readUInt16LE(at + 10), b.readUInt32LE(at + 20), b.readUInt16LE(at + 28), b.readUInt16LE(at + 30), b.readUInt16LE(at + 32), b.readUInt32LE(at + 42)];
    files[b.toString("utf8", at + 46, at + 46 + name)] = () => {
      const from = start + 30 + b.readUInt16LE(start + 26) + b.readUInt16LE(start + 28);
      const raw = b.subarray(from, from + size);
      return method === 8 ? inflateRawSync(raw) : raw;
    };
    at += 46 + name + extra + note;
  }
  return files;
}
const pick = async (q) => {
  const { status, body } = await get(`/v1/download?${q}`);
  must(status === 200, `${status} ${body.message}`);
  return body;
};

// A new workers.dev address can take a little while to answer.
for (let i = 0; i < 24; i++) {
  if ((await fetch(base).catch(() => null))?.ok) break;
  await new Promise((r) => setTimeout(r, 5000));
}

await check("server", async () => {
  const { status, body } = await get("/");
  must(status === 200 && body.models > 100000, `status ${status}`);
  return `${body.models} models`;
});
await check("search", async () => {
  const slow = [];
  for (const q of ["wooden chair", "low poly car", "old brass telescope on a tripod"]) {
    const t = performance.now();
    const { status, body } = await get(`/v1/search?q=${encodeURIComponent(q)}&commercial=true`);
    must(status === 200 && body.count === 10, `"${q}": status ${status}`);
    slow.push(Math.round(performance.now() - t));
  }
  return `${slow.join(", ")} ms`;
});
await check("MCP: a model by name", async () => {
  const client = new Client({ name: "live-check", version: "1" });
  await client.connect(new StreamableHTTPClientTransport(new URL(`${base}/mcp`)));
  const { tools } = await client.listTools();
  const got = await client.callTool({ name: "download_model", arguments: { query: "toy car", commercial: true } });
  must(tools.length === 3 && !got.isError, got.content?.[0]?.text ?? "no answer");
  await client.close();
  return `${got.structuredContent.name}, ${await glb(got.structuredContent.file.url)}`;
});
await check("Sketchfab without a token", async () => {
  const s = (await get("/v1/search?q=wooden+chair&source=sketchfab&limit=1")).body.results[0];
  const { status, body } = await get(`/v1/models/${s.id}/download`);
  must(status === 401 && body.error === "sketchfab_token_required", `status ${status}`);
  return "asks for the caller's own token";
});
// A made-up token: shows that Sketchfab is reached and that its refusal comes back clearly.
await check("Sketchfab with a wrong token", async () => {
  const s = (await get("/v1/search?q=wooden+chair&source=sketchfab&limit=1")).body.results[0];
  const { status, body } = await get(`/v1/models/${s.id}/download`, { "X-Sketchfab-Token": "0".repeat(32) });
  must(status === 401 && body.error === "sketchfab_token_rejected", `status ${status}, ${body.error}: ${body.message}`);
  return "Sketchfab refuses it, as it should";
}, { source: true });
await check("Khronos, packed", async () => glb(`${base}/v1/models/khronos-SheenCloth/file`), { source: true });
await check("Poly Haven, packed", async () => glb((await pick("q=wooden+chair&source=polyhaven")).file.url), { source: true });
await check("Poly Haven at 2k", async () => glb(`${base}/v1/models/polyhaven-ArmChair_01/file?resolution=2k`), { source: true });
await check("NASA", async () => glb((await pick("q=astronaut&source=nasa")).file.url), { source: true });
for (const [site, q] of [["Google Scanned Objects", "q=timberland+boat+shoe&source=gso"], ["Gazebo", "q=vending+machine&source=gazebo"],
  ["OpenGameArt", "q=destroyed+walls&source=opengameart"]]) {
  await check(site, async () => {
    const { file } = await pick(q);
    const data = await bytes(file.url);
    const files = unzip(data);
    const names = Object.keys(files).filter((n) => !n.includes("thumbnails/"));
    must(names.some((n) => n.toLowerCase().endsWith(`.${file.contains}`)), `no .${file.contains} in ${names.join(", ")}`);
    const maps = names.filter((n) => n.endsWith(".mtl")).flatMap((n) => files[n]().toString().match(/^map_Kd .*$/gm) ?? []);
    return `${(data.length / 1e6).toFixed(1)} MB zip: ${names.filter((n) => /\.(obj|mtl|dae|png|jpe?g|tga)$/i.test(n)).slice(0, 6).join(", ")}; ${maps.slice(0, 2).join(", ") || "no texture in the material"}`;
  }, { source: true });
}
process.exitCode = failed ? 1 : 0;
