// Lets a request in: checks its key, counts what it uses, and signs links to packed files.

import { ApiError } from "./download.js";
import { sha256 } from "./ledger.js";

export const store = (env) => env.KEYS.get(env.KEYS.idFromName("keys"));
export const keysRequired = (env) => env.KEYS_REQUIRED === "true";

const LINK_SECONDS = 3600;
let secret; // the link-signing key, kept for the life of the isolate

const MESSAGE = {
  missing: "This server needs a key. Send yours in the X-Api-Key header. The library itself is free to search at https://prash820.github.io/3d-model-library/",
  invalid: "This key isn't valid. Check that it was copied whole.",
  off: "This key has been switched off. Ask the person who gave it to you.",
};

export class Access {
  constructor(request, env) {
    this.env = env;
    const url = new URL(request.url);
    // Some MCP clients can only be given an address, so /mcp also takes the key as ?key=
    this.key = (request.headers.get("X-Api-Key") ?? (url.pathname === "/mcp" ? url.searchParams.get("key") : null) ?? "").trim();
  }

  /** Check the key and count one use of `kind`. Returns null when no key is needed and none was sent. */
  async take(kind) {
    if (!this.key) {
      if (keysRequired(this.env)) throw new ApiError(401, "api_key_required", MESSAGE.missing);
      return null;
    }
    const grant = this.key.length > 200 ? { reason: "invalid" } : await store(this.env).use(await sha256(this.key), kind);
    if (grant.ok) return grant;
    if (grant.reason === "limit") {
      const { usage } = grant;
      throw new ApiError(429, "monthly_limit_reached", `This key has used its ${usage[`${kind}_limit`]} ${kind} for the month. It resets on ${usage.resets_at.slice(0, 10)}.`,
        { usage, retry_after: Math.max(1, Math.ceil((Date.parse(usage.resets_at) - Date.now()) / 1000)) });
    }
    throw new ApiError(grant.reason === "off" ? 403 : 401, `api_key_${grant.reason}`, MESSAGE[grant.reason]);
  }

  /** Run `fn` as one counted use. If it fails, nothing was delivered, so the use is given back. */
  async count(kind, fn) {
    const grant = await this.take(kind);
    try {
      return await fn(grant);
    } catch (e) {
      if (grant) await store(this.env).refund(grant.id, grant.month, kind);
      throw e;
    }
  }
}

async function signature(env, id, resolution, expires) {
  secret ??= crypto.subtle.importKey("raw", new TextEncoder().encode(await store(env).linkSecret()), { name: "HMAC", hash: "SHA-256" }, false, ["sign", "verify"]);
  return [await secret, new TextEncoder().encode(`${id}\n${resolution}\n${expires}`)];
}

/** A link to a packed file, already counted, that works without the key for an hour. */
export async function signLink(env, link, id) {
  const url = new URL(link);
  const expires = Math.floor(Date.now() / 1000) + LINK_SECONDS;
  const [key, text] = await signature(env, id, url.searchParams.get("resolution") ?? "1k", expires);
  const mac = new Uint8Array(await crypto.subtle.sign("HMAC", key, text));
  url.searchParams.set("expires", expires);
  url.searchParams.set("signature", btoa(String.fromCharCode(...mac)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""));
  return url.href;
}

export async function linkIsSigned(env, url, id) {
  const [expires, given] = [url.searchParams.get("expires"), url.searchParams.get("signature")];
  if (!given || !/^\d{10}$/.test(expires ?? "") || +expires < Date.now() / 1000) return false;
  let mac;
  try { mac = Uint8Array.from(atob(given.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0)); } catch { return false; }
  const [key, text] = await signature(env, id, url.searchParams.get("resolution") ?? "1k", expires);
  return crypto.subtle.verify("HMAC", key, mac, text);
}
