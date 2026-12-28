import assert from 'node:assert/strict';
import { withServer } from './loopback.mjs';
import { Catalog } from './catalog.mjs';

const a = ['SKU-2', 'SKU-10', 'SKU-000042', 'SKU-42', 'SKU-103', 'SKU-110', 'SKU-150'];
const b = ['SKU-2', 'SKU-3', 'SKU-10', 'SKU-103', 'SKU-110', 'SKU-150'];
const catalog = new Catalog(a, { keepPrevious: true });

await withServer(catalog, async read => {
  const first = await read();
  assert.equal(first.next.after, 'SKU-000042');
  assert.equal(catalog.publish(b), true);
  const fresh = await read();
  assert.notEqual(first.next.generation, fresh.next.generation);
  const [middle, lastB] = await Promise.all([read(first.next), read(fresh.next)]);
  assert.equal(middle.next.generation, first.next.generation);
  assert.deepEqual([...fresh.items, ...lastB.items], b);
  assert.equal(lastB.next, null);
  assert.equal(catalog.publish(b.toReversed()), false);
  assert.throws(() => catalog.publish([...b, b[0]]), TypeError);
  assert.deepEqual(await read(first.next), middle);
  await read({ ...first.next, after: 'SKU-3' }, 400);
  const lastA = await read(middle.next);
  assert.equal(lastA.next, null);
  assert.deepEqual([...first.items, ...middle.items, ...lastA.items], a);
  console.log('HTTP retained=7 current=6 replay=stable wrong_anchor=400');

  assert.equal(catalog.publish(a), true);
  assert.deepEqual(await read(middle.next, 409), { error: 'restart' });
  assert.deepEqual(await read(fresh.next), lastB);
  const restart = await read();
  assert.notEqual(restart.next.generation, first.next.generation);
  assert.deepEqual(restart.items, first.items);
  catalog.publish([]);
  assert.deepEqual(await read(), { items: [], next: null });
  await read(fresh.next, 409);
  assert.deepEqual((await read(restart.next)).items, middle.items);
  console.log('HTTP A->B->A evicted_A=409 retained_B=6 new_A=true empty=0 evicted_B=409');
});
