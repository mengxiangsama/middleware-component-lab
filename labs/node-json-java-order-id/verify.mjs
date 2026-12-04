import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

const expected = ['9007199254740992', '9007199254740993', '9223372036854775807'];
const integerId = /^[1-9][0-9]{0,18}$/;
const javaMax = 9223372036854775807n;
const producer = fileURLToPath(new URL('./Orders.java', import.meta.url));

function fromJava(version) {
  return execFileSync('java', [producer, version], { encoding: 'utf8', timeout: 12000 });
}

function requireOrderId(id) {
  if (typeof id !== 'string' || id !== id.trim() || !integerId.test(id) || BigInt(id) > javaMax) {
    throw new TypeError('orderId must be a positive signed-64-bit decimal string');
  }
  return id;
}

function legacyReviver(key, value, context) {
  if (key !== 'orderId') return value;
  if (typeof value !== 'number' || typeof context?.source !== 'string') {
    throw new TypeError('numeric orderId with raw source required');
  }
  return requireOrderId(context.source);
}

function indexOrders(orders) {
  return new Map(orders.map((row) => [row.orderId, row.quantity]));
}

test('Java numeric IDs collide as plain Number but source-preserving adapter retains them', () => {
  const legacyRaw = fromJava('old');
  const parsed = JSON.parse(legacyRaw);
  assert.equal(parsed[0].orderId, parsed[1].orderId);
  assert.equal(indexOrders(parsed).size, 2);
  assert.equal(indexOrders(parsed).get(parsed[0].orderId), 2);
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
