import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { once } from 'node:events';
import { test } from 'node:test';
import { Worker, threadId } from 'node:worker_threads';

const csv = Buffer.from('shipment,freight_cents\nS-101,120\nS-102,80\n');
const expectedDigest = createHash('sha256').update(csv).digest('hex');

async function checkReport(bytes, transfer, afterSend) {
  const worker = new Worker(new URL('./report-worker.mjs', import.meta.url));
  try {
    const reply = once(worker, 'message', { signal: AbortSignal.timeout(5000) });
    // Install the receiver before sending. Only an owned, standalone buffer is transferred.
    worker.postMessage({ bytes }, transfer ? [bytes.buffer] : []);
    afterSend();
    const [result] = await reply;
    assert.notEqual(result.threadId, threadId);
    return result;
  } finally {
    await worker.terminate();
  }
}

function assertReport(result) {
  assert.equal(result.ok, true);
  assert.deepEqual(result.shipments, [{ id: 'S-101', cents: 120 }, { id: 'S-102', cents: 80 }]);
  assert.equal(result.cents, 200);
  assert.equal(result.sha256, expectedDigest);
}

test('an owned buffer and its aliases detach, worker gets exact report', async () => {
  const owned = Uint8Array.from(csv);
  const alias = owned.subarray(0, 6);
  assert.equal(owned.byteLength, owned.buffer.byteLength);
  assertReport(await checkReport(owned, true, () => {
    assert.equal(owned.byteLength, 0);
    assert.equal(alias.byteLength, 0);
    assert.equal(csv.byteLength, 42);
  }));
});

test('omitting the transfer list clones data and leaves the sender readable', async () => {
  const owned = Uint8Array.from(csv);
  assertReport(await checkReport(owned, false, () => {
    assert.equal(owned.byteLength, csv.byteLength);
    owned.fill(0); // The worker's snapshot is independent of this change.
  }));
  assert.equal(owned[0], 0);
});

test('duplicate ID is rejected instead of publishing a misleading total', async () => {
  const bad = new TextEncoder().encode('shipment,freight_cents\nS-101,120\nS-101,80\n');
  const result = await checkReport(bad, true, () => assert.equal(bad.byteLength, 0));
  assert.equal(result.ok, false);
  assert.equal(result.reason, 'duplicate shipment id');
  assert.equal('cents' in result, false);
});
