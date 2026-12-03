package io.github.middlewarelab.jdbi;

import org.jdbi.v3.sqlobject.customizer.Bind;
import org.jdbi.v3.sqlobject.statement.SqlUpdate;

public interface ShipmentOrderDao {
    @SqlUpdate("INSERT INTO shipment_order (order_id, warehouse) VALUES (:orderId, :warehouse)")
    void insert(@Bind("orderId") String orderId, @Bind("warehouse") String warehouse);
}
