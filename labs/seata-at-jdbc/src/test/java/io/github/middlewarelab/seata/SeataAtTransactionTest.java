package io.github.middlewarelab.seata;

import io.zonky.test.db.postgres.embedded.EmbeddedPostgres;
import org.apache.seata.core.context.RootContext;
import org.apache.seata.core.exception.TransactionException;
import org.apache.seata.core.model.GlobalStatus;
import org.apache.seata.core.rpc.netty.RmNettyRemotingClient;
import org.apache.seata.core.rpc.netty.TmNettyRemotingClient;
import org.apache.seata.rm.RMClient;
import org.apache.seata.rm.datasource.DataSourceProxy;
import org.apache.seata.tm.TMClient;
import org.apache.seata.tm.api.GlobalTransaction;
import org.apache.seata.tm.api.GlobalTransactionContext;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;

import javax.sql.DataSource;
import java.nio.charset.StandardCharsets;
import java.sql.SQLException;
import java.util.List;
import java.util.Objects;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class SeataAtTransactionTest {
    private static final String APPLICATION_ID = "seata-at-jdbc-lab";
    private static final String TRANSACTION_GROUP = "seata_at_lab";

    @Test
    @Timeout(90)
    void commitsOrRollsBackBothPostgresBranches() throws Exception {
        try (var orderServer = EmbeddedPostgres.builder().start();
             var stockServer = EmbeddedPostgres.builder().start()) {
            DataSource orders = orderServer.getPostgresDatabase();
            DataSource stock = stockServer.getPostgresDatabase();
            initializeOrders(orders);
            initializeStock(stock);

            TMClient.init(APPLICATION_ID, TRANSACTION_GROUP);
            RMClient.init(APPLICATION_ID, TRANSACTION_GROUP);
            var orderProxy = new DataSourceProxy(orders);
            var stockProxy = new DataSourceProxy(stock);
            try {
                assertNotEquals(orderProxy.getResourceId(), stockProxy.getResourceId());
                assertEquals(10, stockQuantity(stock));

                var success = GlobalTransactionContext.getCurrentOrCreate();
                success.begin(30_000, "place-order");
                String committedXid = success.getXid();
                assertNotNull(committedXid);
                assertEquals(committedXid, RootContext.getXID());
                try {
                    placeOrder(orderProxy, stockProxy, 101, 3);
                } catch (Exception | AssertionError exception) {
                    rollbackAfterFailure(success, exception);
                    throw exception;
                }
                success.commit();
                assertTrue(List.of(GlobalStatus.Committed, GlobalStatus.AsyncCommitting)
                        .contains(success.getLocalStatus()), () -> "commit status: " + success.getLocalStatus());
                assertNull(RootContext.getXID());
                assertEquals(1, orderCount(orders, 101));
                assertEquals(7, stockQuantity(stock));
                System.out.printf("Seata commit xid=%s status=%s: order 101 present, stock=7%n",
                        committedXid, success.getLocalStatus());

                var failure = GlobalTransactionContext.getCurrentOrCreate();
                failure.begin(30_000, "fail-order");
                String rolledBackXid = failure.getXid();
                assertNotNull(rolledBackXid);
                assertNotEquals(committedXid, rolledBackXid);
                assertEquals(rolledBackXid, RootContext.getXID());
                var rejected = assertThrows(OrderRejectedException.class, () -> {
                    try {
                        placeOrder(orderProxy, stockProxy, 102, 2);
                        assertEquals(1, orderCount(orders, 102));
                        assertEquals(5, stockQuantity(stock));
                        assertEquals(1, undoRows(orders, rolledBackXid));
                        assertEquals(1, undoRows(stock, rolledBackXid));
                        System.out.printf("Seata phase one xid=%s: order 102 present, stock=5, undo rows=1/1%n",
                                rolledBackXid);
                        throw new OrderRejectedException();
                    } catch (Exception | AssertionError exception) {
                        rollbackAfterFailure(failure, exception);
                        throw exception;
                    }
                });
                assertEquals("Simulated order validation failure", rejected.getMessage());
                assertEquals(GlobalStatus.Rollbacked, failure.getLocalStatus());
                assertNull(RootContext.getXID());
                assertEquals(1, orderCount(orders, 101));
                assertEquals(0, orderCount(orders, 102));
                assertEquals(7, stockQuantity(stock));
                assertEquals(0, undoRows(orders, rolledBackXid));
                assertEquals(0, undoRows(stock, rolledBackXid));
                System.out.printf("Seata rollback xid=%s status=%s: order 102 removed, stock=7, undo rows=0/0%n",
                        rolledBackXid, failure.getLocalStatus());
            } finally {
                RootContext.unbind();
                orderProxy.close();
                stockProxy.close();
                RmNettyRemotingClient.getInstance().destroy();
                TmNettyRemotingClient.getInstance().destroy();
            }
        }
    }

    private static void rollbackAfterFailure(GlobalTransaction transaction, Throwable original)
            throws TransactionException {
        try {
            transaction.rollback();
        } catch (TransactionException rollbackFailure) {
            rollbackFailure.addSuppressed(original);
            throw rollbackFailure;
        }
    }

    private static void initializeOrders(DataSource orders) throws Exception {
        try (var connection = orders.getConnection();
             var statement = connection.createStatement()) {
            statement.execute("CREATE TABLE purchase_order (id BIGINT PRIMARY KEY, title VARCHAR(80) NOT NULL)");
            statement.execute(undoLogSchema());
        }
    }

    private static void initializeStock(DataSource stock) throws Exception {
        try (var connection = stock.getConnection();
             var statement = connection.createStatement()) {
            statement.execute("CREATE TABLE product_stock (id BIGINT PRIMARY KEY, quantity INTEGER NOT NULL)");
            statement.execute("INSERT INTO product_stock (id, quantity) VALUES (1, 10)");
            statement.execute(undoLogSchema());
        }
    }

    private static String undoLogSchema() throws Exception {
        try (var input = Objects.requireNonNull(SeataAtTransactionTest.class.getResourceAsStream("/undo_log.sql"))) {
            return new String(input.readAllBytes(), StandardCharsets.UTF_8);
        }
    }

    private static void placeOrder(DataSource orders, DataSource stock, long orderId, int quantity)
            throws SQLException {
        try (var connection = orders.getConnection();
             var statement = connection.prepareStatement("INSERT INTO purchase_order (id, title) VALUES (?, ?)")) {
            connection.setAutoCommit(false);
            statement.setLong(1, orderId);
            statement.setString(2, "Shipment order");
            assertEquals(1, statement.executeUpdate());
            connection.commit();
        }
        try (var connection = stock.getConnection();
             var statement = connection.prepareStatement(
                     "UPDATE product_stock SET quantity = quantity - ? WHERE id = 1 AND quantity >= ?")) {
            connection.setAutoCommit(false);
            statement.setInt(1, quantity);
            statement.setInt(2, quantity);
            assertEquals(1, statement.executeUpdate());
            connection.commit();
        }
    }

    private static int orderCount(DataSource orders, long id) throws SQLException {
        return scalar(orders, "SELECT count(*) FROM purchase_order WHERE id = ?", id);
    }

    private static int stockQuantity(DataSource stock) throws SQLException {
        return scalar(stock, "SELECT quantity FROM product_stock WHERE id = ?", 1);
    }

    private static int undoRows(DataSource datasource, String xid) throws SQLException {
        return scalar(datasource, "SELECT count(*) FROM undo_log WHERE xid = ?", xid);
    }

    private static int scalar(DataSource source, String sql, Object parameter) throws SQLException {
        try (var connection = source.getConnection();
             var statement = connection.prepareStatement(sql)) {
            statement.setObject(1, parameter);
            try (var rows = statement.executeQuery()) {
                assertTrue(rows.next());
                return rows.getInt(1);
            }
        }
    }

    private static final class OrderRejectedException extends Exception {
        private OrderRejectedException() {
            super("Simulated order validation failure");
        }
    }
}
