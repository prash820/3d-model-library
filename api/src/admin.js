// Managing keys: a page at /admin and the JSON calls behind it. Everything but the empty page
// needs the owner's ADMIN_KEY secret, sent as "Authorization: Bearer ...".

import { ApiError } from "./download.js";
import { store } from "./access.js";
import { sha256 } from "./ledger.js";

const MIN_ADMIN_KEY = 20;
const json = (data, status = 200) => new Response(JSON.stringify(data, null, 1), { status, headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" } });

async function mustBeOwner(request, env) {
  const own = (env.ADMIN_KEY ?? "").trim();
  if (own.length < MIN_ADMIN_KEY) throw new ApiError(503, "admin_key_not_set", `Keys can't be managed yet: the ADMIN_KEY secret isn't set, or is shorter than ${MIN_ADMIN_KEY} characters.`);
  const given = /^Bearer (.+)$/.exec(request.headers.get("Authorization") ?? "")?.[1].trim() ?? "";
  // Comparing hashes, so the time taken says nothing about how much of the guess was right.
  if ((await sha256(given)) !== (await sha256(own))) throw new ApiError(401, "admin_key_wrong", "That isn't the admin key.");
}

async function body(request) {
  try {
    const data = await request.json();
    if (data && typeof data === "object" && !Array.isArray(data)) return data;
  } catch { /* falls through */ }
  throw new ApiError(400, "bad_request", "Send a JSON object.");
}

const checked = (result) => {
  if (!result) throw new ApiError(404, "not_found", "No key with that id.");
  if (result.error) throw new ApiError(400, "bad_request", result.error);
  return result;
};

export async function admin(request, env, path) {
  const method = request.method;
  if (path === "/admin" && method === "GET") return page();
  await mustBeOwner(request, env);
  const keys = store(env);
  if (path === "/admin/keys" && method === "GET") return json(await keys.list());
  if (path === "/admin/keys" && method === "POST") return json(checked(await keys.create(await body(request))), 201);
  if (path === "/admin/settings" && method === "PATCH") return json(checked(await keys.setDefaultLimit((await body(request)).default_monthly_limit)));
  const id = /^\/admin\/keys\/([A-Za-z0-9]{10})$/.exec(path)?.[1];
  if (id && method === "PATCH") return json(checked(await keys.change(id, await body(request))));
  if (id && method === "DELETE") return json({ deleted: checked(await keys.remove(id)) });
  throw new ApiError(404, "not_found", "No such admin call.");
}

function page() {
  const nonce = btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(16))));
  return new Response(HTML.replaceAll("NONCE", nonce), {
    headers: {
      "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
      "Content-Security-Policy": `default-src 'none'; script-src 'nonce-${nonce}'; style-src 'nonce-${nonce}'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`,
    },
  });
}

