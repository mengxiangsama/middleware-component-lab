import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { withServer } from './loopback.mjs';
import { page, publish } from './stored.mjs';

if (process.argv[2] === 'read') {
  const db = new DatabaseSync(process.argv[3], { readOnly: true });
  try {
    await withServer({ page: params => page(db, params) }, async read => {
      const result = await read(JSON.parse(process.argv[4]), Number(process.argv[5]));
      console.log(JSON.stringify(result));
    });
  } finally {
    db.close();
  }
} else {
  const folder = mkdtempSync(join(tmpdir(), 'sku-'));
  const file = join(folder, 'inventory.db');
  const db = new DatabaseSync(file);
  // Each HTTP endpoint runs in a fresh process and exits before the next starts.
  function read(cursor = {}, status = 200) {
    return JSON.parse(execFileSync(process.execPath, [
      process.argv[1], 'read', file, JSON.stringify(cursor), String(status),
    ], { timeout: 8000, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }));
  }
  try {
    const ids = ['SKU-42', 'SKU-10', 'SKU-000042', 'SKU-2', 'SKU-73'];
    assert.equal(publish(db, ids), true);
    const first = read();
    assert.deepEqual(first.items, ['SKU-2', 'SKU-10', 'SKU-000042']);
    assert.notDeepEqual(db.prepare('SELECT id FROM sku ORDER BY id LIMIT 3').all()
      .map(row => row.id), first.items);
    assert.equal(publish(db, ids.toReversed()), false);
    const second = read(first.next);
    assert.deepEqual(second, { items: ['SKU-42', 'SKU-73'], next: null });
    read({ after: 'SKU-2' }, 400);
    read({ ...first.next, after: 'SKU-404' }, 400);
    assert.throws(() => publish(db, [...ids, ids[0]]), TypeError);
    const more = [...ids, 'SKU-3'];
    db.exec(`CREATE TEMP TRIGGER fail_publish BEFORE INSERT ON sku WHEN NEW.pos=3
             BEGIN SELECT RAISE(ABORT, 'injected failure'); END`);
    assert.throws(() => publish(db, more), /injected failure/);
    assert.deepEqual(read(), first);
    assert.deepEqual(read(first.next), second);
    db.exec('DROP TRIGGER fail_publish');
    assert.equal(publish(db, more), true);
    read(first.next, 409);
    const fresh = read();
    assert.deepEqual(fresh.items, ['SKU-2', 'SKU-3', 'SKU-10']);
    assert.deepEqual(read(fresh.next), { items: ['SKU-000042', 'SKU-42', 'SKU-73'], next: null });
    publish(db, ids);
    read(first.next, 409);
    publish(db, []);
    assert.deepEqual(read(), { items: [], next: null });
    console.log('HTTP restart: SKU-2 SKU-10 SKU-000042 | SKU-42 SKU-73');
    console.log('rollback=old pages intact changed=409 restored=409 new=6 empty=0');
  } finally {
    db.close();
    rmSync(folder, { recursive: true });
  }
}
