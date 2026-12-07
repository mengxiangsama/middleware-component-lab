import assert from 'node:assert/strict';
import { Readable } from 'node:stream';

async function decodeRows(chunks) {
  const stream = Readable.toWeb(Readable.from(chunks))
    .pipeThrough(new TextDecoderStream('utf-8', { fatal: true }));

  const rows = [];
  let tail = '';
  const parseRow = (line) => {
    const row = JSON.parse(line);
    if (typeof row?.shipmentId !== 'string' || !/^[0-9]+$/.test(row.shipmentId)
        || typeof row.status !== 'string' || row.status.length === 0) {
      throw new TypeError('invalid shipment JSON row');
    }
    rows.push(row);
  };

  for await (const text of stream) {
    const lines = (tail + text).split('\n');
    tail = lines.pop();
    for (const line of lines) parseRow(line);
  }
  if (tail.length) parseRow(tail); // allow a complete last record without a final LF
  return rows;
}

const initial = [{ shipmentId: '000001', status: '上次导入' }];
const latest = [
  { shipmentId: '000021', status: '已发货🚚' },
  { shipmentId: '000022', status: '待揽收' },
];
const source = Buffer.from(latest.map((row) => JSON.stringify(row)).join('\n'), 'utf8');
let published = structuredClone(initial);

async function replaceSnapshot(chunks) {
  const complete = await decodeRows(chunks);
  published = complete;
}

const character = source.indexOf(Buffer.from('已'));
const split = [source.subarray(0, character + 1), source.subarray(character + 1)];
assert.ok(split.map((bytes) => bytes.toString('utf8')).join('').includes('\uFFFD'));

const firstLine = source.indexOf(0x0a) + 1;
const finalChar = source.lastIndexOf(Buffer.from('收'));
await assert.rejects(replaceSnapshot([
  source.subarray(0, firstLine), source.subarray(firstLine, finalChar + 1),
]), TypeError);
assert.deepEqual(published, initial);

const badMiddle = Buffer.from(source);
badMiddle[character + 1] = 0x20; // ordinary damage: a continuation byte was replaced
await assert.rejects(replaceSnapshot([badMiddle]), TypeError);
assert.deepEqual(published, initial);
await assert.rejects(replaceSnapshot([Buffer.from('{"shipmentId":21,"status":"ready"}')]), TypeError);
assert.deepEqual(published, initial);

for (let i = 1; i < source.length; i++) {
  assert.deepEqual(await decodeRows([source.subarray(0, i), source.subarray(i)]), latest);
}
await replaceSnapshot(Array.from(source, (byte) => Uint8Array.of(byte)));
assert.deepEqual(published, latest);
console.log(`PASS Node ${process.version}: ${source.length - 1} split boundaries, one-byte chunks, lost tail/damaged UTF-8 rejected, original snapshot preserved until valid`);
