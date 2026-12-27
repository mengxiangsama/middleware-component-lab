import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

import { legacyReviver, mergePage, requireOrderId } from './orders.mjs';
const expected = ['9007199254740992', '9007199254740993', '9223372036854775807'];
const producer = fileURLToPath(new URL('./Orders.java', import.meta.url));

function fromJava(version) {
  return execFileSync('java', [producer, version], { encoding: 'utf8', timeout: 12000 });
}

function indexOrders(orders) {
  return mergePage(new Map(), orders);
}

test('Java numeric IDs collide as plain Number but source-preserving adapter retains them', () => {
  const legacyRaw = fromJava('old');
  const parsed = JSON.parse(legacyRaw);
  assert.equal(parsed[0].orderId, parsed[1].orderId);
  const lossy = new Map(parsed.map((row) => [row.orderId, row.quantity]));
  assert.equal(lossy.size, 2);
  assert.equal(lossy.get(parsed[0].orderId), 2);
  const restored = JSON.parse(legacyRaw, legacyReviver);
  assert.deepEqual(restored.map((row) => row.orderId), expected);
  assert.deepEqual([...indexOrders(restored)], expected.map((key, i) => [key, i + 1]));
  assert.throws(() => JSON.parse('{"orderId":1e2}', legacyReviver), TypeError);
  assert.throws(() => JSON.parse('{"orderId":9223372036854775808}', legacyReviver), TypeError);
});

test('string contract survives parse, map and JSON serialization unchanged', () => {
  const v2 = JSON.parse(fromJava('v2'));
  assert.deepEqual(v2.map(({ orderId }) => requireOrderId(orderId)), expected);
  assert.deepEqual([...indexOrders(v2)], expected.map((key, i) => [key, i + 1]));
  assert.deepEqual(JSON.parse(JSON.stringify(v2)), v2);
  assert.throws(() => requireOrderId('001'), TypeError);
  assert.throws(() => requireOrderId('1\n'), TypeError);
});

test('a duplicate order with a different quantity must not replace the first', () => {
  const rows = JSON.parse(fromJava('v2'));
  assert.throws(() => indexOrders([...rows, { ...rows[0], quantity: 9 }]), /conflicting quantity/);
});

test('page retry is idempotent and conflict leaves the previous page intact', () => {
  for (const version of ['old', 'v2']) {
    const rows = JSON.parse(fromJava(version), version === 'old' ? legacyReviver : undefined);
    const first = mergePage(new Map(), rows.slice(0, 2));
    assert.deepEqual(mergePage(first, rows.slice(0, 2)), first);
    for (const bad of [{ ...rows[1], quantity: 9 }, { ...rows[1], orderId: 42 },
                        { quantity: 2 }, { ...rows[1], quantity: 1.5 }]) {
      assert.throws(() => mergePage(first, [rows[2], bad]));
      assert.deepEqual([...first], [[expected[0], 1], [expected[1], 2]]);
    }
    const fixed = mergePage(first, [rows[1], rows[2]]);
    assert.deepEqual([...fixed], expected.map((key, i) => [key, i + 1]));
  }
});
