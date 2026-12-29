import { verifyPool } from './verify_pool.mjs';
import assert from 'node:assert/strict';
import { Resolver } from 'node:dns/promises';

class PositiveCache {
  #entries = new Map();
  #pending = new Map();

  constructor(makeResolver, now) {
    this.makeResolver = makeResolver;
    this.now = now; // elapsed milliseconds; use a monotonic clock in production.
  }

  async addresses(hostname) {
    const started = this.now();
    const saved = this.#entries.get(hostname);
    if (saved && started < saved.expiry) return [...saved.addresses];
    this.#entries.delete(hostname);
    let request = this.#pending.get(hostname);
    if (!request) {
      request = this.#resolve(hostname, started).finally(() => {
        this.#pending.delete(hostname);
      });
      this.#pending.set(hostname, request);
    }
    return [...await request];
  }

  async #resolve(hostname, started) {
    const answers = await this.makeResolver().resolve4(hostname, { ttl: true });
    const addresses = answers.map(({ address }) => address);
    const lifetime = Math.min(...answers.map(({ ttl }) => ttl)) * 1000;
    if (lifetime > 0 && this.now() < started + lifetime) {
      this.#entries.set(hostname, { addresses, expiry: started + lifetime });
    }
    return addresses;
  }
}

const port = Number(process.argv[2]);
assert.ok(Number.isInteger(port) && port > 0 && port < 65536);
// Advancing the application clock does not advance a resolver's own cache.
function makeResolver() {
  const dns = new Resolver({ timeout: 1000, tries: 1 });
  dns.setServers([`127.0.0.1:${port}`]);
  return dns;
}
let elapsed = 0;
const cache = new PositiveCache(makeResolver, () => elapsed);
const stock = 'stock.lab.invalid';
const burst = (host) => Array.from({ length: 8 }, () => cache.addresses(host));
const [initial, ...peers] = await Promise.all(burst(stock));
initial.sort();
for (const peer of peers) {
  assert.deepEqual(peer.sort(), initial);
  assert.notEqual(peer, initial);
}
assert.deepEqual(initial, ['192.0.2.10', '192.0.2.11']);
elapsed = 9999;
assert.deepEqual((await cache.addresses(stock)).sort(), initial);
elapsed = 10000;
const rotated = await Promise.all(burst(stock));
for (const result of rotated) assert.deepEqual(result, ['192.0.2.20']);
assert.deepEqual(await cache.addresses(stock), ['192.0.2.21']);
const [, failed] = await Promise.all([
  assert.rejects(cache.addresses('missing.lab.invalid'), { code: 'ENOTFOUND' }),
  Promise.allSettled(burst('retry.lab.invalid')),
]);
for (const outcome of failed) {
  assert.equal(outcome.status, 'rejected');
  assert.equal(outcome.reason.code, 'ESERVFAIL');
}
assert.deepEqual(await cache.addresses('retry.lab.invalid'), ['192.0.2.30']);
console.log('shortest A TTL expires the set; zero TTL not cached; SERVFAIL recovered separately from NXDOMAIN');
console.log('burst=8 cold=shared expiry=shared zero=refetched SERVFAIL=8 recovered=1');

const live = new PositiveCache(makeResolver, () => performance.now());
const host = 'live.lab.invalid';
const initialLive = await live.addresses(host);
assert.deepEqual(initialLive, ['192.0.2.40']);
await verifyPool(initialLive[0], async () => {
  await new Promise(resolve => setTimeout(resolve, 1150));
  const updated = await Promise.all(Array.from({ length: 8 }, () => live.addresses(host)));
  for (const result of updated) assert.deepEqual(result, ['192.0.2.41']);
  console.log('real TTL=1s next burst=8 address=192.0.2.41');
  return updated[0][0];
}, () => live.addresses('multi.lab.invalid'));
