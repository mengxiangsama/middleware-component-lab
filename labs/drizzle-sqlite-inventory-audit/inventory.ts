import { and, eq, gte, sql } from "drizzle-orm";
import type { BetterSQLite3Database } from "drizzle-orm/better-sqlite3";
import { integer, sqliteTable, text } from "drizzle-orm/sqlite-core";

export const inventory = sqliteTable("inventory", {
  sku: text("sku").notNull().primaryKey(),
  available: integer("available").notNull(),
  unitCostCents: integer("unit_cost_cents").notNull(),
});

export const audit = sqliteTable("inventory_audit", {
  eventId: text("event_id").notNull().primaryKey(),
  sku: text("sku").notNull().references(() => inventory.sku),
  quantity: integer("quantity").notNull(),
});

const stockFields = { sku: inventory.sku, available: inventory.available };

export type Reservation = typeof audit.$inferInsert;
export type StockView = Pick<typeof inventory.$inferSelect, keyof typeof stockFields>;

export class StockUnavailable extends Error {}

export function stockView(db: BetterSQLite3Database, sku: string) {
  return db.select(stockFields)
    .from(inventory)
    .where(eq(inventory.sku, sku))
    .get();
}

export function reserveStock(db: BetterSQLite3Database, reservation: Reservation): StockView {
  const { sku, quantity } = reservation;
  if (!Number.isSafeInteger(quantity) || quantity <= 0) {
    throw new RangeError("quantity must be a positive safe integer");
  }

  return db.transaction((tx) => {
    const updated = tx.update(inventory)
      .set({ available: sql`${inventory.available} - ${quantity}` })
      .where(and(eq(inventory.sku, sku), gte(inventory.available, quantity)))
      .returning(stockFields)
      .get();
    if (!updated) {
      throw new StockUnavailable(`Not enough available stock for ${sku}`);
    }

    tx.insert(audit).values(reservation).run();
    return updated;
  });
}
