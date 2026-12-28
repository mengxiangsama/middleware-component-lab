import assert from 'node:assert/strict';
import { setTimeout as wait } from 'node:timers/promises';
import { Catalog } from './catalog.mjs';
import { withServer } from './loopback.mjs';

const a = ['SKU-1', 'SKU-2', 'SKU-3', 'SKU-4'];
const b = ['SKU-1', 'SKU-2', 'SKU-3', 'SKU-5'];
const options = { keepPrevious: true, previousTtlMs: 2000 };
for (const previousTtlMs of [0, -1, 0.5, '2000', null, Infinity]) {
  assert.throws(() => new Catalog(a, { ...options, previousTtlMs }), TypeError);
}
assert.throws(() => new Catalog(a, { previousTtlMs: 2000 }), TypeError);

const catalog = new Catalog(a, options);
await withServer(catalog, async read => {
  const first = await read();
  catalog.publish(b);
  const start = process.hrtime.bigint();
  const current = await read();
  await wait(1100);
  assert.equal(catalog.publish(b.toReversed()), false);
  assert.throws(() => catalog.publish([...b, b[0]]), TypeError);
  assert.deepEqual((await read(first.next)).items, ['SKU-4']);
  assert.deepEqual((await read(current.next)).items, ['SKU-5']);
  await wait(1050);
  assert.ok(process.hrtime.bigint() - start >= 2_000_000_000n);
  assert.deepEqual(await read(first.next, 409), { error: 'restart' });
  assert.deepEqual(await read(), current);
  assert.deepEqual((await read(current.next)).items, ['SKU-5']);
  console.log('HTTP old=SKU-4 current=SKU-5 replay_no_extension=true expired=409 restart=current');

  catalog.publish(a);
  assert.deepEqual((await read(current.next)).items, ['SKU-5']);
  assert.deepEqual(await read(first.next, 409), { error: 'restart' });
  catalog.publish([]);
  await read(current.next, 409);
  assert.deepEqual(await read(), { items: [], next: null });
  console.log('HTTP fresh_window=true old_cursor_revived=false second_change=409');
});
