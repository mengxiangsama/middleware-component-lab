import assert from 'node:assert/strict';
import { once } from 'node:events';
import { createServer } from 'node:http';

export async function withServer(catalog, run) {
  const server = createServer((req, res) => {
    const { searchParams } = new URL(req.url, 'http://127.0.0.1');
    const [status, body] = catalog.page(searchParams);
    res.writeHead(status, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' });
    res.end(JSON.stringify(body));
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');

  async function read(cursor = {}, expected = 200) {
    const url = new URL('http://127.0.0.1:' + server.address().port + '/skus');
    url.search = new URLSearchParams(cursor).toString();
    const response = await fetch(url, { signal: AbortSignal.timeout(2000) });
    assert.equal(response.status, expected);
    return response.json();
  }

  try {
    await run(read);
  } finally {
    const closed = once(server, 'close');
    server.close();
    server.closeAllConnections();
    await closed;
  }
}
