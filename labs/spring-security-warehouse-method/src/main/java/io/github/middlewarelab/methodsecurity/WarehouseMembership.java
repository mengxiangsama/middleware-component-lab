package io.github.middlewarelab.methodsecurity;

import java.util.Map;
import java.util.Set;
import java.util.stream.Collectors;

public final class WarehouseMembership {
    private final DispatchLedger ledger;
    private final Map<String, Set<String>> employeeWarehouses;

    public WarehouseMembership(DispatchLedger ledger, Map<String, Set<String>> employeeWarehouses) {
        this.ledger = ledger;
        this.employeeWarehouses = employeeWarehouses.entrySet().stream()
                .collect(Collectors.toUnmodifiableMap(Map.Entry::getKey, entry -> Set.copyOf(entry.getValue())));
    }

    public boolean permits(String employee, String shipmentId) {
        Set<String> warehouses = employeeWarehouses.getOrDefault(employee, Set.of());
        return ledger.warehouseOf(shipmentId).filter(warehouses::contains).isPresent();
    }
}
