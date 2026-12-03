import "@typespec/http";
import "@typespec/openapi";

using TypeSpec.Http;
using TypeSpec.OpenAPI;

@service(#{ title: "Warehouse Shipment API" })
namespace WarehouseShipment;

enum ShipmentStatus {
  Packed: "PACKED",
  Shipped: "SHIPPED",
}

model TrackingEvent {
  kind: string;
  occurredAt: utcDateTime;
}

model Shipment {
  shipmentId: string;
  status: ShipmentStatus;
  events?: TrackingEvent[];
}

model ShipmentNotFound {
  code: "SHIPMENT_NOT_FOUND";
  message: string;
}

model ShipmentNotFoundResponse {
  @statusCode statusCode: 404;
  @body body: ShipmentNotFound;
}

@get
@route("/shipments/{shipmentId}")
@operationId("getShipment")
op getShipment(
  @path @pattern("^SHIP-[0-9]+$") shipmentId: string,
  @query includeEvents?: boolean,
): Shipment | ShipmentNotFoundResponse;
