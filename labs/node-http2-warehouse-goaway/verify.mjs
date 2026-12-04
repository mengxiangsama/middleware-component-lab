import assert from 'node:assert/strict';
import { once } from 'node:events';
import { connect, constants, createServer } from 'node:http2';
import { test } from 'node:test';

async function listener(onStream) {
  const server = createServer();
  const sessions = new Set();
  server.on('session', (session) => {
    sessions.add(session);
    session.once('close', () => sessions.delete(session));
  });
  server.on('stream', onStream);
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  return {
    url: `http://127.0.0.1:${server.address().port}`,
    close() {
      for (const session of sessions) session.destroy();
      return new Promise((resolve, reject) =>
        server.close((error) => error ? reject(error) : resolve()));
    },
  };
}

function consume(stream) {
  const chunks = [];
  stream.on('data', (data) => chunks.push(data));
  return once(stream, 'end').then(() => Buffer.concat(chunks).toString('utf8'));
}

test('GOAWAY drains an admitted shipment stream while new work goes to a new session',
     { timeout: 6000 }, async () => {
  let oldStream;
  let admitted = 0;
  const old = await listener((stream) => {
    admitted += 1;
    oldStream = stream;
    stream.respond({ ':status': 200 });
    stream.write('old:');
  });
  let latest;
  let first;
  let second;
  try {
    latest = await listener((stream) => {
      stream.respond({ ':status': 200 });
      stream.end('new:ready');
    });
    first = connect(old.url);
    let draining = false;
    first.once('goaway', () => { draining = true; });
    const opened = first.request({ ':path': '/pending' });
    const head = once(opened, 'data');
    const body = consume(opened);
    // Ensure cleanup-time rejections are observed even on a preceding assertion failure.
    body.catch(() => {});
    opened.end();
    assert.equal((await head)[0].toString('utf8'), 'old:');
    assert.equal(admitted, 1);

    const notification = once(first, 'goaway');
    oldStream.session.goaway(constants.NGHTTP2_NO_ERROR, oldStream.id);
    const [errorCode, lastStreamID] = await notification;
    assert.equal(errorCode, constants.NGHTTP2_NO_ERROR);
    assert.equal(lastStreamID, opened.id);
    assert.equal(opened.closed, false);
    assert.equal(draining, true);
    second = connect(latest.url);
    const selected = draining ? second : first;
    const current = selected.request({ ':path': '/new' });
    const currentBody = consume(current);
    current.end();
    assert.equal(await currentBody, 'new:ready');
    assert.equal(opened.closed, false);
    oldStream.end('finished');
    assert.equal(await body, 'old:finished');
    assert.equal(admitted, 1);
    console.log(`GOAWAY last stream=${lastStreamID}; new session ready before old body finished`);
  } finally {
    first?.destroy();
    second?.destroy();
    await latest?.close();
    await old.close();
  }
});
