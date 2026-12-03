import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";

import Database from "better-sqlite3";
import { drizzle } from "drizzle-orm/better-sqlite3";

import { audit, inventory, reserveStock, StockUnavailable, stockView } from "./inventory.ts";
import type { StockView } from "./inventory.ts";

test("commits stock and audit together, rolling back a duplicate audit ID", (t) => {
  const directory = mkdtempSync(join(tmpdir(), "drizzle-inventory-"));
  const file = join(directory, "warehouse.sqlite");
  let connection: Database.Database | undefined;
  t.after(() => {
    connection?.close();
    rmSync(directory, { recursive: true, force: true });
  });

  connection = new Database(file);
  connection.pragma("foreign_keys = ON");
  connection.exec(`
    CREATE TABLE inventory (
      sku TEXT NOT NULL PRIMARY KEY,
      available INTEGER NOT NULL CHECK (available >= 0),
      unit_cost_cents INTEGER NOT NULL
    );
    CREATE TABLE inventory_audit (
      event_id TEXT NOT NULL PRIMARY KEY,
      sku TEXT NOT NULL REFERENCES inventory(sku),
      quantity INTEGER NOT NULL CHECK (quantity > 0)
    );
  `);

  const db = drizzle(connection);
  const sku = "SKU-101";
  db.insert(inventory).values({ sku, available: 10, unitCostCents: 1599 }).run();

  const reservation = { eventId: "shipment-101", sku, quantity: 3 };
  const expectedStock: StockView = { sku, available: 7 };
  assert.deepEqual(reserveStock(db, reservation), expectedStock);

  assert.throws(
    () => reserveStock(db, reservation),
    { code: "SQLITE_CONSTRAINT_PRIMARYKEY" },
  );
  assert.throws(
    () => reserveStock(db, { eventId: "shipment-102", sku, quantity: 8 }),
    StockUnavailable,
  );

  const reader = new Database(file, { readonly: true });
  try {
    const stored = drizzle(reader);
    assert.deepEqual(stockView(stored, sku), expectedStock);
    assert.deepEqual(stored.select().from(audit).all(), [reservation]);
    const version = reader.prepare("SELECT sqlite_version() AS version").pluck().get();
    t.diagnostic(`SQLite ${version}: available 10 -> 7, one audit row; duplicate and insufficient stock leave both unchanged`);
  } finally {
    reader.close();
  }
});
