// The three operations, shared by the HTTP API and the MCP tools.

import { Catalog } from "./catalog.js";
import { describe } from "./license.js";
import { ApiError, download } from "./download.js";
import { signLink } from "./access.js";

export async function search(env, args) {
  const cat = new Catalog(env.ASSETS);
  const hits = await cat.search(args.query, args);
  const { meta } = await cat.base();
  return {
    query: args.query,
    count: hits.length,
    results: hits.map((h) => ({ match: h.score, good_match: h.good, ...describe(h.record, meta) })),
  };
}

export async function details(env, id) {
  const { rec, meta } = await find(env, id);
  return describe(rec, meta);
}

export async function find(env, id) {
  const cat = new Catalog(env.ASSETS);
  const [rec, { meta }] = await Promise.all([cat.get(id), cat.base()]);
  if (!rec) throw new ApiError(404, "not_found", `No model with id "${String(id).slice(0, 100)}". Ids come from search results.`);
  return { rec, meta };
}

/** By id, or by name: a name picks the best match the caller is able to download. */
export async function getFile(env, { id, query, ...opts }) {
  if (id) {
    const { rec, meta } = await find(env, id);
    return download(rec, meta, opts);
  }
  const cat = new Catalog(env.ASSETS);
  const { meta } = await cat.base();
  const pick = async (extra) => (await cat.search(query, { ...opts, include_noai: opts.allow_noai, ...extra, limit: 5 })).filter((h) => h.good);
  let hits = await pick({ open_only: opts.open_only || !opts.token });
  // Without a token only open models can be downloaded; if none match, say what a token would unlock.
  if (!hits.length && !opts.token && !opts.open_only) hits = await pick({});
  if (!hits.length) throw new ApiError(404, "no_match", `No model's name is a good match for "${String(query).slice(0, 100)}". Try fewer or other words, or search to see near matches.`);
  const got = await download(hits[0].record, meta, opts);
  return {
    ...got, match: hits[0].score,
    other_matches: hits.slice(1).map((h) => ({ id: h.record.id, name: h.record.name, page: h.record.url })),
  };
}

/** getFile for a caller: counted against their key, with a link they can fetch without it. */
export function deliver(env, args, access) {
  return access.count("models", async (grant) => {
    const got = await getFile(env, args);
    if (!grant) return got;
    if (got.file.url.startsWith(`${args.origin}/`)) got.file = { ...got.file, url: await signLink(env, got.file.url, got.id), expires_in_seconds: 3600 };
    return { ...got, usage: grant.usage };
  });
}
