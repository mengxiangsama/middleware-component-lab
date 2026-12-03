package io.github.middlewarelab.r2dbc;

import java.time.Duration;
import java.util.List;

import io.r2dbc.spi.ConnectionFactories;
import org.junit.jupiter.api.Test;
import org.springframework.r2dbc.connection.R2dbcTransactionManager;
import org.springframework.r2dbc.core.DatabaseClient;
import org.springframework.transaction.reactive.TransactionalOperator;
import reactor.core.publisher.Mono;

import static org.junit.jupiter.api.Assertions.assertEquals;

class StockTransactionTest {
    private static final Duration WAIT_LIMIT = Duration.ofSeconds(5);

    @Test
    void keepsOrderAndInventoryAtomicWhenBusinessRejectionReachesTheBoundary() {
        var connections = ConnectionFactories.get("r2dbc:h2:mem:///reserve_stock?options=DB_CLOSE_DELAY=-1");
        var database = DatabaseClient.create(connections);
        var transactions = TransactionalOperator.create(new R2dbcTransactionManager(connections));

        database.sql("CREATE TABLE inventory (sku VARCHAR(16) PRIMARY KEY, available INT NOT NULL)")
                .then()
                .then(database.sql("CREATE TABLE orders (order_no VARCHAR(24) PRIMARY KEY, quantity INT NOT NULL)")
                        .then())
                .then(database.sql("INSERT INTO inventory VALUES ('sku-7', 4)").then())
                .block(WAIT_LIMIT);

        Boolean accepted = transactions.transactional(reserve(database, "committed-order", 2))
                .block(WAIT_LIMIT);
        assertEquals(Boolean.TRUE, accepted);
        assertState(database, 2, List.of("committed-order"));

        Boolean rejected = transactions.transactional(reserve(database, "rolled-back-order", 3))
                .onErrorReturn(InsufficientStock.class, false)
                .block(WAIT_LIMIT);
        assertEquals(Boolean.FALSE, rejected);
        assertState(database, 2, List.of("committed-order"));

        Boolean masked = transactions.transactional(
                        reserve(database, "masked-order", 3).onErrorReturn(InsufficientStock.class, false))
                .block(WAIT_LIMIT);
        assertEquals(Boolean.FALSE, masked);
        assertState(database, 2, List.of("committed-order", "masked-order"));

        System.out.println("H2 " + database.sql("SELECT H2VERSION()")
                .map((row, metadata) -> row.get(0, String.class)).one().block(WAIT_LIMIT));
        System.out.println("Accepted reservation committed the order and reduced stock to 2.");
        System.out.println("Error handled after the boundary rolled back the rejected order.");
        System.out.println("Error masked inside the boundary committed the pending order with stock still at 2.");
    }

    private static Mono<Boolean> reserve(DatabaseClient database, String order, int quantity) {
        return database.sql("INSERT INTO orders (order_no, quantity) VALUES (:order, :quantity)")
                .bind("order", order)
                .bind("quantity", quantity)
                .then()
                .then(database.sql("""
                                UPDATE inventory
                                SET available = available - :quantity
                                WHERE sku = 'sku-7' AND available >= :quantity
                                """)
                        .bind("quantity", quantity)
                        .fetch()
                        .rowsUpdated())
                .flatMap(updated -> updated == 1L ? Mono.just(true) : Mono.error(new InsufficientStock()));
    }

    private static void assertState(DatabaseClient database, int expectedStock, List<String> expectedOrders) {
        Integer stock = database.sql("SELECT available FROM inventory WHERE sku = 'sku-7'")
                .map((row, metadata) -> row.get("available", Integer.class))
                .one().block(WAIT_LIMIT);
        List<String> orders = database.sql("SELECT order_no FROM orders ORDER BY order_no")
                .map((row, metadata) -> row.get("order_no", String.class))
                .all().collectList().block(WAIT_LIMIT);
        assertEquals(expectedStock, stock);
        assertEquals(expectedOrders, orders);
    }

    private static class InsufficientStock extends RuntimeException {
    }
}
