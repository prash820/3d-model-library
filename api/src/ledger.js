// Who has a key, and how much each key has used this month. Plain SQL logic, run inside
// the KeyStore Durable Object (keystore.js), one call at a time, so counts can't race.
//
// Keys are stored as SHA-256 hashes: they are long random strings, so a hash can't be reversed,
// and a key can't be shown again after it is made. Months are calendar months in UTC.

const SEARCHES_PER_MODEL = 20; // searches allowed for each model in a key's monthly limit
const FALLBACK_LIMIT = 100;

const ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789";
const random = (n) => {
  let out = "";
  while (out.length < n) for (const b of crypto.getRandomValues(new Uint8Array(n * 2))) {
    if (b < ALPHABET.length * 4 && out.length < n) out += ALPHABET[b % ALPHABET.length]; // no modulo bias
  }
  return out;
};
const hex = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
export const sha256 = async (text) => hex(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)));

const month = (now) => now.toISOString().slice(0, 7);
export const nextMonth = (now) => new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() + 1, 1)).toISOString();
const isLimit = (n) => Number.isInteger(n) && n >= 1 && n <= 1e9;

export class Ledger {
  /** @param sql  exec(query, ...values) -> { toArray() }, as Durable Objects provide */
  constructor(sql, now = () => new Date()) {
    this.sql = sql;
    this.now = now;
    this.rows("CREATE TABLE IF NOT EXISTS keys (id TEXT PRIMARY KEY, hash TEXT NOT NULL UNIQUE, hint TEXT NOT NULL, name TEXT NOT NULL, monthly_limit INTEGER, active INTEGER NOT NULL DEFAULT 1, created TEXT NOT NULL)");
    this.rows("CREATE TABLE IF NOT EXISTS usage (key_id TEXT NOT NULL, month TEXT NOT NULL, models INTEGER NOT NULL DEFAULT 0, searches INTEGER NOT NULL DEFAULT 0, last_used TEXT, PRIMARY KEY (key_id, month)) WITHOUT ROWID");
    this.rows("CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL)");
  }

  rows(query, ...values) {
    return this.sql.exec(query, ...values).toArray();
  }

  setting(name) {
    return this.rows("SELECT value FROM settings WHERE name = ?", name)[0]?.value;
  }

  set(name, value) {
    this.rows("INSERT INTO settings VALUES (?, ?) ON CONFLICT (name) DO UPDATE SET value = excluded.value", name, String(value));
  }

  get defaultLimit() {
    return Number(this.setting("default_monthly_limit")) || FALLBACK_LIMIT;
  }

  /** Signs the short-lived links to packed files. Made once, never leaves the server. */
  linkSecret() {
    if (!this.setting("link_secret")) this.set("link_secret", random(48));
    return this.setting("link_secret");
  }

  usage(key, m = month(this.now())) {
    const u = this.rows("SELECT models, searches, last_used FROM usage WHERE key_id = ? AND month = ?", key.id, m)[0] ?? { models: 0, searches: 0 };
    const limit = key.monthly_limit ?? this.defaultLimit;
    return { models_used: u.models, models_limit: limit, searches_used: u.searches, searches_limit: limit * SEARCHES_PER_MODEL, resets_at: nextMonth(this.now()) };
  }

  /**
   * Check a key and, with a kind ("models" or "searches"), count one use of it.
   * { ok: true, id, month, usage } or { ok: false, reason: "invalid" | "off" | "limit", usage? }
   */
  use(hash, kind) {
    const key = this.rows("SELECT * FROM keys WHERE hash = ?", hash)[0];
    if (!key) return { ok: false, reason: "invalid" };
    if (!key.active) return { ok: false, reason: "off" };
    const usage = this.usage(key);
    const m = month(this.now());
    if (kind === "models" || kind === "searches") {
      if (usage[`${kind}_used`] >= usage[`${kind}_limit`]) return { ok: false, reason: "limit", usage };
      this.rows(`INSERT INTO usage (key_id, month, ${kind}, last_used) VALUES (?, ?, 1, ?)
                 ON CONFLICT (key_id, month) DO UPDATE SET ${kind} = ${kind} + 1, last_used = excluded.last_used`, key.id, m, this.now().toISOString());
      usage[`${kind}_used`]++;
    }
    return { ok: true, id: key.id, month: m, usage };
  }

  /** Give back a use that delivered nothing. */
  refund(id, m, kind) {
    if (kind === "models" || kind === "searches") this.rows(`UPDATE usage SET ${kind} = max(0, ${kind} - 1) WHERE key_id = ? AND month = ?`, id, m);
  }

  describe(key) {
    const history = this.rows("SELECT month, models, searches, last_used FROM usage WHERE key_id = ? ORDER BY month DESC LIMIT 12", key.id);
    return {
      id: key.id, name: key.name, key_ends_with: key.hint, active: !!key.active, created: key.created,
      last_used: history[0]?.last_used ?? null, own_monthly_limit: key.monthly_limit, ...this.usage(key),
      history: history.map(({ month, models, searches }) => ({ month, models, searches })),
    };
  }

  list() {
    return { default_monthly_limit: this.defaultLimit, searches_per_model: SEARCHES_PER_MODEL, month: month(this.now()),
      keys: this.rows("SELECT * FROM keys ORDER BY created DESC, id").map((k) => this.describe(k)) };
  }

  /** The key itself is in this answer only. */
  async create({ name, monthly_limit = null } = {}) {
    name = typeof name === "string" ? name.trim() : "";
    if (!name || name.length > 80) return { error: "Give the key a name, up to 80 characters." };
    if (monthly_limit !== null && !isLimit(monthly_limit)) return { error: "monthly_limit must be a whole number above 0, or null for the default." };
    const key = `m3d_${random(32)}`;
    const id = random(10);
    this.rows("INSERT INTO keys VALUES (?, ?, ?, ?, ?, 1, ?)", id, await sha256(key), key.slice(-4), name, monthly_limit, this.now().toISOString());
    return { key, ...this.describe(this.find(id)) };
  }

  find(id) {
    return this.rows("SELECT * FROM keys WHERE id = ?", id)[0];
  }

  change(id, { name, active, monthly_limit } = {}) {
    const key = this.find(id);
    if (!key) return null;
    if (name !== undefined && (typeof name !== "string" || !name.trim() || name.trim().length > 80)) return { error: "name must be 1 to 80 characters." };
    if (active !== undefined && typeof active !== "boolean") return { error: "active must be true or false." };
    if (monthly_limit !== undefined && monthly_limit !== null && !isLimit(monthly_limit)) return { error: "monthly_limit must be a whole number above 0, or null for the default." };
    this.rows("UPDATE keys SET name = ?, active = ?, monthly_limit = ? WHERE id = ?",
      name === undefined ? key.name : name.trim(), active === undefined ? key.active : +active, monthly_limit === undefined ? key.monthly_limit : monthly_limit, id);
    return this.describe(this.find(id));
  }

  remove(id) {
    if (!this.find(id)) return false;
    this.rows("DELETE FROM usage WHERE key_id = ?", id);
    this.rows("DELETE FROM keys WHERE id = ?", id);
    return true;
  }

  setDefaultLimit(n) {
    if (!isLimit(n)) return { error: "default_monthly_limit must be a whole number above 0." };
    this.set("default_monthly_limit", n);
    return { default_monthly_limit: n };
  }
}
