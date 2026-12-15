import { readFileSync } from 'node:fs';

const ids = JSON.parse(readFileSync(0, 'utf8'));
const signedMax = 9223372036854775807n;
if (!Array.isArray(ids) || ids.length < 1 || ids.length > 100) throw new Error('invalid batch');
const seen = new Set();
const plan = ids.map(from => {
  if (typeof from !== 'string' || !/^[1-9][0-9]{0,18}$/.test(from) || seen.has(from)) {
    throw new Error('expected distinct decimal ID strings');
  }
  seen.add(from);
  const to = BigInt(from) + 10n;
  if (to > signedMax) throw new Error('outside signed BIGINT');
  return { from, to: to.toString() };
});
if (plan.some(row => seen.has(row.to))) throw new Error('destination is another selected source');
console.log(JSON.stringify(plan));
