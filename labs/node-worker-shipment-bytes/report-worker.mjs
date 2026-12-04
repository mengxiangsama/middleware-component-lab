import { createHash } from 'node:crypto';
import { parentPort, threadId } from 'node:worker_threads';

parentPort.on('message', ({ bytes }) => {
  try {
    const text = new TextDecoder('utf-8', { fatal: true }).decode(bytes);
    const [header, ...rows] = text.trimEnd().split('\n');
    if (header !== 'shipment,freight_cents') throw new Error('invalid header');
    const shipments = rows.map((line) => {
      const part = /^(S-\d+),(\d{1,9})$/.exec(line);
      if (!part) throw new Error('invalid shipment row');
      return { id: part[1], cents: Number(part[2]) };
    });
    if (new Set(shipments.map(({ id }) => id)).size !== shipments.length) {
      throw new Error('duplicate shipment id');
    }
    const cents = shipments.reduce((sum, row) => sum + row.cents, 0);
    if (!Number.isSafeInteger(cents)) throw new Error('unsafe freight total');
    parentPort.postMessage({
      ok: true, threadId, shipments, cents,
      sha256: createHash('sha256').update(bytes).digest('hex'),
    });
  } catch (error) {
    parentPort.postMessage({ ok: false, threadId, reason: error.message });
  }
});
