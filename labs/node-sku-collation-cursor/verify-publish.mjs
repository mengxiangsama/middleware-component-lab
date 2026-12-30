import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { page, publish, publishBatch } from './stored.mjs';

const initial = ['SKU-1', 'SKU-2', 'SKU-3', 'SKU-4'];
const late = [...initial, 'SKU-5'];
const current = [...initial, 'SKU-6'];

if (process.argv[2] === 'late') {
  const db = new DatabaseSync(process.argv[3]);
  try {
    console.log(publishBatch(db, 11, late));
  } catch (error) {
    if (error.errcode !== 5) throw error;
    console.log('busy');
  } finally {
    db.close();
  }
} else {
  const folder = mkdtempSync(join(tmpdir(), 'sku-publish-'));
  const file = join(folder, 'stock.db');
  const db = new DatabaseSync(file);
  const delayed = () => execFileSync(process.execPath, [process.argv[1], 'late', file],
    { timeout: 5000, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }).trim();
  const read = cursor => page(db, new URLSearchParams(cursor));
  const revision = () => db.prepare('SELECT revision FROM source_batch').get().revision;
  try {
    assert.equal(publishBatch(db, 10, initial), 'published');
    const cursor = read()[1].next;
    // Pause inside the real publication after the fence changes but before commit.
    let outcome;
    db.function('race_writer', () => {
      outcome = delayed();
      return 1;
    });
    db.exec(`CREATE TEMP TRIGGER race BEFORE INSERT ON sku WHEN NEW.pos=1
             BEGIN SELECT race_writer(); END`);
    assert.equal(publishBatch(db, 12, current), 'published');
    db.exec('DROP TRIGGER race');
    assert.equal(outcome, 'busy');
    assert.equal(delayed(), 'stale');
    assert.equal(read(cursor)[0], 409);
    const now = read()[1].next;
    assert.equal(publishBatch(db, 12, current.toReversed()), 'replay');
    assert.equal(publishBatch(db, 12, late), 'conflict');
    assert.equal(publishBatch(db, 14, current), 'advanced');
    assert.equal(publishBatch(db, 13, late), 'stale');
    assert.equal(revision(), 14);
    assert.deepEqual(read(now), [200, { items: ['SKU-4', 'SKU-6'], next: null }]);
    assert.throws(() => publish(db, late), /mode mismatch/);
    assert.throws(() => publishBatch(db, 15.5, late), TypeError);
    db.exec(`CREATE TEMP TRIGGER stop_write BEFORE INSERT ON sku WHEN NEW.pos=2
             BEGIN SELECT RAISE(ABORT, 'interrupted'); END`);
    assert.throws(() => publishBatch(db, 15, initial), /interrupted/);
    assert.equal(revision(), 14);
    assert.deepEqual(read(now)[1].items, ['SKU-4', 'SKU-6']);
    db.exec('DROP TRIGGER stop_write');
    assert.equal(publishBatch(db, 15, initial), 'published');
    assert.equal(read(cursor)[0], 409);
    assert.equal(read(now)[0], 409);
    assert.equal(revision(), 15);
    assert.equal(publishBatch(db, 16, []), 'published');
    assert.equal(publishBatch(db, 15, initial), 'stale');
    assert.deepEqual(read(), [200, { items: [], next: null }]);
    console.log('11=busy 12=published retry11=stale 12=replay/conflict');
    console.log('14=advanced 13=stale tail=SKU-4,SKU-6 rollback=14 retry=15 empty=16');
  } finally {
    db.close();
    rmSync(folder, { recursive: true });
  }
}
