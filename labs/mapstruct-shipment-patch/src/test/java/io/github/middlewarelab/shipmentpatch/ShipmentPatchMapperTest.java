package io.github.middlewarelab.shipmentpatch;

import org.junit.jupiter.api.Test;
import org.mapstruct.factory.Mappers;

import static org.junit.jupiter.api.Assertions.assertAll;
import static org.junit.jupiter.api.Assertions.assertEquals;

class ShipmentPatchMapperTest {
    private final ShipmentPatchMapper mapper = Mappers.getMapper(ShipmentPatchMapper.class);

    @Test
    void changesOnlyAddressWhenPhoneIsOmittedAndOtherFieldsAreSupplied() {
        var shipment = new Shipment("SHP-42", "east", "PACKING", "Original address", "555-0101");
        var patch = new ShipmentPatch("Updated address", null, "SHP-99", "west", "DISPATCHED");

        mapper.update(patch, shipment);

        assertAll(
                () -> assertEquals("Updated address", shipment.getDeliveryAddress()),
                () -> assertEquals("555-0101", shipment.getContactPhone()),
                () -> assertEquals("SHP-42", shipment.getShipmentId()),
                () -> assertEquals("east", shipment.getWarehouseId()),
                () -> assertEquals("PACKING", shipment.getStatus()));
        System.out.printf("Address patch: address=%s, phone=%s, id=%s, warehouse=%s, status=%s%n",
                shipment.getDeliveryAddress(), shipment.getContactPhone(),
                shipment.getShipmentId(), shipment.getWarehouseId(), shipment.getStatus());
    }

    @Test
    void updatesPhoneWhenNonNullAndRetainsOmittedAddress() {
        var shipment = new Shipment("SHP-42", "east", "PACKING", "Original address", "555-0101");
        var patch = new ShipmentPatch(null, "555-0202", null, null, null);

        mapper.update(patch, shipment);

        assertAll(
                () -> assertEquals("Original address", shipment.getDeliveryAddress()),
                () -> assertEquals("555-0202", shipment.getContactPhone()));
        System.out.printf("Phone patch: address=%s, phone=%s%n",
                shipment.getDeliveryAddress(), shipment.getContactPhone());
    }
}
