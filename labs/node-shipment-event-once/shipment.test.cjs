const assert = require('node:assert/strict');
const { EventEmitter, once } = require('node:events');
const { setImmediate: nextTurn } = require('node:timers/promises');
const { test } = require('node:test');

const manifest = { tracking: '000021', units: 7 };
const persist = (bus, counted, stored) => {
  process.nextTick(() => {
    bus.emit('counted', counted);
    bus.emit('stored', stored);
  });
};

function businessResult(counted, stored) {
  if (counted.tracking !== stored.tracking || counted.units !== stored.units) {
    throw new Error('shipment confirmation differs');
  }
  return { tracking: counted.tracking, publishedUnits: counted.units };
}

async function receiveBoth(bus, start, outerSignal = AbortSignal.timeout(1000)) {
  const wait = new AbortController();
  const opts = { signal: AbortSignal.any([wait.signal, outerSignal]) };
  // Both listeners exist before the same producer turn can emit either event.
  const both = Promise.all([once(bus, 'counted', opts), once(bus, 'stored', opts)]);
  try {
    // Capture synchronous submission errors as a third result, and also
    // attach the rejection handler to the listeners if start fails.
    const [[[counted], [stored]]] = await Promise.all([both, Promise.resolve().then(start)]);
    return businessResult(counted, stored);
  } finally {
    wait.abort();
  }
}

test('sequential awaits lose the second emission in the same turn', async () => {
  const bus = new EventEmitter();
  const controller = new AbortController();
  const opts = { signal: controller.signal };
  let published = false;
  const attempt = (async () => {
    const [counted] = await once(bus, 'counted', opts);
    const [stored] = await once(bus, 'stored', opts);
    published = true;
    return businessResult(counted, stored);
  })();
  const rejected = assert.rejects(attempt, { name: 'AbortError' });
  const tracked = [];
  process.nextTick(() => {
    tracked.push(bus.emit('counted', manifest), bus.emit('stored', manifest));
  });
  try {
    await nextTurn();
    assert.deepEqual(tracked, [true, false]);
    assert.equal(bus.listenerCount('stored'), 1);
    assert.equal(published, false);
  } finally {
    controller.abort();
    await rejected;
  }
  assert.deepEqual(bus.eventNames(), []);
});

test('registering both waits first publishes exactly seven units', async () => {
  const bus = new EventEmitter();
  assert.deepEqual(await receiveBoth(bus, () => persist(bus, manifest, manifest)),
                   { tracking: '000021', publishedUnits: 7 });
  assert.deepEqual(bus.eventNames(), []);
});

test('different counts are not published', async () => {
  const bus = new EventEmitter();
  await assert.rejects(receiveBoth(bus, () => persist(bus, manifest, { ...manifest, units: 4 })),
                       /shipment confirmation differs/);
  assert.deepEqual(bus.eventNames(), []);
});

test('storage failure and start failure both clear pending listeners', async () => {
  const bus = new EventEmitter();
  await assert.rejects(receiveBoth(bus, () => {
    process.nextTick(() => bus.emit('error', new Error('staging unavailable')));
  }), /staging unavailable/);
  assert.deepEqual(bus.eventNames(), []);
  await assert.rejects(receiveBoth(bus, () => { throw new Error('start failed'); }), /start failed/);
  assert.deepEqual(bus.eventNames(), []);
});

test('explicit cancellation does not publish and releases both listeners', async () => {
  const bus = new EventEmitter();
  const cancelled = new AbortController();
  await assert.rejects(receiveBoth(bus, () => cancelled.abort(), cancelled.signal), { name: 'AbortError' });
  assert.deepEqual(bus.eventNames(), []);
});
