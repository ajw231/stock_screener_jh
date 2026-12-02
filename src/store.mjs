import { DatabaseSync } from 'node:sqlite';
import { mkdirSync } from 'node:fs';
import { dirname } from 'node:path';
export class Store {
  constructor(path) {
    if (path !== ':memory:') mkdirSync(dirname(path), { recursive: true });
    this.db = new DatabaseSync(path);
    this.db.exec(`PRAGMA journal_mode=WAL;
      CREATE TABLE IF NOT EXISTS bundles(mode TEXT NOT NULL,ticker TEXT NOT NULL,captured_at TEXT NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(mode,ticker));
      CREATE TABLE IF NOT EXISTS raw_responses(id INTEGER PRIMARY KEY,provider TEXT NOT NULL,ticker TEXT NOT NULL,captured_at TEXT NOT NULL,payload TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS forecast_vintages(id INTEGER PRIMARY KEY,ticker TEXT NOT NULL,captured_at TEXT NOT NULL,as_of TEXT,payload TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS valuations(mode TEXT NOT NULL,ticker TEXT NOT NULL,as_of TEXT NOT NULL,per REAL,pbr REAL,provider TEXT,source_kind TEXT,PRIMARY KEY(mode,ticker,as_of));`);
  }
  saveBundle(mode, bundle) {
    this.db.prepare('INSERT OR REPLACE INTO bundles VALUES(?,?,?,?)').run(mode,bundle.company.ticker,bundle.capturedAt,JSON.stringify(bundle));
  }
  bundle(mode, ticker) { const row=this.db.prepare('SELECT payload FROM bundles WHERE mode=? AND ticker=?').get(mode,ticker); return row ? JSON.parse(row.payload) : null; }
  raw(provider,ticker,payload) { this.db.prepare('INSERT INTO raw_responses(provider,ticker,captured_at,payload) VALUES(?,?,?,?)').run(provider,ticker,new Date().toISOString(),JSON.stringify(payload)); }
  forecast(ticker,snapshot) { this.db.prepare('INSERT INTO forecast_vintages(ticker,captured_at,as_of,payload) VALUES(?,?,?,?)').run(ticker,new Date().toISOString(),snapshot.asOf ?? null,JSON.stringify(snapshot)); }
  valuation(mode,ticker,row) {
    if (row.status !== 'ok' || !row.asOf || (row.per === null && row.pbr === null)) return;
    this.db.prepare('INSERT OR REPLACE INTO valuations VALUES(?,?,?,?,?,?,?)').run(mode,ticker,row.asOf,row.per,row.pbr,row.provider ?? null,row.sourceKind ?? null);
  }
  history(mode,ticker) { return this.db.prepare('SELECT as_of AS asOf, per, pbr, provider, source_kind AS sourceKind FROM valuations WHERE mode=? AND ticker=? ORDER BY as_of').all(mode,ticker); }
  close() { this.db.close(); }
}
