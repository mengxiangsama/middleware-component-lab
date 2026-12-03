package io.github.middlewarelab.archunitshipment.shipment.application;

import io.github.middlewarelab.archunitshipment.shipment.domain.ShipmentStatusSource;

public class FindShipmentStatus {
    private final ShipmentStatusSource statuses;

    public FindShipmentStatus(ShipmentStatusSource statuses) {
        this.statuses = statuses;
    }

    public String find(long shipmentId) {
        return statuses.statusOf(shipmentId);
    }
}
