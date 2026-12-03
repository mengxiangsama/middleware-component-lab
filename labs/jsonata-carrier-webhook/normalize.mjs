import { readFileSync } from 'node:fs';

import jsonata from 'jsonata';

function loadExpression(file) {
  return jsonata(readFileSync(new URL(file, import.meta.url), 'utf8'));
}

const adapters = new Map([
  ['alpha', loadExpression('./alpha.jsonata')],
  ['beta', loadExpression('./beta.jsonata')],
]);

export async function normalizeCarrierEvent(carrier, payload) {
  const adapter = adapters.get(carrier);
  if (!adapter) {
    throw new Error('unsupported carrier');
  }
  const converted = await adapter.evaluate(payload);
  return { ...converted };
}
