import assert from 'node:assert/strict';
import { once } from 'node:events';
import { createServer } from 'node:http';
import { test } from 'node:test';
import { setImmediate } from 'node:timers/promises';
import { requestScope } from './carrier-context.mjs';

function brokenSharedScope() {
  let current;
  return {
    async run(id, action) {
      current = id;
      return action();
    },
    requestId: () => current,
  };
}

async function fixture(scope) {
  const firstWaiting = Promise.withResolvers();
  const finishFirst = Promise.withResolvers();
  const logs = [];
  const server = createServer((req, res) => {
    const operation = req.url.slice(1);
    void scope.run('internal-' + operation, async () => {
      logs.push([operation, 'start', scope.requestId()]);
      try {
        if (operation === 'east') {
          firstWaiting.resolve();
          await finishFirst.promise;
        }
        await setImmediate();
        if (operation === 'west') throw new Error('carrier unavailable');
        res.writeHead(200).end('accepted');
        logs.push([operation, 'success', scope.requestId()]);
      } catch {
        res.writeHead(503).end('retry later');
        logs.push([operation, 'failure', scope.requestId()]);
      }
    });
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  const url = 'http://127.0.0.1:' + server.address().port;
  try {
    const east = fetch(url + '/east', { signal: AbortSignal.timeout(3000) });
    void east.catch(() => {}); // The fixture still awaits and asserts east on the normal path.
    await Promise.race([firstWaiting.promise, east.then(() => { throw new Error('no overlap'); })]);
    const west = await fetch(url + '/west', { signal: AbortSignal.timeout(3000) });
    assert.equal(west.status, 503);
    assert.equal(await west.text(), 'retry later');
    finishFirst.resolve();
    const reply = await east;
    assert.equal(reply.status, 200);
    assert.equal(await reply.text(), 'accepted');
    return logs;
  } finally {
    finishFirst.resolve();
    const closed = once(server, 'close');
    server.close();
    server.closeAllConnections();
    await closed;
  }
}

test('overlapping callbacks keep their own request IDs and responses', async () => {
  const scope = requestScope();
  assert.deepEqual(await fixture(scope), [
    ['east', 'start', 'internal-east'],
    ['west', 'start', 'internal-west'],
    ['west', 'failure', 'internal-west'],
    ['east', 'success', 'internal-east'],
  ]);
  assert.equal(scope.requestId(), undefined);
});

test('control: global ID contaminates the resumed request', async () => {
  const logs = await fixture(brokenSharedScope());
  assert.deepEqual(logs.at(-1), ['east', 'success', 'internal-west']);
});
