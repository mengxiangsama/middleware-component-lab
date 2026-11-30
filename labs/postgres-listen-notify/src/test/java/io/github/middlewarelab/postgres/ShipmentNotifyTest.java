package io.github.middlewarelab.postgres;

import java.sql.Connection;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.List;

import io.zonky.test.db.postgres.embedded.EmbeddedPostgres;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.postgresql.PGConnection;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentNotifyTest {
    private static final int NOTIFICATION_TIMEOUT_MILLIS = 5_000;

    @Test
    @Timeout(45)
    void committedNotificationWakesListenersThatCanReadTheShipmentTable() throws Exception {
        try (var postgres = EmbeddedPostgres.builder().start();
             var sender = postgres.getPostgresDatabase().getConnection();
             var listener = postgres.getPostgresDatabase().getConnection()) {
            var version = sender.getMetaData();
            System.out.printf("PostgreSQL %s, pgJDBC %s, localhost port %d%n",
                    version.getDatabaseProductVersion(), version.getDriverVersion(), postgres.getPort());
            try (var statement = sender.createStatement()) {
                statement.execute("CREATE TABLE shipment_queue (id INTEGER PRIMARY KEY, status TEXT NOT NULL)");
            }
            listen(listener);

            sender.setAutoCommit(false);
            insertAndNotify(sender, 101);
            var beforeCommitRows = pendingShipments(listener);
            var beforeCommitNotifications = notifications(listener, 200);
            assertEquals(List.of(), beforeCommitRows);
            assertEquals(List.of(), beforeCommitNotifications);
            System.out.printf("Before commit: pending=%s notifications=%s%n",
                    beforeCommitRows, beforeCommitNotifications);

            sender.commit();
            var committedNotification = notifications(listener, NOTIFICATION_TIMEOUT_MILLIS);
            assertEquals(List.of("101"), committedNotification);
            int committedId = Integer.parseInt(committedNotification.get(0));
            assertTrue(isPending(listener, committedId));
            System.out.printf("After commit: pending ID=%d notifications=%s%n", committedId, committedNotification);

            insertAndNotify(sender, 102);
            sender.rollback();
            var afterRollbackRows = pendingShipments(listener);
            assertEquals(List.of(101), afterRollbackRows);

            try (var lateListener = postgres.getPostgresDatabase().getConnection()) {
                listen(lateListener);
                var catchUpRows = pendingShipments(lateListener);
                assertEquals(List.of(101), catchUpRows);

                insertAndNotify(sender, 103);
                sender.commit();

                // Commit order makes 103 a barrier for any earlier notification on either connection.
                var originalNext = notifications(listener, NOTIFICATION_TIMEOUT_MILLIS);
                var lateFirst = notifications(lateListener, NOTIFICATION_TIMEOUT_MILLIS);
                assertEquals(List.of("103"), originalNext);
                assertEquals(List.of("103"), lateFirst);
                assertTrue(isPending(lateListener, Integer.parseInt(lateFirst.get(0))));
                System.out.printf("After rollback: pending=%s next notification=%s%n", afterRollbackRows, originalNext);
                System.out.printf("Late listener: catch-up pending=%s first notification=%s%n", catchUpRows, lateFirst);
            }
        }
    }

    private static void listen(Connection listener) throws SQLException {
        listener.setAutoCommit(false);
        try (var statement = listener.createStatement()) {
            statement.execute("LISTEN shipment_ready");
        }
        assertFalse(isListening(listener));
        listener.commit();
        listener.setAutoCommit(true);
        assertTrue(isListening(listener));
        System.out.println("LISTEN registered=false before commit, true after commit");
    }

    private static boolean isListening(Connection listener) throws SQLException {
        try (var statement = listener.createStatement();
             var rows = statement.executeQuery("SELECT 'shipment_ready' IN (SELECT pg_listening_channels())")) {
            assertTrue(rows.next());
            return rows.getBoolean(1);
        }
    }

    private static void insertAndNotify(Connection sender, int id) throws SQLException {
        try (var insert = sender.prepareStatement("INSERT INTO shipment_queue (id, status) VALUES (?, 'PENDING')");
             var notify = sender.prepareStatement("SELECT pg_notify('shipment_ready', ?)")) {
            insert.setInt(1, id);
            assertEquals(1, insert.executeUpdate());
            notify.setString(1, Integer.toString(id));
            notify.execute();
        }
    }

    private static List<Integer> pendingShipments(Connection connection) throws SQLException {
        try (var statement = connection.createStatement();
             var rows = statement.executeQuery("SELECT id FROM shipment_queue WHERE status = 'PENDING' ORDER BY id")) {
            var ids = new ArrayList<Integer>();
            while (rows.next()) {
                ids.add(rows.getInt(1));
            }
            return ids;
        }
    }

    private static boolean isPending(Connection listener, int id) throws SQLException {
        try (var statement = listener.prepareStatement(
                "SELECT 1 FROM shipment_queue WHERE id = ? AND status = 'PENDING'")) {
            statement.setInt(1, id);
            try (var rows = statement.executeQuery()) {
                return rows.next();
            }
        }
    }

    private static List<String> notifications(Connection connection, int timeoutMillis) throws SQLException {
        var received = connection.unwrap(PGConnection.class).getNotifications(timeoutMillis);
        var payloads = new ArrayList<String>();
        for (var notification : received) {
            assertEquals("shipment_ready", notification.getName());
            payloads.add(notification.getParameter());
        }
        return payloads;
    }
}
