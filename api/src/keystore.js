// The one Durable Object that holds keys and usage, in its own small SQLite database.

import { DurableObject } from "cloudflare:workers";
import { Ledger } from "./ledger.js";

const METHODS = ["use", "refund", "linkSecret", "list", "create", "change", "remove", "setDefaultLimit"];

export class KeyStore extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.ledger = new Ledger(ctx.storage.sql);
  }
}
for (const m of METHODS) KeyStore.prototype[m] = function (...args) { return this.ledger[m](...args); };
