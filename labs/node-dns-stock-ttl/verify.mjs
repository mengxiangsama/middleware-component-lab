import assert from 'node:assert/strict';
import { Resolver } from 'node:dns/promises';

class PositiveCache {
  #entries = new Map();

  constructor(resolver, now) {
    this.resolver = resolver;
    this.now = now; // elapsed milliseconds; use a monotonic clock in production.
  }

  async addresses(hostname) {
    const started = this.now();
    const saved = this.#entries.get(hostname);
    if (saved && started < saved.expiry) return [...saved.addresses];
    this.#entries.delete(hostname);
    const answers = await this.resolver.resolve4(hostname, { ttl: true });
    const addresses = answers.map(({ address }) => address);
    const lifetime = Math.min(...answers.map(({ ttl }) => ttl)) * 1000;
    if (lifetime > 0 && this.now() < started + lifetime) {
      this.#entries.set(hostname, { addresses, expiry: started + lifetime });
    }
    return [...addresses];
  }
}

const port = Number(process.argv[2]);
assert.ok(Number.isInteger(port) && port > 0 && port < 65536);
const dns = new Resolver({ timeout: 400, tries: 1 });
dns.setServers([`127.0.0.1:${port}`]);
let elapsed = 0;
const cache = new PositiveCache(dns, () => elapsed);
const stock = 'stock.lab.invalid';
const initial = (await cache.addresses(stock)).sort();
assert.deepEqual(initial, ['192.0.2.10', '192.0.2.11']);
elapsed = 9999;
assert.deepEqual((await cache.addresses(stock)).sort(), initial);
elapsed = 10000;
assert.deepEqual(await cache.addresses(stock), ['192.0.2.20']);
assert.deepEqual(await cache.addresses(stock), ['192.0.2.21']);
await assert.rejects(cache.addresses('missing.lab.invalid'), { code: 'ENOTFOUND' });
await assert.rejects(cache.addresses('retry.lab.invalid'), { code: 'ESERVFAIL' });
assert.deepEqual(await cache.addresses('retry.lab.invalid'), ['192.0.2.30']);
console.log('shortest A TTL expires the set; zero TTL not cached; SERVFAIL recovered separately from NXDOMAIN');
