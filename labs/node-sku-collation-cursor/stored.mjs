import { randomUUID } from 'node:crypto';
import { sortedIds } from './catalog.mjs';

function transaction(db, begin, run) {
  db.exec(begin);
  try {
    const result = run();
    db.exec('COMMIT');
    return result;
  } catch (error) {
    db.exec('ROLLBACK');
    throw error;
  }
}

// One file per authorized scope. A single publisher supplies complete snapshots.
export function publish(db, ids) {
  const rows = sortedIds(ids);
  return transaction(db, 'BEGIN IMMEDIATE', () => {
    db.exec(`
      CREATE TABLE IF NOT EXISTS catalog (singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                                         generation TEXT NOT NULL) STRICT;
      CREATE TABLE IF NOT EXISTS sku (pos INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE) STRICT;
    `);
    const old = db.prepare('SELECT generation FROM catalog').get();
    const previous = db.prepare('SELECT id FROM sku ORDER BY pos').all();
    if (old && previous.length === rows.length && previous.every((r, i) => r.id === rows[i])) {
      return false;
    }
    db.exec('DELETE FROM sku; DELETE FROM catalog');
    db.prepare('INSERT INTO catalog VALUES (1, ?)').run(randomUUID());
    const insert = db.prepare('INSERT INTO sku VALUES (?, ?)');
    rows.forEach((id, index) => insert.run(index + 1, id));
    return true;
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
