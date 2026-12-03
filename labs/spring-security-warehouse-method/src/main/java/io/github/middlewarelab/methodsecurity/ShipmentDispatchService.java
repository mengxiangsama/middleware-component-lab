package io.github.middlewarelab.methodsecurity;

import org.springframework.security.access.prepost.PreAuthorize;
import org.springframework.security.core.parameters.P;

public class ShipmentDispatchService {
    private final DispatchLedger ledger;

    public ShipmentDispatchService(DispatchLedger ledger) {
        this.ledger = ledger;
    }

    @PreAuthorize("hasAuthority('shipment:dispatch') and @warehouseMembership.permits(authentication.name, #shipmentId)")
    public void dispatch(@P("shipmentId") String shipmentId) {
        ledger.markDispatched(shipmentId);
    }
}
