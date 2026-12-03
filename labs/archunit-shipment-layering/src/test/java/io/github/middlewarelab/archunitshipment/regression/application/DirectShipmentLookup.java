package io.github.middlewarelab.archunitshipment.regression.application;

import io.github.middlewarelab.archunitshipment.shipment.persistence.InMemoryShipmentStatus;

public class DirectShipmentLookup {
    public String find(long shipmentId) {
        return new InMemoryShipmentStatus().statusOf(shipmentId);
    }
}
