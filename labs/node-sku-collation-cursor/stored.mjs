import { randomUUID } from 'node:crypto';
import { sortedIds } from './catalog.mjs';

function transaction(db, begin, run) {
  db.exec(begin);
  try {
    const result = run();
    db.exec('COMMIT');
    return result;
  } catch (error) {
    if (db.isTransaction) db.exec('ROLLBACK');
    throw error;
  }
}

// One file per authorized scope. A single publisher supplies complete snapshots.
export function publish(db, ids) {
  return write(db, sortedIds(ids), null);
}

// Each source revision denotes a full snapshot, never a delta or arrival timestamp.
export function publishBatch(db, revision, ids) {
  if (!Number.isSafeInteger(revision) || revision < 1) throw new TypeError('invalid revision');
  return write(db, sortedIds(ids), revision);
}

function write(db, rows, revision) {
  return transaction(db, 'BEGIN IMMEDIATE', () => {
    db.exec(`
      CREATE TABLE IF NOT EXISTS catalog (singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                                         generation TEXT NOT NULL) STRICT;
      CREATE TABLE IF NOT EXISTS source_batch (singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                                              revision INTEGER NOT NULL) STRICT;
      CREATE TABLE IF NOT EXISTS sku (pos INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE) STRICT;
    `);
    const old = db.prepare('SELECT generation FROM catalog').get();
    const last = db.prepare('SELECT revision FROM source_batch').get();
    if (old && Boolean(last) !== (revision !== null)) throw new Error('publication mode mismatch');
    if (last && revision < last.revision) return 'stale';
    const previous = db.prepare('SELECT id FROM sku ORDER BY pos').all();
    const same = old && previous.length === rows.length && previous.every((r, i) => r.id === rows[i]);
    if (last && revision === last.revision) return same ? 'replay' : 'conflict';
    if (revision !== null) {
      db.prepare('INSERT INTO source_batch VALUES (1, ?) ON CONFLICT(singleton) DO UPDATE SET revision=excluded.revision')
        .run(revision);
    }
    // A new source batch with identical content advances the fence, not the page generation.
    if (same) return revision === null ? false : 'advanced';
    db.exec('DELETE FROM sku; DELETE FROM catalog');
    db.prepare('INSERT INTO catalog VALUES (1, ?)').run(randomUUID());
    const insert = db.prepare('INSERT INTO sku VALUES (?, ?)');
    rows.forEach((id, index) => insert.run(index + 1, id));
    return revision === null ? true : 'published';
  });
}

export function page(db, params) {
  if (params.size && (params.size !== 2 || !params.has('generation') || !params.has('after'))) {
    return [400, { error: 'invalid cursor' }];
  }
  // Keep generation, cursor lookup and page in the same read transaction.
  return transaction(db, 'BEGIN', () => {
    const { generation } = db.prepare('SELECT generation FROM catalog').get();
    let pos = 0;
    if (params.size) {
      if (params.get('generation') !== generation) return [409, { error: 'restart' }];
      const row = db.prepare('SELECT pos FROM sku WHERE id=?').get(params.get('after'));
      if (!row) return [400, { error: 'unknown SKU' }];
      pos = row.pos;
    }
    const rows = db.prepare('SELECT id FROM sku WHERE pos>? ORDER BY pos LIMIT 4').all(pos);
    const items = rows.slice(0, 3).map(row => row.id);
    const next = rows.length > 3 ? { generation, after: items.at(-1) } : null;
    return [200, { items, next }];
  });
}
