package io.github.middlewarelab.shipmentretry;

import io.github.middlewarelab.shipmentretry.ShipmentRetryConfig.ShipmentWriter;
import io.github.middlewarelab.shipmentretry.ShipmentRetryConfig.WriteProbe;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.springframework.context.annotation.AnnotationConfigApplicationContext;
import org.springframework.dao.TransientDataAccessResourceException;
import org.springframework.jdbc.core.JdbcTemplate;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.springframework.transaction.support.TransactionSynchronization.STATUS_COMMITTED;
import static org.springframework.transaction.support.TransactionSynchronization.STATUS_ROLLED_BACK;

@Timeout(20)
class ShipmentRetryTest {
    @Test
    void rollsBackFirstInsertAndCommitsTheRetryOfTheSameShipment() {
        try (var app = new AnnotationConfigApplicationContext(ShipmentRetryConfig.class)) {
            var probe = app.getBean(WriteProbe.class);
            var writer = app.getBean(ShipmentWriter.class);
            var jdbc = app.getBean(JdbcTemplate.class);
            probe.failNext(new TransientDataAccessResourceException("temporary write failure"));

            writer.markReady(42);

            assertEquals(2, probe.inserts());
            assertEquals(List.of(STATUS_ROLLED_BACK, STATUS_COMMITTED), probe.completions());
            assertEquals(1L, rows(jdbc));
            assertEquals("READY", jdbc.queryForObject(
                    "SELECT status FROM shipment_transition WHERE shipment_id = 42", String.class));
            System.out.println("Transient shipment 42: 2 JDBC inserts, rollback then commit, final rows=1 [READY]");
        }
    }

    @Test
    void rollsBackAndPropagatesAPermanentErrorWithoutRetrying() {
        try (var app = new AnnotationConfigApplicationContext(ShipmentRetryConfig.class)) {
            var probe = app.getBean(WriteProbe.class);
            var writer = app.getBean(ShipmentWriter.class);
            var invalid = new IllegalArgumentException("permanent shipment rule violation");
            probe.failNext(invalid);

            assertSame(invalid, assertThrows(IllegalArgumentException.class, () -> writer.markReady(42)));
            assertEquals(1, probe.inserts());
            assertEquals(List.of(STATUS_ROLLED_BACK), probe.completions());
            assertEquals(0L, rows(app.getBean(JdbcTemplate.class)));
            System.out.println("Permanent shipment 42: 1 JDBC insert, rollback, final rows=0");
        }
    }

    @Test
    void exhaustsTwoAllowedRetriesAndPropagatesTheLastTransientFailure() {
        try (var app = new AnnotationConfigApplicationContext(ShipmentRetryConfig.class)) {
            var probe = app.getBean(WriteProbe.class);
            var writer = app.getBean(ShipmentWriter.class);
            var lastFailure = new TransientDataAccessResourceException("temporary write failure #3");
            probe.failNext(new TransientDataAccessResourceException("temporary write failure #1"),
                    new TransientDataAccessResourceException("temporary write failure #2"), lastFailure);

            assertSame(lastFailure,
                    assertThrows(TransientDataAccessResourceException.class, () -> writer.markReady(42)));
            assertEquals(3, probe.inserts());
            assertEquals(List.of(STATUS_ROLLED_BACK, STATUS_ROLLED_BACK, STATUS_ROLLED_BACK), probe.completions());
            assertEquals(0L, rows(app.getBean(JdbcTemplate.class)));
            System.out.println("Repeated transient shipment 42: 3 JDBC inserts, 3 rollbacks, final rows=0");
        }
    }

    private static long rows(JdbcTemplate jdbc) {
        return jdbc.queryForObject("SELECT COUNT(*) FROM shipment_transition", Long.class);
    }
}
