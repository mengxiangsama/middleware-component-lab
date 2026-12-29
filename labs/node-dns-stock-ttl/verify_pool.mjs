import assert from 'node:assert/strict';
import { once } from 'node:events';
import { Agent, createServer, get } from 'node:http';
import { connect } from 'node:net';

// One logical origin. Keep the transport fixture entirely on loopback.
function poolFor(ports) {
  const agent = new Agent({ keepAlive: true });
  agent.createConnection = ({ selected }) => {
    assert.ok(ports.has(selected));
    return connect({ host: '127.0.0.1', port: ports.get(selected) });
  };
  return agent;
}

function read(agent, selected, path = '/stock', hostname = 'live.lab.invalid') {
  return new Promise((resolve, reject) => {
    const req = get({ hostname, agent, selected, path }, res => {
      let body = '';
      res.on('error', reject);
      res.on('data', chunk => { body += chunk; });
      res.on('end', () => resolve([body, req.reusedSocket]));
    });
    req.on('error', reject);
    req.setTimeout(3000, () => req.destroy(new Error('stock read timeout')));
  });
}

// One origin, serialized reads, interchangeable replicas, no queued requests.
function selectPool(current, addresses, ports) {
  if (!addresses.length) throw new Error('empty stock address set');
  if (current && addresses.includes(current.address)) return current;
  const next = { address: addresses[0], agent: poolFor(ports) };
  current?.agent.destroy(); // All reads on the old pool have finished.
  return next;
}

async function verifyMembership(ports, resolve) {
  let active;
  try {
    const old = '192.0.2.40';
    const next = '192.0.2.41';
    const steps = [
      [[old, next], old, 'old:0', false],
      [[next, old], old, 'old:0', true],
      [[next], next, 'new:7', false],
      [[old, next], next, 'new:7', true],
    ];
    for (const [expected, address, body, reuse] of steps) {
      const answers = await resolve();
      assert.deepEqual(answers, expected);
      const previous = active;
      active = selectPool(active, answers, ports);
      assert.equal(active.address, address);
      assert.equal(active === previous, reuse);
      assert.deepEqual(await read(active.agent, active.address, '/stock', 'multi.lab.invalid'),
        [body, reuse]);
    }
    assert.throws(() => selectPool(active, [], ports), /empty stock address set/);
    console.log('multi queries=4 selected=40,40,41,41 reused=false,true,false,true stock=0,0,7,7');
  } finally {
    active?.agent.destroy();
  }
}

export async function verifyPool(initial, refresh, resolveMulti) {
  const ports = new Map();
  const servers = [];
  const shared = poolFor(ports);
  const oldPool = poolFor(ports);
  const newPool = poolFor(ports);
  let release;
  const entered = Promise.withResolvers();
  try {
    for (const [address, body] of [['192.0.2.40', 'old:0'], ['192.0.2.41', 'new:7']]) {
      const server = createServer((req, res) => {
        if (req.url === '/slow') {
          release = () => res.end(body);
          entered.resolve();
        } else {
          res.end(body);
        }
      });
      server.keepAliveTimeout = 8000;
      server.listen(0, '127.0.0.1');
      await once(server, 'listening');
      servers.push(server);
      ports.set(address, server.address().port);
    }
    assert.deepEqual(await read(shared, initial), ['old:0', false]);
    let active = oldPool;
    let displayed;
    async function refreshPage(agent, address, path) {
      const result = await read(agent, address, path);
      if (active === agent) displayed = result[0];
      return result;
    }
    const slow = refreshPage(active, initial, '/slow');
    const finished = Promise.allSettled([slow]);
    await Promise.race([entered.promise, slow]);
    const next = await refresh();
    assert.notEqual(next, initial);
    // Same logical origin: a live idle socket bypasses createConnection.
    assert.deepEqual(await read(shared, next), ['old:0', true]);
    active = newPool;
    assert.deepEqual(await refreshPage(active, next), ['new:7', false]);
    assert.equal(displayed, 'new:7');
    assert.deepEqual(await read(newPool, next), ['new:7', true]);
    // No new work goes to the retired pool. Drain its one outstanding read.
    release();
    const [late] = await finished;
    assert.deepEqual(late, { status: 'fulfilled', value: ['old:0', false] });
    assert.equal(displayed, 'new:7');
    oldPool.destroy();
    assert.deepEqual(await read(newPool, next), ['new:7', true]);
    await verifyMembership(ports, resolveMulti);
    console.log('shared=old:0 reused=true rotated=new:7 late=old:0 displayed=new:7 after_drain=new:7');
  } finally {
    for (const agent of [shared, oldPool, newPool]) agent.destroy();
    await Promise.all(servers.map(server => new Promise(resolve => {
      server.close(resolve);
      server.closeAllConnections();
    })));
  }
}
