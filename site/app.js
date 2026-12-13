// Static search over the catalog built by scripts/build_site.py.
// Only the index shards for the typed words and the record chunks for visible results
// are downloaded, so the page stays fast however large the catalog grows.
"use strict";

const PAGE = 48;
const SOURCE_LABELS = { sketchfab: "Sketchfab", polyhaven: "Poly Haven", khronos: "Khronos", nasa: "NASA",
  gso: "Google Scanned Objects", gazebo: "Gazebo Fuel", opengameart: "OpenGameArt" };
const $ = (id) => document.getElementById(id);

let meta, flags;
const chunkCache = new Map();
const shardCache = new Map();
let current = { ids: [], shown: 0, token: 0 };

const json = (url) => fetch(url).then((r) => {
  if (!r.ok) throw new Error(`${url}: ${r.status}`);
  return r.json();
});

function words(text) {
  return (text.toLowerCase().match(/[a-z0-9]+/g) || []).filter((w) => w.length > 1 || /\d/.test(w));
}

function shard(key) {
  if (!meta.shards.includes(key)) return Promise.resolve({});
  if (!shardCache.has(key)) shardCache.set(key, json(`data/t/${key}.json`).catch(() => ({})));
  return shardCache.get(key);
}

function chunk(n) {
  if (!chunkCache.has(n)) chunkCache.set(n, json(`data/r/${n}.json`));
  return chunkCache.get(n);
}

function undelta(list) {
  let prev = 0;
  return list.map((d) => (prev += d));
}

// Map of id -> 1 if the word is in the model's name, 0 if only in its tags.
async function idsForWord(word, prefix) {
  const n = meta.shard_len || 2;
  const table = await shard(word.length >= n ? word.slice(0, n) : word.padEnd(n, "_"));
  const hits = new Map();
  let keys = table[word] ? [word] : [];
  if (prefix && word.length >= 2) {
    keys = Object.keys(table).filter((k) => k.startsWith(word)).sort((a, b) => a.length - b.length).slice(0, 40);
  }
  for (const k of keys) {
    const [nameIds, tagIds] = table[k];
    for (const id of undelta(nameIds)) hits.set(id, 1);
    for (const id of undelta(tagIds)) if (!hits.has(id)) hits.set(id, 0);
  }
  return hits;
}

function passes(id, f) {
  const bits = flags.charCodeAt(id) - 48;
  if (f.source >= 0 && (bits & 7) !== f.source) return false;
  if (f.commercial && !(bits & 8)) return false;
  if (f.modifiable && !(bits & 16)) return false;
  if (f.animated && !(bits & 32)) return false;
  return true;
}

function readFilters() {
  return {
    source: $("source").value === "" ? -1 : meta.sources.indexOf($("source").value),
    commercial: $("commercial").checked,
    modifiable: $("modifiable").checked,
    animated: $("animated").checked,
  };
}

async function runSearch() {
  const token = ++current.token;
  const raw = $("q").value;
  const q = words(raw);
  const f = readFilters();
  saveState(raw, f);
  let ids;
  let note = "";
  if (!q.length) {
    ids = [];
    for (let i = 0; i < meta.total && ids.length < 5000; i++) if (passes(i, f)) ids.push(i);
    note = "Most popular models";
  } else {
    const lastIsPrefix = !/\s$/.test(raw);
    const maps = await Promise.all(q.map((w, i) => idsForWord(w, lastIsPrefix && i === q.length - 1)));
    if (token !== current.token) return;
    const score = new Map();
    const [first, ...rest] = maps.slice().sort((a, b) => a.size - b.size);
    for (const [id, inName] of first) {
      let s = inName;
      let all = true;
      for (const m of rest) {
        if (!m.has(id)) { all = false; break; }
        s += m.get(id);
      }
      if (all && passes(id, f)) score.set(id, s);
    }
    if (!score.size && maps.length > 1) {  // nothing has every word: fall back to any word
      for (const m of maps) for (const [id, inName] of m) {
        if (passes(id, f)) score.set(id, (score.get(id) || 0) + inName + 0.5);
      }
      note = "No model matches every word; showing models matching any of them";
    }
    ids = [...score.keys()].sort((a, b) => score.get(b) - score.get(a) || a - b);
  }
  current = { ids, shown: 0, token };
  $("results").replaceChildren();
  const n = ids.length;
  $("summary").textContent = q.length
    ? `${n >= 5000 ? "5,000+" : n.toLocaleString()} result${n === 1 ? "" : "s"} for “${raw.trim()}”${note ? `. ${note}.` : ""}`
    : `${note}${n ? "" : ": none match these filters"}.`;
  await showMore();
}

async function showMore() {
  const { ids, shown, token } = current;
  const page = ids.slice(shown, shown + PAGE);
  const needed = [...new Set(page.map((id) => Math.floor(id / meta.chunk)))];
  const chunks = new Map(await Promise.all(needed.map(async (n) => [n, await chunk(n)])));
  if (token !== current.token) return;
  const frag = document.createDocumentFragment();
  for (const id of page) frag.append(card(chunks.get(Math.floor(id / meta.chunk))[id % meta.chunk]));
  $("results").append(frag);
  current.shown = shown + page.length;
  $("more").hidden = current.shown >= ids.length;
}

