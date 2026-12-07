import assert from "node:assert/strict";
import { once } from "node:events";
import { createServer } from "node:http";

const headers = {"content-type": "application/json"};
const shipment = {order: "000021", units: 7};
const server = createServer((req, res) => {
  if (req.url === "/late-body") {
    res.writeHead(200, headers);
    res.flushHeaders();
    res.write('{"order":"000021","units":');
    // This test fixture keeps the body incomplete until the caller aborts.
    return;
  }
  res.writeHead(req.url === "/upstream-error" ? 503 : 200, headers);
  res.end(JSON.stringify(shipment));
});

async function loadShipment(url, ms, observed = () => {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(
      new DOMException("whole shipment reply deadline", "TimeoutError")), ms);
  try {
    const response = await fetch(url, {signal: controller.signal});
    observed(response.status);
    if (!response.ok) {
      await response.body?.cancel();
      throw new Error(`upstream status ${response.status}`);
    }
    const data = await response.json();
    if (!data || typeof data.order !== "string" || !/^[0-9]{6}$/.test(data.order) ||
        !Number.isSafeInteger(data.units) || data.units <= 0) {
      throw new Error("wrong shipment response");
    }
    return {order: data.order, units: data.units};
  } catch (error) {
    if (controller.signal.aborted) throw controller.signal.reason;
    throw error;
  } finally {
    clearTimeout(timer);
  }
}

server.listen(0, "127.0.0.1");
await once(server, "listening");
const base = `http://127.0.0.1:${server.address().port}`;
let published = {order: "000021", units: 1};
const observed = [];
async function refresh(path, deadline) {
  published = await loadShipment(base + path, deadline, status => observed.push(status));
}
try {
  await assert.rejects(refresh("/late-body", 2000), {name: "TimeoutError"});
  assert.deepEqual(observed, [200]);
  assert.deepEqual(published, {order: "000021", units: 1});
  await assert.rejects(refresh("/upstream-error", 4000), /upstream status 503/);
  assert.equal(published.units, 1);
  assert.deepEqual(observed, [200, 503]);
  await refresh("/normal", 4000);
  assert.deepEqual(published, shipment);
  assert.deepEqual(observed, [200, 503, 200]);
  console.log(`Node=${process.version}; header200+unfinished body timed out; 503 denied; old=1; complete=7`);
} finally {
  server.close();
  server.closeAllConnections();
}
