import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const document = JSON.parse(readFileSync(new URL("./tsp-output/openapi.json", import.meta.url), "utf8"));
const route = document.paths["/shipments/{shipmentId}"].get;
const schemas = document.components.schemas;
const parameters = Object.fromEntries(route.parameters.map((parameter) => [parameter.name, parameter]));

assert.equal(document.openapi, "3.1.0");
assert.equal(route.operationId, "getShipment");
assert.deepEqual(Object.keys(route.responses).sort(), ["200", "404"]);
assert.equal(parameters.shipmentId.in, "path");
assert.equal(parameters.shipmentId.required, true);
assert.equal(parameters.shipmentId.schema.pattern, "^SHIP-[0-9]+$");
assert.equal(parameters.includeEvents.in, "query");
assert.notEqual(parameters.includeEvents.required, true);
assert.equal(parameters.includeEvents.schema.type, "boolean");
assert.equal(route.responses[200].content["application/json"].schema.$ref, "#/components/schemas/Shipment");
assert.equal(route.responses[404].content["application/json"].schema.$ref, "#/components/schemas/ShipmentNotFound");
assert.equal(schemas.Shipment.properties.status.$ref, "#/components/schemas/ShipmentStatus");
assert.deepEqual(schemas.ShipmentStatus.enum, ["PACKED", "SHIPPED"]);
assert.equal(schemas.Shipment.properties.events.items.$ref, "#/components/schemas/TrackingEvent");
assert.equal(schemas.Shipment.required.includes("events"), false);
assert.equal(schemas.TrackingEvent.properties.occurredAt.format, "date-time");
assert.deepEqual(schemas.ShipmentNotFound.properties.code.enum, ["SHIPMENT_NOT_FOUND"]);

console.log("OpenAPI 3.1.0: getShipment, required path shipmentId, optional boolean includeEvents");
console.log("200 -> Shipment (PACKED/SHIPPED), 404 -> ShipmentNotFound (SHIPMENT_NOT_FOUND)");
