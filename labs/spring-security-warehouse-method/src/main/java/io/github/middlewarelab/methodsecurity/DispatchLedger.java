package io.github.middlewarelab.methodsecurity;

import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;

public final class DispatchLedger {
    private final Map<String, String> warehouseByShipment;
    private final Set<String> dispatched = ConcurrentHashMap.newKeySet();

    public DispatchLedger(Map<String, String> warehouseByShipment) {
        this.warehouseByShipment = Map.copyOf(warehouseByShipment);
    }

    public Optional<String> warehouseOf(String shipmentId) {
        return Optional.ofNullable(shipmentId).map(warehouseByShipment::get);
    }

    public boolean isDispatched(String shipmentId) {
        return dispatched.contains(shipmentId);
    }

    void markDispatched(String shipmentId) {
        if (warehouseOf(shipmentId).isEmpty()) {
            throw new IllegalArgumentException("Shipment does not exist: " + shipmentId);
        }
        dispatched.add(shipmentId);
    }
}
