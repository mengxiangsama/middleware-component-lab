package io.github.middlewarelab.jobrunr;

import java.sql.SQLException;
import javax.sql.DataSource;

public class PrepareShipment {
    private final DataSource dataSource;

    public PrepareShipment(DataSource dataSource) {
        this.dataSource = dataSource;
    }

    public void createPickList(String shipmentId, String warehouse) throws SQLException {
        try (var connection = dataSource.getConnection();
             var insert = connection.prepareStatement("""
                     INSERT INTO shipment_pick_list (shipment_id, warehouse, state)
                     VALUES (?, ?, 'READY_FOR_PICKING')
                     """)) {
            insert.setString(1, shipmentId);
            insert.setString(2, warehouse);
            if (insert.executeUpdate() != 1) {
                throw new IllegalStateException("pick list was not created for " + shipmentId);
            }
        }
    }
}
