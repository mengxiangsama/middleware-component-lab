import assert from 'node:assert/strict';
import { mkdtemp, open, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { TextDecoder } from 'node:util';

const prefix = '合计件数=';
const offset = Buffer.byteLength(prefix, 'utf8');
const body = '000021,2\n000042,5\n';
const draft = Buffer.from(prefix + '0000\n' + body);
const decoder = new TextDecoder('utf-8', { fatal: true });

function field(units) {
  if (!Number.isInteger(units) || units < 0 || units > 9999) {
    throw new RangeError('four-digit header field overflow');
  }
  return Buffer.from(String(units).padStart(4, '0'));
}

async function fill(file, mode, position, units) {
  const buf = field(units);
  const fd = await open(file, mode);
  try {
    const { bytesWritten } = await fd.write(buf, 0, buf.length, position);
    assert.equal(bytesWritten, buf.length);
  } finally {
    await fd.close();
  }
}

const dir = await mkdtemp(join(tmpdir(), 'node-shipment-offset-'));
try {
  const paths = ['append', 'characters', 'bytes'].map(x => join(dir, x));
  for (const file of paths) await writeFile(file, draft);
  await fill(paths[0], 'a', offset, 7);
  assert.deepEqual(await readFile(paths[0]), Buffer.concat([draft, Buffer.from('0007')]));
  console.log("Linux append: write succeeded; header still 0000; 0007 appended at end");

  await fill(paths[1], 'r+', prefix.length, 7);
  const bad = await readFile(paths[1]);
  assert.throws(() => decoder.decode(bad), TypeError);
  console.log("r+ with string length offsets into a UTF-8 character; draft invalid");

  await assert.rejects(fill(paths[2], 'r+', offset, 10000), RangeError);
  assert.deepEqual(await readFile(paths[2]), draft);
  await fill(paths[2], 'r+', offset, 7);
  const verified = await readFile(paths[2]);
  assert.equal(verified.length, draft.length);
  assert.equal(decoder.decode(verified), prefix + '0007\n' + body);
  console.log("r+ and byte offset: header 0007, IDs 000021/000042 and 2/5 preserved");
} finally {
  await rm(dir, { recursive: true, force: true });
}
