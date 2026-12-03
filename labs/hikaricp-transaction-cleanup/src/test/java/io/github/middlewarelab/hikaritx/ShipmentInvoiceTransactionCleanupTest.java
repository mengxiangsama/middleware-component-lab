package io.github.middlewarelab.hikaritx;

import com.zaxxer.hikari.HikariConfig;
import com.zaxxer.hikari.HikariDataSource;
import org.junit.jupiter.api.Test;

import java.sql.Connection;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentInvoiceTransactionCleanupTest {
    private static final String SHIPMENT = "SHP-42";

    @Test
    void returnsSameSessionWithCleanTransactionAndRestoredAutoCommit() throws SQLException {
        try (var pool = new HikariDataSource(config())) {
            Connection abandoned = pool.getConnection();
            long sessionId;
            try (abandoned) {
                assertTrue(abandoned.getAutoCommit());
                sessionId = sessionId(abandoned);
                createTable(abandoned);
                abandoned.setAutoCommit(false);
                assertFalse(abandoned.getAutoCommit());
                insertInvoice(abandoned, SHIPMENT, 1250);
                assertEquals(List.of(new Invoice(SHIPMENT, 1250)), invoices(abandoned));
                // Leave the write uncommitted to exercise the connection pool's cleanup.
            }
            assertTrue(abandoned.isClosed());

            try (Connection retry = pool.getConnection()) {
                assertNotSame(abandoned, retry);
                assertEquals(sessionId, sessionId(retry));
                assertTrue(retry.getAutoCommit());
                assertEquals(List.of(), invoices(retry));
                System.out.printf("After uncommitted close: session=%d, autoCommit=true, invoices=0%n", sessionId);

                retry.setAutoCommit(false);
                insertInvoice(retry, SHIPMENT, 1600);
                retry.commit();
            }

            try (Connection reader = pool.getConnection()) {
                assertEquals(sessionId, sessionId(reader));
                assertTrue(reader.getAutoCommit());
                var committed = List.of(new Invoice(SHIPMENT, 1600));
                assertEquals(committed, invoices(reader));

                SQLException duplicate = assertThrows(SQLException.class,
                        () -> insertInvoice(reader, SHIPMENT, 1800));
                assertEquals("23505", duplicate.getSQLState());
                assertEquals(committed, invoices(reader));
                System.out.printf("After commit: session=%d, autoCommit=true, %s=1600, duplicate SQLSTATE=%s%n",
                        sessionId, SHIPMENT, duplicate.getSQLState());
            }
        }
    }

    private static HikariConfig config() {
        var config = new HikariConfig();
        config.setJdbcUrl("jdbc:h2:mem:shipment-invoice-" + UUID.randomUUID());
        config.setMinimumIdle(1);
        config.setMaximumPoolSize(1);
        config.setAutoCommit(true);
        config.setConnectionTimeout(2000);
        return config;
    }

    private static void createTable(Connection connection) throws SQLException {
        try (var statement = connection.createStatement()) {
            statement.execute("""
                    CREATE TABLE shipment_invoice (
                      shipment_id VARCHAR(32) PRIMARY KEY,
                      billed_cents INTEGER NOT NULL
                    )
                    """);
        }
    }

    private static void insertInvoice(Connection connection, String shipment, int cents) throws SQLException {
        try (var insert = connection.prepareStatement(
                "INSERT INTO shipment_invoice (shipment_id, billed_cents) VALUES (?, ?)")) {
            insert.setString(1, shipment);
            insert.setInt(2, cents);
            assertEquals(1, insert.executeUpdate());
        }
    }

    private static long sessionId(Connection connection) throws SQLException {
        try (var statement = connection.createStatement();
             var rows = statement.executeQuery("SELECT SESSION_ID()")) {
            assertTrue(rows.next());
            return rows.getLong(1);
        }
    }

    private static List<Invoice> invoices(Connection connection) throws SQLException {
        try (var statement = connection.createStatement();
             var rows = statement.executeQuery("SELECT shipment_id, billed_cents FROM shipment_invoice")) {
            var invoices = new ArrayList<Invoice>();
            while (rows.next()) {
                invoices.add(new Invoice(rows.getString(1), rows.getInt(2)));
            }
            return invoices;
        }
    }

    private record Invoice(String shipment, int cents) {
    }
}
