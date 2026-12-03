package io.github.middlewarelab.jdbi;

import org.jdbi.v3.core.Jdbi;

public final class ShipmentOrders {
    private final Jdbi jdbi;

    public ShipmentOrders(Jdbi jdbi) {
        this.jdbi = jdbi;
    }

    public String create(String orderId, String warehouse, String requestId) {
        return jdbi.inTransaction(handle -> {
            ShipmentOrderDao orders = handle.attach(ShipmentOrderDao.class);
            ShipmentAuditDao audit = handle.attach(ShipmentAuditDao.class);
            orders.insert(orderId, warehouse);
            audit.recordCreated(requestId, orderId);
            return orderId;
        });
    }
}
