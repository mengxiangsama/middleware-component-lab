import assert from "node:assert/strict";
import { setTimeout as delay } from "node:timers/promises";
import { PGlite } from "@electric-sql/pglite";
import { live } from "@electric-sql/pglite/live";

const SELECT_EAST = "SELECT id, status FROM shipments WHERE warehouse = $1 ORDER BY id";
const EAST = ["east"];
const PENDING = [{ id: "SHIP-101", status: "PENDING" }];
const PACKED = [{ id: "SHIP-101", status: "PACKED" }];

const database = await PGlite.create({ extensions: { live } });
let subscription;
try {
  await database.exec(`
    CREATE TABLE shipments (id text PRIMARY KEY, warehouse text NOT NULL, status text NOT NULL);
    INSERT INTO shipments VALUES ('SHIP-101', 'east', 'PENDING');
  `);
  const snapshots = [];
  const packed = Promise.withResolvers();
  subscription = await database.live.query(SELECT_EAST, EAST, ({ rows }) => {
    snapshots.push(rows);
    if (rows.some(({ status }) => status === "PACKED")) {
      packed.resolve(rows);
    }
  });
  assert.deepEqual(subscription.initialResults.rows, PENDING);
  assert.deepEqual(snapshots[0], PENDING);

  await assert.rejects(
    database.transaction(async (transaction) => {
      await transaction.query("UPDATE shipments SET status = 'CANCELLED' WHERE id = $1", ["SHIP-101"]);
      throw new Error("Rollback shipment fixture");
    }),
    /Rollback shipment fixture/,
  );
  assert.deepEqual((await database.query(SELECT_EAST, EAST)).rows, PENDING);
  assert.deepEqual(snapshots, [PENDING]);

  await database.transaction(async (transaction) => {
    await transaction.query("UPDATE shipments SET status = 'PACKED' WHERE id = $1", ["SHIP-101"]);
    await transaction.query("INSERT INTO shipments VALUES ($1, $2, $3)", ["SHIP-102", "west", "PENDING"]);
    assert.deepEqual(snapshots, [PENDING]);
  });
  const timeout = new AbortController();
  try {
    const committed = await Promise.race([packed.promise, delay(3000, null, { signal: timeout.signal })]);
    assert.deepEqual(committed, PACKED);
  } finally {
    timeout.abort();
  }
  assert.deepEqual(snapshots, [PENDING, PACKED]);
  assert.deepEqual((await database.query(SELECT_EAST, EAST)).rows, PACKED);
  console.log("East list started PENDING; a rolled-back cancellation did not update the subscription");
  console.log("One committed transaction emitted PACKED, with west shipment outside the query");
} finally {
  try {
    await subscription?.unsubscribe();
  } finally {
    await database.close();
  }
}
