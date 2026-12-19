// Abort cases receive "abort" only after both warehouses are in flight.
// Keep this process alive until the harness has observed the cancellation.
import { createInterface } from 'node:readline';

const url = new URL(process.argv[2]);
if (url.origin !== 'http://127.0.0.1:' + url.port || url.pathname !== '/quote') {
  throw new Error('Expected the local checkout fixture');
}
const controller = new AbortController();
const input = createInterface({ input: process.stdin });
input.on('line', command => {
  if (command === 'abort') controller.abort();
  else throw new Error('Unexpected command');
});

try {
  const result = await fetch(url, { signal: controller.signal, redirect: 'error' });
  await result.text();
  console.log('HTTP ' + result.status);
} catch (error) {
  if (!controller.signal.aborted || error.name !== 'AbortError') throw error;
  console.log(error.name);
}
