// Search over the static index written by scripts/build_api_index.py.
// Ranking follows scripts/catalog.py: good name match, approved, name score, popularity.

const BIT = { commercial: 8, modifiable: 16, animated: 32, approved: 64, noai: 128, open: 256, glb: 512 };
const MIN_SCORE = 0.6; // same threshold as catalog.py: below this a result is a guess, not a match
const MAX_WORDS = 6;
const SMALL = new Set(["a", "an", "the", "of", "on", "in", "at", "with", "and", "for", "to"]);
export const MAX_RESULTS = 20;

export const normalize = (s) => String(s ?? "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();

export function bucket(text, buckets) {
  let h = 0x811c9dc5;
  for (const b of new TextEncoder().encode(text)) h = Math.imul(h ^ b, 0x01000193) >>> 0;
  return h % buckets;
}

// "chairs" should also find "chair", and the other way round.
function forms(w) {
  if (/^\d+$/.test(w) || w.length < 3) return [w];
  return w.endsWith("s") && !w.endsWith("ss") ? [w, w.slice(0, -1)] : [w, w + "s"];
}

let shared; // meta.json and rank.bin, kept for the life of the isolate

export class Catalog {
  constructor(assets) {
    this.assets = assets;
  }

  async file(path) {
    const res = await this.assets.fetch(new Request(`https://index/${path}`));
    if (!res.ok) throw new Error(`index file ${path}: ${res.status}`);
    return res;
  }

  async json(path) {
    return (await this.file(path)).json();
  }

  async base() {
    shared ??= Promise.all([this.json("meta.json"), this.file("rank.bin").then((r) => r.arrayBuffer())])
      .then(([meta, rank]) => ({ meta, rank: new DataView(rank) }))
      .catch((e) => { shared = undefined; throw e; });
    return shared;
  }

  async records(ordinals) {
    const { meta } = await this.base();
    const chunks = new Map();
    for (const n of ordinals) {
      const c = Math.floor(n / meta.chunk);
      if (!chunks.has(c)) chunks.set(c, this.json(`r/${c}.json`));
    }
    return Promise.all(ordinals.map(async (n) => (await chunks.get(Math.floor(n / meta.chunk)))[n % meta.chunk]));
  }

  /** A record by catalog id, Sketchfab uid or Sketchfab URL; null if it isn't in the catalog. */
  async get(ident) {
    const { meta } = await this.base();
    const uid = /(?:^|[^0-9a-f])([0-9a-f]{32})(?![0-9a-f])/.exec(ident)?.[1];
    for (const id of new Set([ident, ...(uid ? [`sketchfab-${uid}`] : [])])) {
      const table = await this.json(`i/${bucket(id, meta.buckets)}.json`);
      if (Object.hasOwn(table, id)) return (await this.records([table[id]]))[0];
    }
    return null;
  }

  /** Best matches first: [{ record, score, good }]. */
  async search(query, opts = {}) {
    const { meta, rank } = await this.base();
    const given = [...new Set(normalize(query).split(" "))].filter(Boolean);
    const useful = given.filter((w) => !SMALL.has(w));
    const words = (useful.length ? useful : given).slice(0, MAX_WORDS);
    if (!words.length) return [];

    const total = meta.total;
    const inName = new Uint8Array(total);
    const inAny = new Uint8Array(total);
    const seen = [];
    const postings = await Promise.all(words.map((w) => Promise.all(forms(w).map(async (f) => {
      const table = await this.json(`w/${bucket(f, meta.buckets)}.json`);
      return Object.hasOwn(table, f) ? table[f] : null;
    }))));
    postings.forEach((lists, wi) => {
      const mark = 1 << wi;
      for (const list of lists) {
        if (!list) continue;
        list.forEach((deltas, field) => {
          let n = 0;
          for (const d of deltas) {
            n += d;
            if (!inAny[n]) seen.push(n);
            inAny[n] |= mark;
            if (field === 0) inName[n] |= mark;
          }
        });
      }
    });

    const weight = postings.map((lists) => Math.log(total / (1 + lists.reduce((n, l) => n + (l ? l[0].length + l[1].length : 0), 0))));

    let need = 0;
    for (const [k, on] of [["commercial", opts.commercial], ["modifiable", opts.modifiable],
      ["animated", opts.animated], ["open", opts.open_only], ["glb", opts.glb_only]]) if (on) need |= BIT[k];
    const source = opts.source ? meta.sources.indexOf(opts.source) : -1;
    if (opts.source && source < 0) return [];

    const all = (1 << words.length) - 1;
    const tiers = [[], [], []];
    for (const n of seen) {
      const f = rank.getUint16(n * 8, true);
      if ((f & need) !== need) continue;
      if (f & BIT.noai && !opts.include_noai) continue;
      if (source >= 0 && (f & 7) !== source) continue;
      if (opts.max_faces) {
        const faces = rank.getUint8(n * 8 + 5) | (rank.getUint16(n * 8 + 6, true) << 8);
        if (faces > opts.max_faces) continue;
      }
      tiers[inName[n] === all ? 0 : inAny[n] === all ? 1 : 2].push(n);
    }

    // Names holding every word first; then every word in name or tags; then some of the words.
    const limit = Math.min(opts.limit ?? 10, MAX_RESULTS);
    const top = [];
    tiers.forEach((pool, tier) => {
      const want = limit - top.length;
      if (want > 0) top.push(...best(pool, want, (n) => this.rate(n, tier, words, inName[n], inAny[n], weight, rank)));
    });
    const recs = await this.records(top.map((t) => t.n));
    return top.map((t, i) => ({ record: recs[i], score: t.score, good: t.score >= MIN_SCORE }));
  }

  rate(n, tier, words, nameMask, anyMask, weight, rank) {
    const matched = bits(nameMask);
    const overlap = (size) => (size ? Math.min(1, matched / Math.max(words.length + size - matched, matched, 1)) : 0);
    const jaccard = Math.max(overlap(rank.getUint8(n * 8 + 2)), overlap(rank.getUint8(n * 8 + 3)));
    const score = words.length > 1 && matched === words.length ? 1 : Math.round(jaccard * 100) / 100;
    let key = (score >= MIN_SCORE ? 1e4 : 0) + (rank.getUint16(n * 8, true) & BIT.approved ? 1e3 : 0);
    // When only some words match, rare ones say more: "brass telescope" should find telescopes.
    if (tier === 2) words.forEach((_, i) => { key += (nameMask >> i) & 1 ? weight[i] : (anyMask >> i) & 1 ? weight[i] / 3 : 0; });
    // Same score: a name that is mostly the query beats a long name that contains it,
    // unless the longer one is far more popular (likes, log scale) or the only one ready as a .glb.
    key += score * 10 + jaccard + rank.getUint8(n * 8 + 4) / 400 + (rank.getUint16(n * 8, true) & BIT.glb ? 0.5 : 0);
    return { n, score, key };
  }
}

const byKey = (a, b) => b.key - a.key || a.n - b.n;

/** The `k` highest-rated of a possibly long list, without sorting all of it. */
function best(pool, k, rate) {
  let keep = [];
  let floor = -Infinity;
  for (const n of pool) {
    const r = rate(n);
    if (r.key < floor) continue;
    keep.push(r);
    if (keep.length >= 200) {
      keep = keep.sort(byKey).slice(0, k);
      if (keep.length === k) floor = keep[k - 1].key;
    }
  }
  return keep.sort(byKey).slice(0, k);
}

function bits(x) {
  let c = 0;
  for (; x; x &= x - 1) c++;
  return c;
}
