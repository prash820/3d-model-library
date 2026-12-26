// 3D Model Library API + MCP server, as one Cloudflare Worker.

import { Catalog, MAX_RESULTS } from "./catalog.js";
import { ApiError, RESOLUTIONS, fileResponse } from "./download.js";
import { deliver, details, find, search } from "./service.js";
import { Access, keysRequired, linkIsSigned } from "./access.js";
import { admin } from "./admin.js";
import { handleMcp } from "./mcp.js";
import { openapi } from "./openapi.js";

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "*, Authorization",
  "Access-Control-Expose-Headers": "X-Model-License, X-Model-Credit, Link, Content-Disposition, Retry-After",
};

const NO_STORE = { "Cache-Control": "no-store" };
const json = (data, status = 200, headers = {}) =>
  new Response(JSON.stringify(data, null, 1), { status, headers: { "Content-Type": "application/json; charset=utf-8", ...headers } });

const TRUE = new Set(["1", "true", "yes"]), FALSE = new Set(["0", "false", "no", ""]);

function options(params, token) {
  const flag = (k) => {
    const v = (params.get(k) ?? "").toLowerCase();
    if (!TRUE.has(v) && !FALSE.has(v)) throw new ApiError(400, "bad_request", `${k} must be true or false.`);
    return TRUE.has(v);
  };
  const int = (k, max) => {
    const v = params.get(k);
    if (v === null || v === "") return undefined;
    if (!/^\d{1,9}$/.test(v) || +v < 1) throw new ApiError(400, "bad_request", `${k} must be a whole number above 0.`);
    return Math.min(+v, max);
  };
  const resolution = params.get("resolution") ?? "1k";
  if (!RESOLUTIONS.includes(resolution)) throw new ApiError(400, "bad_request", `resolution must be one of ${RESOLUTIONS.join(", ")}.`);
  return {
    commercial: flag("commercial"), modifiable: flag("modifiable"), animated: flag("animated"), open_only: flag("open_only"),
    glb_only: flag("glb_only"), include_noai: flag("include_noai"), allow_noai: flag("allow_noai"),
    max_faces: int("max_faces", 0xffffff), limit: int("limit", MAX_RESULTS) ?? 10, source: params.get("source") || undefined, resolution, token,
  };
}

/**
 * The caller's own Sketchfab token, as the Authorization value Sketchfab expects. Never logged or stored.
 * undefined when there is none, null when it can't be one (an unfilled "${TOKEN}", say): everything
 * that needs no token still works, and Sketchfab downloads explain what's wrong.
 */
function sketchfabToken(request) {
  const t = (request.headers.get("X-Sketchfab-Token") ?? "").trim();
  if (!t) return undefined;
  if (!/^((Token|Bearer) )?[\w.~+/=-]{8,512}$/i.test(t)) return null;
  return t.includes(" ") ? t : `Token ${t}`;
}

async function throttle(request, env) {
  if (env.LIMITER) {
    const { success } = await env.LIMITER.limit({ key: request.headers.get("CF-Connecting-IP") ?? "local" });
    if (!success) throw new ApiError(429, "rate_limited", "Too many requests from this address. Wait a minute.", { retry_after: 60 });
  }
}

function required(params, k) {
  const v = params.get(k)?.trim();
  if (!v || v.length > 200) throw new ApiError(400, "bad_request", `${k} is required, up to 200 characters.`);
  return v;
}

async function route(request, env) {
  const url = new URL(request.url);
  const path = url.pathname.replace(/\/+$/, "") || "/";
  if (path === "/openapi.json") return json(openapi(url.origin));
  await throttle(request, env);
  if (path === "/admin" || path.startsWith("/admin/")) return admin(request, env, path);
  const access = new Access(request, env);
  const token = sketchfabToken(request);
  if (path === "/mcp") return handleMcp(request, env, { origin: url.origin, token, access });
  if (request.method !== "GET" && request.method !== "HEAD") throw new ApiError(405, "method_not_allowed", "Use GET.");

  if (path === "/") {
    const { meta } = await new Catalog(env.ASSETS).base();
    return json({
      name: "3D Model Library", models: meta.total, by_source: meta.by_source, catalog_built: meta.built, key_required: keysRequired(env), version: env.VERSION?.id,
      http: { search: "/v1/search?q=vintage+car&commercial=true", details: "/v1/models/{id}", download: "/v1/models/{id}/download", download_by_name: "/v1/download?q=damaged+helmet", usage: "/v1/usage", openapi: "/openapi.json" },
      mcp: `${url.origin}/mcp`, docs: "https://github.com/prash820/3d-model-library/blob/main/api/README.md",
      thanks: "Sketchfab, Poly Haven (powered by the Poly Haven API), Khronos, NASA, Google Research, Open Robotics and OpenGameArt host these models.",
    });
  }
  const opts = { ...options(url.searchParams, token), origin: url.origin };
  const params = url.searchParams;
  if (path === "/v1/usage") {
    const grant = await access.take();
    if (!grant) throw new ApiError(401, "api_key_required", "Send your key in the X-Api-Key header to see its usage.");
    return json(grant.usage, 200, NO_STORE);
  }
  if (path === "/v1/search") {
    const query = required(params, "q");
    return access.count("searches", async () => json(await search(env, { ...opts, query }), 200, { "Cache-Control": "private, max-age=3600" }));
  }
  if (path === "/v1/download") return json(await deliver(env, { ...opts, query: required(params, "q") }, access), 200, NO_STORE);

  const m = /^\/v1\/models\/([^/]+)(?:\/(download|file))?$/.exec(path);
  if (m) {
    let id;
    try { id = decodeURIComponent(m[1]); } catch { throw new ApiError(400, "bad_request", "The id isn't encoded correctly."); }
    if (!m[2]) {
      await access.take();
      return json(await details(env, id), 200, { "Cache-Control": "private, max-age=3600" });
    }
    if (m[2] === "download") return json(await deliver(env, { ...opts, id }, access), 200, NO_STORE);
    const send = async () => {
      const { rec, meta } = await find(env, id);
      return fileResponse(rec, meta, opts);
    };
    // A signed link was counted when it was handed out.
    return (await linkIsSigned(env, url, id)) ? send() : access.count("models", send);
  }
  throw new ApiError(404, "not_found", "No such endpoint. See /openapi.json.");
}

export default {
  async fetch(request, env) {
    if (request.method === "OPTIONS" && !new URL(request.url).pathname.startsWith("/admin")) return new Response(null, { status: 204, headers: { ...CORS, "Access-Control-Max-Age": "86400" } });
    let res;
    try {
      res = await route(request, env);
    } catch (e) {
      if (e instanceof ApiError) res = json({ error: e.code, message: e.message, ...e.extra }, e.status, e.extra.retry_after ? { "Retry-After": String(e.extra.retry_after) } : {});
      else {
        console.error(e.stack);
        res = json({ error: "internal", message: "Something went wrong on the server." }, 500);
      }
    }
    if (new URL(request.url).pathname.startsWith("/admin")) return res; // same origin only, so no CORS
    res = new Response(res.body, res);
    for (const [k, v] of Object.entries(CORS)) res.headers.set(k, v);
    return res;
  },
};
