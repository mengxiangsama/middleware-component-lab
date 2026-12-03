package io.github.middlewarelab.hikarimetrics;

import com.zaxxer.hikari.HikariConfig;
import com.zaxxer.hikari.HikariDataSource;
import com.zaxxer.hikari.metrics.micrometer.MicrometerMetricsTrackerFactory;
import io.micrometer.prometheusmetrics.PrometheusConfig;
import io.micrometer.prometheusmetrics.PrometheusMeterRegistry;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;

import java.sql.Connection;
import java.sql.SQLException;
import java.util.List;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.function.Predicate;
import java.util.function.Supplier;

import static java.util.concurrent.TimeUnit.SECONDS;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;

class ShipmentPoolMetricsTest {
    private static final String POOL = "shipment-pool";
    private static final List<String> GAUGES = List.of("active", "pending", "idle");

    @Test
    @Timeout(30)
    void exposesPendingBorrowerAndThenTheReturnedConnectionAsIdle() throws Exception {
        var registry = new PrometheusMeterRegistry(PrometheusConfig.DEFAULT);
        try (var pool = new HikariDataSource(config(registry))) {
            var executor = Executors.newSingleThreadExecutor();
            try {
                Future<String> borrower;
                try (var held = pool.getConnection()) {
                    seedShipment(held);
                    borrower = executor.submit(() -> readShipment(pool));

                    var stats = pool.getHikariPoolMXBean();
                    await("one JDBC borrower to be waiting", stats::getThreadsAwaitingConnection, pending -> pending == 1);
                    var waiting = awaitGauges(registry, List.of(1.0, 1.0, 0.0));
                    assertFalse(borrower.isDone());
                    printGauges("While the connection is held", waiting);
                }

                assertEquals("READY", borrower.get(5, SECONDS));
                var returned = awaitGauges(registry, List.of(0.0, 0.0, 1.0));
                printGauges("After the second borrower reads shipment 42 and returns its connection", returned);
            } finally {
                executor.shutdownNow();
                assertTrue(executor.awaitTermination(5, SECONDS));
            }
        } finally {
            registry.close();
        }
    }

    private static HikariConfig config(PrometheusMeterRegistry registry) {
        var config = new HikariConfig();
        config.setJdbcUrl("jdbc:h2:mem:shipment_pool_metrics");
        config.setUsername("sa");
        config.setPoolName(POOL);
        config.setMaximumPoolSize(1);
        config.setMinimumIdle(1);
        config.setConnectionTimeout(15_000);
        config.setMetricsTrackerFactory(new MicrometerMetricsTrackerFactory(registry));
        return config;
    }

    private static void seedShipment(Connection connection) throws SQLException {
        try (var statement = connection.createStatement()) {
            statement.execute("CREATE TABLE shipment (id INTEGER PRIMARY KEY, status VARCHAR(20))");
            assertEquals(1, statement.executeUpdate("INSERT INTO shipment VALUES (42, 'READY')"));
        }
    }

    private static String readShipment(HikariDataSource pool) throws SQLException {
        try (var connection = pool.getConnection();
             var statement = connection.prepareStatement("SELECT status FROM shipment WHERE id = ?")) {
            statement.setInt(1, 42);
            try (var result = statement.executeQuery()) {
                assertTrue(result.next());
                return result.getString("status");
            }
        }
    }

    private static List<String> awaitGauges(PrometheusMeterRegistry registry, List<Double> expected)
            throws InterruptedException {
        return await("Prometheus gauges active/pending/idle to be " + expected,
                () -> {
                    var scrape = registry.scrape();
                    return GAUGES.stream().map(gauge -> sampleLine(scrape, gauge)).toList();
                },
                lines -> lines.stream().allMatch(line -> !line.isEmpty())
                        && lines.stream().map(line -> Double.valueOf(line.substring(line.lastIndexOf(' ') + 1)))
                        .toList().equals(expected));
    }

    private static String sampleLine(String scrape, String gauge) {
        var prefix = "hikaricp_connections_" + gauge + "{pool=\"" + POOL + "\"} ";
        return scrape.lines().filter(line -> line.startsWith(prefix)).findFirst().orElse("");
    }

    private static void printGauges(String stage, List<String> lines) {
        System.out.println(stage);
        lines.forEach(System.out::println);
    }

    private static <T> T await(String description, Supplier<T> read, Predicate<T> matches)
            throws InterruptedException {
        long deadline = System.nanoTime() + SECONDS.toNanos(5);
        T observed;
        do {
            observed = read.get();
            if (matches.test(observed)) {
                return observed;
            }
            Thread.sleep(20);
        } while (System.nanoTime() < deadline);
        return fail("Timed out waiting for " + description + ". Last observation: " + observed);
    }
}
