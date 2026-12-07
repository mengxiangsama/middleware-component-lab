import assert from 'node:assert/strict';
import { pbkdf2, pbkdf2Sync } from 'node:crypto';
import { once } from 'node:events';
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { setImmediate } from 'node:timers/promises';
import { isMainThread, parentPort, Worker } from 'node:worker_threads';

const iterations = 1_500_000;
const status = 'warehouse=0007,stock=2\n';
const draft = 'training-only';
const salt = 'local lab';

if (!isMainThread) {
  parentPort.postMessage('began');
  const out = pbkdf2Sync(draft, salt, iterations, 16, 'sha256');
  parentPort.postMessage(out.toString('hex'));
} else {
  assert.equal(process.env.UV_THREADPOOL_SIZE, '1', 'launch with UV_THREADPOOL_SIZE=1');
  const dir = await mkdtemp(join(tmpdir(), 'node-warehouse-pool-'));
  const file = join(dir, 'stock.txt');
  let worker;
  try {
    await writeFile(file, status);
    const shared = [];
    const derive = new Promise((resolve, reject) => {
      // Submit CPU-intensive work before readFile on the same libuv pool.
      pbkdf2(draft, salt, iterations, 16, 'sha256', (err, key) => {
        if (err) return reject(err);
        shared.push('cpu');
        resolve(key.toString('hex'));
      });
    });
    const ping = setImmediate().then(() => shared.push('event-loop'));
    const fileRead = readFile(file, 'utf8').then(value => {
      assert.equal(value, status);
      shared.push('file');
    });
    const [answer] = await Promise.all([derive, fileRead, ping]);
    assert.deepEqual(shared, ['event-loop', 'cpu', 'file'], shared);

    const independent = [];
    worker = new Worker(new URL(import.meta.url));
    // Keep listening before acknowledging startup, in case result is fast.
    let startup;
    const began = new Promise(resolve => { startup = resolve; });
    const result = new Promise((resolve, reject) => {
      worker.on('error', reject);
      worker.on('message', msg => {
        if (msg === 'began') {
          startup();
        } else {
          independent.push('cpu');
          resolve(msg);
        }
      });
    });
    const exited = once(worker, 'exit');
    await began;
    assert.equal(await readFile(file, 'utf8'), status);
    independent.push('file');
    assert.equal(await result, answer);
    assert.deepEqual(await exited, [0]);
    assert.deepEqual(independent, ['file', 'cpu'], independent);
    console.log('PASS: shared pool: loop -> CPU -> file; dedicated JS worker: file -> same CPU result');
  } finally {
    if (worker && worker.threadId !== -1) await worker.terminate();
    await rm(dir, { recursive: true, force: true });
  }
}
