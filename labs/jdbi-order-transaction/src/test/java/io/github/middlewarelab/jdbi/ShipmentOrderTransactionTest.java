package io.github.middlewarelab.jdbi;

import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.List;
import java.util.Objects;
import org.jdbi.v3.core.Jdbi;
import org.jdbi.v3.core.statement.UnableToExecuteStatementException;
import org.jdbi.v3.sqlobject.SqlObjectPlugin;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.api.function.Executable;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentOrderTransactionTest {
    private static final String REQUEST_ID = "request-100";

    @TempDir
    Path workspace;

    @Test
    void handleScopedDaosRollBackTogetherWhileSeparateAutocommitCallsDoNot() throws Exception {
        String database = "jdbc:h2:file:" + workspace.resolve("shipment-orders");
        Jdbi jdbi = Jdbi.create(database, "sa", "").installPlugin(new SqlObjectPlugin());
        try (var ddl = Objects.requireNonNull(getClass().getResourceAsStream("/schema.sql"))) {
            String schema = new String(ddl.readAllBytes(), StandardCharsets.UTF_8);
            jdbi.useHandle(handle -> handle.createScript(schema).execute());
        }
        ShipmentOrders orders = new ShipmentOrders(jdbi);
        assertEquals("order-100", orders.create("order-100", "east", REQUEST_ID));
        AuditRow originalEvent = new AuditRow(REQUEST_ID, "order-100", "ORDER_CREATED");
        Snapshot committed = new Snapshot(List.of(new OrderRow("order-100", "east")), List.of(originalEvent));
        assertEquals(committed, readDatabase(database));
        System.out.println("Shared Handle commit: independent JDBC read found order-100 and its ORDER_CREATED audit.");

        expectDuplicateAudit(() -> orders.create("order-101", "west", REQUEST_ID));
        assertEquals(committed, readDatabase(database));
        System.out.println("Shared Handle duplicate audit: SQLState=23505; order-101 rolled back, original order and audit are intact.");

        // The two top-level calls each use their own auto-commit connection in this H2 setup.
        var separateOrders = jdbi.onDemand(ShipmentOrderDao.class);
        var separateAudit = jdbi.onDemand(ShipmentAuditDao.class);
        separateOrders.insert("order-102", "west");
        Snapshot partial = new Snapshot(List.of(new OrderRow("order-100", "east"), new OrderRow("order-102", "west")),
                List.of(originalEvent));
        assertEquals(partial, readDatabase(database));
        expectDuplicateAudit(() -> separateAudit.recordCreated(REQUEST_ID, "order-102"));
        assertEquals(partial, readDatabase(database));
        System.out.println("Separate onDemand calls: same duplicate audit, but order-102 remains committed without an audit.");
    }

    private static void expectDuplicateAudit(Executable operation) {
        var failure = assertThrows(UnableToExecuteStatementException.class, operation);
        SQLException databaseError = assertInstanceOf(SQLException.class, failure.getCause());
        assertEquals("23505", databaseError.getSQLState());
        assertTrue(databaseError.getMessage().contains("PK_SHIPMENT_AUDIT_REQUEST"), databaseError.getMessage());
    }

    private static Snapshot readDatabase(String database) throws SQLException {
        try (var connection = DriverManager.getConnection(database, "sa", "");
             var query = connection.createStatement()) {
            List<OrderRow> orders = new ArrayList<>();
            try (var rows = query.executeQuery("SELECT order_id, warehouse FROM shipment_order ORDER BY order_id")) {
                while (rows.next()) {
                    orders.add(new OrderRow(rows.getString(1), rows.getString(2)));
                }
            }
            List<AuditRow> audit = new ArrayList<>();
            try (var rows = query.executeQuery("SELECT request_id, order_id, event_type FROM shipment_audit ORDER BY request_id")) {
                while (rows.next()) {
                    audit.add(new AuditRow(rows.getString(1), rows.getString(2), rows.getString(3)));
                }
            }
            return new Snapshot(orders, audit);
        }
    }

    private record OrderRow(String orderId, String warehouse) { }
    private record AuditRow(String requestId, String orderId, String eventType) { }
    private record Snapshot(List<OrderRow> orders, List<AuditRow> audit) { }
}
