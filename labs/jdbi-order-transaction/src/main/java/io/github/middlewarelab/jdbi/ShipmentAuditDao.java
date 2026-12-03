package io.github.middlewarelab.jdbi;

import org.jdbi.v3.sqlobject.customizer.Bind;
import org.jdbi.v3.sqlobject.statement.SqlUpdate;

public interface ShipmentAuditDao {
    @SqlUpdate("""
            INSERT INTO shipment_audit (request_id, order_id, event_type)
            VALUES (:requestId, :orderId, 'ORDER_CREATED')
            """)
    void recordCreated(@Bind("requestId") String requestId, @Bind("orderId") String orderId);
}
