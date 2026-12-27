import assert from "node:assert/strict";

import { createServer } from 'node:http';
import { once } from 'node:events';
import { Catalog, collator, order } from './catalog.mjs';

const ids = ["SKU-103", "SKU-000042", "SKU-10", "SKU-42", "SKU-2"];

assert.equal(collator.resolvedOptions().numeric, true);
assert.equal(collator.compare("SKU-000042", "SKU-42"), 0);
assert.notEqual("SKU-000042", "SKU-42");

// Natural display order, then a raw ASCII ID as an unambiguous tie breaker.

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

const catalog = new Catalog(ids);
const server = createServer((req, res) => {
  const { searchParams } = new URL(req.url, 'http://127.0.0.1');
  const [status, body] = catalog.page(searchParams);
  res.writeHead(status, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
  res.end(JSON.stringify(body));
});
server.listen(0, '127.0.0.1');
await once(server, 'listening');
try {
  async function read(params = {}, expected = 200) {
    const url = new URL('http://127.0.0.1:' + server.address().port + '/skus');
    url.search = new URLSearchParams(params).toString();
    const response = await fetch(url, { signal: AbortSignal.timeout(2000) });
    assert.equal(response.status, expected);
    return response.json();
  }

  const first = await read();
  assert.deepEqual(first.items, page1);
  assert.equal(first.next.after, 'SKU-000042');
  const second = await read(first.next);
  assert.deepEqual(second, { items: page2, next: null });
  assert.equal(catalog.publish(ids.toReversed()), false);
  assert.throws(() => catalog.publish({ ids }), TypeError);
  assert.throws(() => catalog.publish(['SKU-2', null]), TypeError);
  assert.throws(() => catalog.publish([...ids, ids[0]]), TypeError);
  assert.deepEqual(await read(first.next), second);
  await read({ ...first.next, after: 'SKU-00042' }, 400);
  await read({ after: first.next.after }, 400);

  const changed = [...ids, 'SKU-3'];
  assert.equal(catalog.publish(changed), true);
  // ID-only continuation would miss the insertion before the cursor.
  assert.deepEqual(changed.toSorted(order).filter(id => order(id, cursor) > 0), page2);
  assert.deepEqual(await read(first.next, 409), { error: 'restart' });
  const fresh = await read();
  const last = await read(fresh.next);
  assert.deepEqual([...fresh.items, ...last.items],
    ['SKU-2', 'SKU-3', 'SKU-10', 'SKU-000042', 'SKU-42', 'SKU-103']);
  assert.equal(last.next, null);
  catalog.publish(ids);
  await read(first.next, 409);
  catalog.publish([]);
  assert.deepEqual(await read(), { items: [], next: null });
  console.log('HTTP same=5 replay=stable invalid=400 changed=409 restart=6 rollback=409 empty=0');
} finally {
  const closed = once(server, 'close');
  server.close();
  server.closeAllConnections();
  await closed;
}
