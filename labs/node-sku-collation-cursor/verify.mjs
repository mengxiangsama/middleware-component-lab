import assert from "node:assert/strict";

const ids = ["SKU-103", "SKU-000042", "SKU-10", "SKU-42", "SKU-2"];
const locale = "zh-CN";
const collator = new Intl.Collator(locale, { numeric: true });
assert.equal(collator.resolvedOptions().numeric, true);
assert.equal(collator.compare("SKU-000042", "SKU-42"), 0);
assert.notEqual("SKU-000042", "SKU-42");

// Natural display order, then a raw ASCII ID as an unambiguous tie breaker.
const order = (a, b) => collator.compare(a, b) || (a < b ? -1 : a === b ? 0 : 1);
const sorted = ids.toSorted(order);
const page1 = sorted.slice(0, 3);
assert.deepEqual(page1, ["SKU-2", "SKU-10", "SKU-000042"]);

const cursor = page1.at(-1);
const oldPage2 = sorted.filter(id => collator.compare(id, cursor) > 0).slice(0, 3);
const page2 = sorted.filter(id => order(id, cursor) > 0).slice(0, 3);
assert.deepEqual(oldPage2, ["SKU-103"]);
assert.deepEqual(page2, ["SKU-42", "SKU-103"]);
assert.deepEqual([...page1, ...page2], sorted);
assert.equal(new Set([...page1, ...page2]).size, ids.length);
console.log(`node=${process.version} icu=${process.versions.icu} locale=${collator.resolvedOptions().locale}`);
console.log("visible_equal_but_ids_distinct=true page1=SKU-2,SKU-10,SKU-000042");
console.log("broken_page2=SKU-103 fixed_page2=SKU-42,SKU-103");
