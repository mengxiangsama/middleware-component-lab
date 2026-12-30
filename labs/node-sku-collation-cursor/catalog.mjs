import { randomUUID } from 'node:crypto';

export const collator = new Intl.Collator('zh-CN', { numeric: true });
export const order = (a, b) => collator.compare(a, b) || (a < b ? -1 : a === b ? 0 : 1);

export function sortedIds(ids) {
  if (!Array.isArray(ids)) throw new TypeError('expected an array of SKU IDs');
  const rows = [...ids];
  if (rows.some(id => typeof id !== 'string' || !/^SKU-[0-9]+$/.test(id))
      || new Set(rows).size !== rows.length) {
    throw new TypeError('invalid or duplicate SKU');
  }
  rows.sort(order);
  return rows;
}

// One warehouse, one fixed filter and one process. A cursor grants no access.
export class Catalog {
  #current;

  #previous;
  #keepPrevious;

  #windowNs;
  #expiresAt;

  constructor(ids, { keepPrevious = false, previousTtlMs } = {}) {
    if (previousTtlMs !== undefined) {
      if (!keepPrevious || !Number.isSafeInteger(previousTtlMs) || previousTtlMs <= 0) {
        throw new TypeError('previousTtlMs requires keepPrevious and a positive safe integer');
      }
      this.#windowNs = BigInt(previousTtlMs) * 1_000_000n;
    }
    if (typeof keepPrevious !== 'boolean') throw new TypeError('expected boolean keepPrevious');
    this.#keepPrevious = keepPrevious;
    this.publish(ids);
  }

  publish(ids) {
    const rows = sortedIds(ids);
    if (this.#current && rows.length === this.#current.rows.length
        && rows.every((id, i) => id === this.#current.rows[i])) return false;
    const positions = new Map(rows.map((id, i) => [id, i]));
    const next = { generation: randomUUID(), rows, positions };
    if (this.#keepPrevious && this.#current) {
      this.#previous = this.#current;
      if (this.#windowNs !== undefined) this.#expiresAt = process.hrtime.bigint() + this.#windowNs;
    }
    this.#current = next;
    return true;
  }

  page(params) {
    // Check before looking up the cursor. Reads never renew a retired generation.
    if (this.#expiresAt !== undefined && process.hrtime.bigint() >= this.#expiresAt) {
      this.#previous = undefined;
      this.#expiresAt = undefined;
    }
    const requested = params.get('generation');
    const snapshot = this.#previous && requested === this.#previous.generation
      ? this.#previous : this.#current;
    const { generation, rows, positions } = snapshot;
    let start = 0;
    if (params.size) {
      if (params.size !== 2 || !params.has('generation') || !params.has('after')) {
        return [400, { error: 'invalid cursor' }];
      }
      if (requested !== generation) return [409, { error: 'restart' }];
      const index = positions.get(params.get('after'));
      if (index === undefined) return [400, { error: 'unknown SKU' }];
      start = index + 1;
    }
    const items = rows.slice(start, start + 3);
    const next = start + items.length < rows.length ? { generation, after: items.at(-1) } : null;
    return [200, { items, next }];
  }
}
