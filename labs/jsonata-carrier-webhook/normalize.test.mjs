import assert from 'node:assert/strict';
import test from 'node:test';

import { normalizeCarrierEvent } from './normalize.mjs';

const occurredAt = '2026-12-03T01:40:00.000Z';
const alpha = {
  trackingId: ' CN-701 ',
  eventCode: 'PU',
  eventTime: '2026-12-03T09:40:00+08:00',
};
const beta = {
  parcel: { reference: 'CN-701' },
  scan: { kind: 'collected', epochSeconds: Date.parse(occurredAt) / 1000 },
};

test('two payload formats produce the same picked-up event', async () => {
  const expected = { shipmentId: 'CN-701', status: 'PICKED_UP', occurredAt };
  assert.deepEqual(await normalizeCarrierEvent('alpha', alpha), expected);
  assert.deepEqual(await normalizeCarrierEvent('beta', beta), expected);
});

test('both delivered codes map to the same internal status', async () => {
  const alphaDelivered = { ...alpha, eventCode: 'DL' };
  const betaDelivered = { ...beta, scan: { ...beta.scan, kind: 'signed' } };
  const expected = { shipmentId: 'CN-701', status: 'DELIVERED', occurredAt };
  assert.deepEqual(await normalizeCarrierEvent('alpha', alphaDelivered), expected);
  assert.deepEqual(await normalizeCarrierEvent('beta', betaDelivered), expected);
});

test('unknown statuses and unregistered carriers are rejected', async () => {
  await assert.rejects(normalizeCarrierEvent('alpha', { ...alpha, eventCode: 'XX' }), {
    message: 'unmapped Alpha event code',
  });
  const unknownBeta = { ...beta, scan: { ...beta.scan, kind: 'delayed' } };
  await assert.rejects(normalizeCarrierEvent('beta', unknownBeta), {
    message: 'unmapped Beta event code',
  });
  await assert.rejects(normalizeCarrierEvent('other', beta), {
    message: 'unsupported carrier',
  });
});

test('missing identity and malformed times do not emit warehouse events', async () => {
  await assert.rejects(normalizeCarrierEvent('alpha', { ...alpha, trackingId: '' }), {
    message: 'Alpha tracking ID required',
  });
  await assert.rejects(normalizeCarrierEvent('alpha', { ...alpha, eventTime: 'unknown' }), {
    code: 'D3110',
  });
  const invalidBeta = { ...beta, scan: { ...beta.scan, epochSeconds: 'unknown' } };
  await assert.rejects(normalizeCarrierEvent('beta', invalidBeta), {
    message: 'Beta timestamp must be numeric',
  });
});
