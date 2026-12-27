const integerId = /^[1-9][0-9]{0,18}$/;
const javaMax = 9223372036854775807n;

export function requireOrderId(id) {
  if (typeof id !== 'string' || id !== id.trim() || !integerId.test(id) || BigInt(id) > javaMax) {
    throw new TypeError('orderId must be a positive signed-64-bit decimal string');
  }
  return id;
}

export function legacyReviver(key, value, context) {
  if (key !== 'orderId') return value;
  if (typeof value !== 'number' || typeof context?.source !== 'string') {
    throw new TypeError('numeric orderId with raw source required');
  }
  return requireOrderId(context.source);
}

// One fixed snapshot, one total quantity per order. Publish only on success.
export function mergePage(previous, rows) {
  if (!Array.isArray(rows)) throw new TypeError('expected an order page');
  const next = new Map(previous);
  for (const { orderId, quantity } of rows) {
    const id = requireOrderId(orderId);
    if (!Number.isSafeInteger(quantity) || quantity <= 0) {
      throw new TypeError('invalid shipment quantity');
    }
    if (next.has(id) && next.get(id) !== quantity) {
      throw new Error('conflicting quantity');
    }
    next.set(id, quantity);
  }
  return next;
}
