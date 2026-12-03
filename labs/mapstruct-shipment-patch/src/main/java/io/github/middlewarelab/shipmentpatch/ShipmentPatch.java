package io.github.middlewarelab.shipmentpatch;

public record ShipmentPatch(
        String deliveryAddress,
        String contactPhone,
        String shipmentId,
        String warehouseId,
        String status
) {
}
