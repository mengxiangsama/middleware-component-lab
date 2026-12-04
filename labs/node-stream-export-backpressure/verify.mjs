import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { once } from 'node:events';
import { Readable, Writable } from 'node:stream';
import { finished, pipeline } from 'node:stream/promises';
import { setImmediate } from 'node:timers/promises';
import { test } from 'node:test';

const records = 256;
const chunkSize = 64;
const highWaterMark = 256;
const chunkAt = (index) => Buffer.alloc(chunkSize, index);
const expected = createHash('sha256')
  .update(Buffer.concat(Array.from({ length: records }, (_, i) => chunkAt(i))))
  .digest('hex');

class ReportSource extends Readable {
  produced = 0;
  constructor() { super({ highWaterMark }); }

  _read() {
    while (this.produced < records) {
      if (!this.push(chunkAt(this.produced++))) return;
    }
    this.push(null);
  }
}

function gatedWriter() {
  let release;
  let started;
  const gate = new Promise((resolve) => { release = resolve; });
  const firstWrite = new Promise((resolve) => { started = resolve; });
  const digest = createHash('sha256');
  let first = true;
  const stream = new Writable({
    highWaterMark,
    write(data, _, done) {
      digest.update(data);
      if (first) {
        first = false;
        started();
        gate.then(() => done(), done);
      } else {
        done();
      }
    },
  });
  return { stream, firstWrite, release, fingerprint: () => digest.digest('hex') };
}

test('naive writer queues the whole export; pipeline pauses until the sink can write',
     { timeout: 5000 }, async () => {
  const naive = gatedWriter();
  const naiveDone = finished(naive.stream);
  let queued;
  try {
    for (let i = 0; i < records; i++) naive.stream.write(chunkAt(i));
    naive.stream.end();
    await naive.firstWrite;
    queued = naive.stream.writableLength;
    assert.equal(queued, records * chunkSize);
  } finally {
    naive.release();
    await naiveDone;
  }
  assert.equal(naive.fingerprint(), expected);

  const source = new ReportSource();
  const good = gatedWriter();
  const startedPause = once(source, 'pause');
  const run = pipeline(source, good.stream);
  try {
    await Promise.all([good.firstWrite, startedPause]);
    await setImmediate();
    assert.equal(good.stream.writableLength, highWaterMark);
    assert.ok(source.produced < records, source.produced);
    console.log(`blocked sink: naive=${queued} bytes; pipeline=${good.stream.writableLength} bytes, source produced ${source.produced}/${records}`);
  } finally {
    good.release();
    await run;
  }
  assert.equal(good.fingerprint(), expected);
});

test('pipeline rejects a failed sink and destroys the source', { timeout: 5000 }, async () => {
  const source = new ReportSource();
  const sink = new Writable({
    write(_chunk, _encoding, callback) {
      callback(new Error('report target unavailable'));
    },
  });
  await assert.rejects(pipeline(source, sink), /report target unavailable/);
  assert.equal(source.destroyed, true);
});
