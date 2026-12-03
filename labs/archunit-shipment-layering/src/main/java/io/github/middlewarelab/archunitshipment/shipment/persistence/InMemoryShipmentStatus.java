package io.github.middlewarelab.archunitshipment.shipment.persistence;

import io.github.middlewarelab.archunitshipment.shipment.domain.ShipmentStatusSource;

import java.util.Map;

public class InMemoryShipmentStatus implements ShipmentStatusSource {
    private final Map<Long, String> statuses = Map.of(42L, "READY");

    @Override
    public String statusOf(long shipmentId) {
        return statuses.getOrDefault(shipmentId, "UNKNOWN");
    }
}