const HTML = `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>Keys · 3D Model Library</title>
<style nonce="NONCE">
:root { color-scheme: light dark; --bg: light-dark(#f6f6f4, #161716); --card: light-dark(#fff, #1f2120); --text: light-dark(#1c1e1d, #eceeed); --soft: light-dark(#5f6663, #a0a8a4); --line: light-dark(#dcdfdd, #353937); --accent: light-dark(#0b6b4f, #4fc79c); --on: light-dark(#fff, #0c1a15); --bad: light-dark(#a5321f, #ff9b87); }
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--text); font: 16px/1.5 system-ui, sans-serif; }
main { max-width: 860px; margin: 0 auto; padding: 32px 16px 64px; }
h1 { font-size: 24px; margin: 0 0 4px; } h2 { font-size: 17px; margin: 0 0 12px; }
p { margin: 0 0 12px; } .soft { color: var(--soft); font-size: 14px; }
section { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 18px; margin-top: 16px; }
form { display: flex; flex-wrap: wrap; gap: 12px; align-items: end; }
label { display: grid; gap: 4px; font-size: 14px; color: var(--soft); } .grow { flex: 1 1 220px; }
input { font: inherit; color: var(--text); background: var(--bg); border: 1px solid var(--line); border-radius: 7px; padding: 8px 10px; width: 100%; min-height: 42px; } .num { width: 130px; }
button { font: inherit; border: 1px solid var(--line); background: transparent; color: var(--text); border-radius: 7px; padding: 8px 14px; min-height: 42px; cursor: pointer; }
button.main { background: var(--accent); border-color: var(--accent); color: var(--on); font-weight: 600; }
button:disabled { opacity: .5; cursor: default; } :focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
code { font: 15px/1.4 ui-monospace, monospace; overflow-wrap: anywhere; }
#made { border-color: var(--accent); } #made code { display: block; padding: 12px; background: var(--bg); border-radius: 7px; margin-bottom: 12px; }
.key { display: grid; grid-template-columns: 1fr auto; gap: 8px 16px; padding: 14px 0; border-top: 1px solid var(--line); } .key:first-child { border-top: 0; padding-top: 0; }
.name { font-weight: 600; overflow-wrap: anywhere; } .off .name, .off .use { color: var(--soft); }
.acts { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: end; }
.bar { height: 6px; background: var(--line); border-radius: 3px; overflow: hidden; margin: 6px 0; max-width: 320px; } .bar i { display: block; height: 100%; background: var(--accent); }
#error { color: var(--bad); min-height: 24px; margin: 12px 0 0; }
#rule { margin: 12px 0 0; } #signout { margin-top: 16px; } section p:last-child { margin-bottom: 0; }
[hidden] { display: none !important; }
@media (max-width: 560px) { .key { grid-template-columns: 1fr; } .acts { justify-content: start; } }
</style>
</head>
<body>
<main>
<h1>Keys</h1>
<p class="soft">Who can use the 3D library's API and MCP server, and how much.</p>
<p id="error" role="alert"></p>

<section id="signin">
  <form>
    <label class="grow">Admin key<input id="admin" type="password" autocomplete="current-password" required></label>
    <button class="main">Open</button>
  </form>
</section>

<div id="app" hidden>
  <section>
    <h2>Make a key</h2>
    <form id="create">
      <label class="grow">Who is it for?<input name="name" maxlength="80" required></label>
      <label>Models a month<input class="num" name="limit" type="number" min="1" step="1"></label>
      <button class="main">Make key</button>
    </form>
  </section>
  <section id="made" hidden>
    <h2>Copy this key now</h2>
    <p class="soft">It can't be shown again. If it's lost, switch it off and make another.</p>
    <code></code>
    <button class="main">Copy</button>
  </section>
  <section>
    <h2>Default monthly limit</h2>
    <form id="settings">
      <label>Models a month<input class="num" name="limit" type="number" min="1" step="1" required></label>
      <button>Save</button>
    </form>
    <p class="soft" id="rule"></p>
  </section>
  <section>
    <h2 id="count"></h2>
    <div id="keys"></div>
  </section>
  <p><button id="signout">Sign out</button></p>
</div>
</main>
<script nonce="NONCE">
const $ = (s) => document.querySelector(s);
const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
const num = (n) => n.toLocaleString();
const day = (iso) => new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
let admin = sessionStorage.getItem("admin") || "";

async function call(method, path, body) {
  const res = await fetch("/admin/" + path, { method, headers: { Authorization: "Bearer " + admin, ...(body ? { "Content-Type": "application/json" } : {}) }, body: body && JSON.stringify(body) });
  const data = await res.json().catch(() => ({ message: "The server gave no answer. Try again." }));
  if (!res.ok) { if (data.error === "admin_key_wrong") signOut(); throw new Error(data.message); }
  return data;
}
// Runs one action at a time, with its button off, and shows what went wrong.
async function act(button, fn) {
  $("#error").textContent = "";
  if (button) button.disabled = true;
  try { await fn(); } catch (e) { $("#error").textContent = e.message; scrollTo(0, 0); }
  if (button) button.disabled = false;
}
function signOut() { admin = ""; sessionStorage.removeItem("admin"); $("#app").hidden = true; $("#made").hidden = true; $("#made code").textContent = ""; $("#signin").hidden = false; }

function row(k) {
  const limit = el("input", { className: "num", type: "number", min: 1, step: 1, value: k.own_monthly_limit ?? "", placeholder: "default", ariaLabel: "Models a month for " + k.name });
  const save = el("button", { textContent: "Set limit" });
  save.onclick = () => act(save, async () => { await call("PATCH", "keys/" + k.id, { monthly_limit: limit.value ? Number(limit.value) : null }); await load(); });
  const flip = el("button", { textContent: k.active ? "Switch off" : "Switch on" });
  flip.onclick = () => act(flip, async () => { await call("PATCH", "keys/" + k.id, { active: !k.active }); await load(); });
  const fill = el("i"); fill.style.width = Math.min(100, 100 * k.models_used / k.models_limit) + "%";
  return el("div", { className: "key" + (k.active ? "" : " off") },
    el("div", {},
      el("div", { className: "name", textContent: k.name + (k.active ? "" : " (off)") }),
      el("div", { className: "bar" }, fill),
      el("div", { className: "use", textContent: num(k.models_used) + " of " + num(k.models_limit) + " models, " + num(k.searches_used) + (k.searches_used === 1 ? " search" : " searches") + " this month" }),
      el("div", { className: "soft", textContent: "Ends in " + k.key_ends_with + ". Made " + day(k.created) + ". " + (k.last_used ? "Last used " + day(k.last_used) + "." : "Not used yet.") })),
    el("div", { className: "acts" }, limit, save, flip));
}
async function load() {
  const data = await call("GET", "keys");
  sessionStorage.setItem("admin", admin);
  $("#signin").hidden = true; $("#app").hidden = false; $("#admin").value = "";
  $("#settings").limit.value = data.default_monthly_limit;
  $("#create").limit.placeholder = data.default_monthly_limit;
  $("#rule").textContent = "For every key without its own limit. A key also gets " + data.searches_per_model + " searches for each model in its limit. Counts start again on the 1st of each month.";
  $("#count").textContent = data.keys.length ? data.keys.length + (data.keys.length === 1 ? " key" : " keys") : "No keys yet";
  $("#keys").replaceChildren(...data.keys.map(row));
}
$("#signin form").onsubmit = (e) => { e.preventDefault(); admin = $("#admin").value.trim(); act(e.submitter, load); };
$("#create").onsubmit = (e) => {
  e.preventDefault();
  const f = e.target;
  act(e.submitter, async () => {
    const made = await call("POST", "keys", { name: f.name.value, monthly_limit: f.limit.value ? Number(f.limit.value) : null });
    $("#made code").textContent = made.key; $("#made").hidden = false; $("#made button").textContent = "Copy";
    f.reset(); await load();
  });
};
$("#settings").onsubmit = (e) => { e.preventDefault(); act(e.submitter, async () => { await call("PATCH", "settings", { default_monthly_limit: Number(e.target.limit.value) }); await load(); }); };
$("#made button").onclick = async (e) => { await navigator.clipboard.writeText($("#made code").textContent); e.target.textContent = "Copied"; };
$("#signout").onclick = signOut;
if (admin) act(null, load);
</script>
</body>
</html>`;
