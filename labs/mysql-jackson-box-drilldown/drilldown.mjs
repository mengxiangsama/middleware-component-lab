import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

// A JavaScript client reading the producer's actual bytes, without a reviver.
const rows = JSON.parse(readFileSync(0, "utf8"));
assert.equal(rows.length, 2);
const group = new Map();
for (const row of rows) {
  assert.equal(row.functionName, "箱子详情");
  assert(Number.isSafeInteger(row.visits) && Number.isSafeInteger(row.paidCents));
  group.set(row.functionName, (group.get(row.functionName) ?? 0) + row.paidCents);
}
assert.equal(group.size, 1); // Grouping by label is not deduplication by ID.
assert.equal(group.get("箱子详情"), 330);
const clicks = rows.map(row => ({ boxId: typeof row.boxId === "number" ? String(row.boxId) : row.boxId }));
if (typeof rows[0].boxId === "number") {
  assert.deepEqual(clicks, [{ boxId: "9007199254740992" }, { boxId: "9007199254740992" }]);
} else {
  assert(rows.every(row => typeof row.boxId === "string"));
  assert.deepEqual(clicks, [{ boxId: "9007199254740992" }, { boxId: "9007199254740993" }]);
}
process.stdout.write(JSON.stringify({ engine: process.version, clicks, distinctKeys: new Set(clicks.map(c => c.boxId)).size }));