function licenseInfo(slug) {
  return meta.licenses[slug] || { label: slug, commercial: false, modifiable: false, attribution: true };
}

function card(rec) {
  const [name, source, uid, lic, author, likes, faces, thumb, url0, direct, format, glbBytes] = rec;
  const url = url0 || `https://sketchfab.com/3d-models/${uid}`;
  const li = $("card").content.firstElementChild.cloneNode(true);
  const thumbLink = li.querySelector(".thumb");
  thumbLink.href = url;
  const noPreview = () => {
    thumbLink.classList.add("empty");
    thumbLink.textContent = "No preview";
  };
  if (thumb) {
    const img = li.querySelector("img");
    img.onerror = noPreview;   // e.g. image host blocked where the page is embedded
    img.src = thumb;
  } else {
    noPreview();
  }
  const title = li.querySelector(".name a");
  title.href = url;
  title.textContent = name;
  li.querySelector(".by").textContent = `${author ? "by " + author + " · " : ""}${SOURCE_LABELS[source] || source}`;

  const L = licenseInfo(lic);
  const badges = li.querySelector(".badges");
  const badge = (text, cls, tip) => {
    const b = document.createElement("span");
    b.className = `badge ${cls || ""}`;
    b.textContent = text;
    if (tip) b.title = tip;
    badges.append(b);
  };
  badge(L.label, "", "License");
  badge(L.commercial ? "Commercial OK" : "Non-commercial", L.commercial ? "ok" : "warn");
  if (!L.modifiable) badge("No modifications", "no");
  if (L.attribution) badge("Credit required");

  const facts = [];
  if (likes) facts.push(`♥ ${likes.toLocaleString()}`);
  if (faces) facts.push(`${faces.toLocaleString()} faces`);
  if (glbBytes) facts.push(`${(glbBytes / 1e6).toFixed(glbBytes < 1e7 ? 1 : 0)} MB`);
  if (format) facts.push(format.toUpperCase());
  li.querySelector(".facts").textContent = facts.join(" · ");

  const actions = li.querySelector(".actions");
  const link = (text, href) => {
    const a = document.createElement("a");
    a.href = href;
    a.target = "_blank";
    a.rel = "noopener";
    a.textContent = text;
    actions.append(a);
  };
  link("View", url);
  // "~key" = a copy in our own bucket (see scripts/mirror_models.py)
  if (direct) link("Download", direct[0] === "~" ? `${meta.mirror}/${direct.slice(1)}` : direct);
  const copy = (text, value) => {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = text;
    b.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(value);
        b.textContent = "Copied";
      } catch {
        b.textContent = "Copy failed";
      }
      setTimeout(() => (b.textContent = text), 1500);
    });
    actions.append(b);
  };
  if (L.attribution) copy("Copy credit", `“${name}” by ${author || "unknown"} (${url}), licensed under ${L.label}${L.url ? " " + L.url : ""}`);
  copy("Copy ID", `${source}-${uid}`);
  return li;
}

function saveState(q, f) {
  const p = new URLSearchParams();
  if (q.trim()) p.set("q", q.trim());
  if ($("source").value) p.set("source", $("source").value);
  for (const k of ["commercial", "modifiable", "animated"]) if (f[k]) p.set(k, "1");
  const hash = p.toString();
  if (location.hash.slice(1) !== hash) history.replaceState(null, "", hash ? `#${hash}` : location.pathname);
}

function loadState() {
  const p = new URLSearchParams(location.hash.slice(1));
  $("q").value = p.get("q") || "";
  $("source").value = p.get("source") || "";
  for (const k of ["commercial", "modifiable", "animated"]) $(k).checked = p.get(k) === "1";
}

async function init() {
  [meta, flags] = await Promise.all([
    json("data/meta.json"),
    fetch("data/flags.txt").then((r) => r.text()),
  ]);
  const parts = Object.entries(meta.by_source).map(([s, n]) => `${SOURCE_LABELS[s] || s} ${n.toLocaleString()}`);
  $("stats").textContent = `${meta.total.toLocaleString()} free models · ${parts.join(" · ")}`;
  $("built").textContent = `Catalog built ${meta.built}.`;
  for (const s of meta.sources.filter((s) => meta.by_source[s])) {
    $("source").append(new Option(SOURCE_LABELS[s] || s, s));
  }
  loadState();
  let timer;
  $("q").addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(runSearch, 150);
  });
  $("search").addEventListener("submit", (e) => {
    e.preventDefault();
    runSearch();
  });
  for (const id of ["source", "commercial", "modifiable", "animated"]) $(id).addEventListener("change", runSearch);
  $("more").addEventListener("click", showMore);
  window.addEventListener("hashchange", () => {
    loadState();
    runSearch();
  });
  await runSearch();
}

init().catch((err) => {
  $("stats").textContent = "Could not load the catalog.";
  $("summary").textContent = String(err);
});
