import assert from "node:assert/strict";
import Fastify from "fastify";

const shipment = { shipmentId: "SHIP-101", status: "READY", internalCostFen: 1380 };
const app = Fastify();
let lookups = 0;

app.get("/shipments/:shipmentId", {
  schema: {
    params: {
      type: "object",
      required: ["shipmentId"],
      properties: { shipmentId: { type: "string", pattern: "^SHIP-[0-9]+$" } },
      additionalProperties: false,
    },
    response: {
      200: {
        type: "object",
        required: ["shipmentId", "status"],
        properties: {
          shipmentId: { type: "string" },
          status: { type: "string" },
        },
        additionalProperties: false,
      },
      404: {
        type: "object",
        required: ["code"],
        properties: { code: { type: "string" } },
        additionalProperties: false,
      },
    },
  },
}, (request, reply) => {
  lookups += 1;
  if (request.params.shipmentId !== shipment.shipmentId) {
    return reply.code(404).send({ code: "SHIPMENT_NOT_FOUND" });
  }
  return shipment;
});

try {
  const base = await app.listen({ host: "127.0.0.1", port: 0 });
  const query = (id) => fetch(`${base}/shipments/${id}`, { signal: AbortSignal.timeout(3000) });
  const success = await query("SHIP-101");
  assert.equal(success.status, 200);
  assert.deepEqual(await success.json(), { shipmentId: "SHIP-101", status: "READY" });
  assert.equal(lookups, 1);

  const invalid = await query("invalid-id");
  assert.equal(invalid.status, 400);
  assert.equal((await invalid.json()).code, "FST_ERR_VALIDATION");
  assert.equal(lookups, 1);

  const missing = await query("SHIP-404");
  assert.equal(missing.status, 404);
  assert.deepEqual(await missing.json(), { code: "SHIPMENT_NOT_FOUND" });
  assert.equal(lookups, 2);

  console.log("200 shipmentId and status only; internalCostFen stayed in the server object");
  console.log("400 for invalid route parameter before lookup; 404 for unknown valid shipment ID");
} finally {
  await app.close();
}
