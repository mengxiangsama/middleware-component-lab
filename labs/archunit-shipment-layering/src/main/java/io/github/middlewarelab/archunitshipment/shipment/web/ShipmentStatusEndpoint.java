package io.github.middlewarelab.archunitshipment.shipment.web;

import io.github.middlewarelab.archunitshipment.shipment.application.FindShipmentStatus;

public class ShipmentStatusEndpoint {
    private final FindShipmentStatus useCase;

    public ShipmentStatusEndpoint(FindShipmentStatus useCase) {
        this.useCase = useCase;
    }

    public String get(long shipmentId) {
        return useCase.find(shipmentId);
    }
}
