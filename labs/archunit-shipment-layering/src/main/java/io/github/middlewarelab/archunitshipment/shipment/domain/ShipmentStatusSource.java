package io.github.middlewarelab.archunitshipment.shipment.domain;

public interface ShipmentStatusSource {
    String statusOf(long shipmentId);
}
