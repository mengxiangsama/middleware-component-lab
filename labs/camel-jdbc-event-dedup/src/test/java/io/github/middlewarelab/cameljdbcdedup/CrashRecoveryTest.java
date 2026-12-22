package io.github.middlewarelab.cameljdbcdedup;

import org.apache.camel.ExchangePropertyKey;
import org.apache.camel.builder.RouteBuilder;
import org.apache.camel.impl.DefaultCamelContext;
import org.apache.camel.processor.idempotent.jdbc.JdbcMessageIdRepository;
import org.h2.jdbcx.JdbcDataSource;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import javax.sql.DataSource;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.SQLException;
import java.util.concurrent.TimeUnit;

import static org.junit.jupiter.api.Assertions.*;

class CrashRecoveryTest {
    private static final String INPUT = "direct:shipment-crash-test";
    private static final String EVENT = "shipment-dispatched-201";
    private static final int HALT_CODE = 37;

    @TempDir
    Path root;

    @Test
    void businessReceiptAndProjectionSurviveOnlyTogether() throws Exception {
        var legacy = root.resolve("separate");
        initialize(source(legacy));
        haltWorker(legacy, "legacy");

        assertEquals(1, count(source(legacy), "CAMEL_MESSAGEPROCESSED"));
        assertEquals(0, count(source(legacy), "shipment_history"));
        // The route itself now suppresses the original missing business write.
        assertEquals("skipped", send(source(legacy), "legacy-replay", 12));
        assertEquals(0, count(source(legacy), "shipment_history"));

        var safe = root.resolve("transactional");
        initialize(source(safe));
        haltWorker(safe, "before-commit");
        assertEquals(0, count(source(safe), "shipment_receipt"));
        assertEquals(0, count(source(safe), "shipment_history"));

        haltWorker(safe, "after-commit");
        assertEquals(1, count(source(safe), "shipment_receipt"));
        assertEquals(1, count(source(safe), "shipment_history"));
        assertEquals("replay", send(source(safe), "normal", 12));
        assertEquals("conflict", send(source(safe), "normal", 99));
        assertEquals(1, count(source(safe), "shipment_history"));
        try (var c = source(safe).getConnection(); var s = c.createStatement();
             var rs = s.executeQuery("SELECT event_id,units FROM shipment_history")) {
            assertTrue(rs.next());
            assertEquals(EVENT, rs.getString(1));
            assertEquals(12, rs.getInt(2));
            assertFalse(rs.next());
        }
        System.out.println("Abrupt JVM exit: separate JDBC dedup stranded key with zero history.");
        System.out.println("One H2 transaction: before commit zero/zero; after commit one/one, replay and conflict keep 12.");
    }

    private void haltWorker(Path database, String mode) throws Exception {
        String cp = System.getProperty("surefire.test.class.path", System.getProperty("java.class.path"));
        String javaExecutable = Path.of(System.getProperty("java.home"), "bin", "java").toString();
        Path log = root.resolve(mode + ".log");
        Process process = new ProcessBuilder(javaExecutable, "-Djava.io.tmpdir=" + root, "-cp", cp, Worker.class.getName(),
                database.toString(), mode)
                .redirectErrorStream(true).redirectOutput(log.toFile()).start();
        try {
            assertTrue(process.waitFor(90, TimeUnit.SECONDS),
                    () -> "worker did not exit at " + mode);
            assertEquals(HALT_CODE, process.exitValue(), Files.readString(log));
        } finally {
            if (process.isAlive()) {
                process.destroyForcibly();
                assertTrue(process.waitFor(5, TimeUnit.SECONDS));
            }
        }
    }

    public static class Worker {
        public static void main(String[] args) throws Exception {
            send(source(Path.of(args[0])), args[1], 12);
            throw new AssertionError("expected halt at the selected fixture boundary");
        }
    }

    private static JdbcDataSource source(Path db) {
        var source = new JdbcDataSource();
        source.setURL("jdbc:h2:file:" + db.toAbsolutePath() + ";WRITE_DELAY=0");
        source.setUser("sa");
        return source;
    }

    private static void initialize(DataSource source) throws SQLException {
        try (var c = source.getConnection(); var s = c.createStatement()) {
            s.execute("""
                CREATE TABLE shipment_receipt(event_id VARCHAR(100) PRIMARY KEY, units INT NOT NULL);
                CREATE TABLE shipment_history(
                  write_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                  event_id VARCHAR(100) NOT NULL, units INT NOT NULL);
                """);
        }
    }

    private static int count(DataSource source, String fixtureTable) throws SQLException {
        try (var c = source.getConnection(); var s = c.createStatement();
             var rs = s.executeQuery("SELECT COUNT(*) FROM " + fixtureTable)) {
            rs.next();
            return rs.getInt(1);
        }
    }

    private static void append(java.sql.Connection c, String id, int units) throws SQLException {
        try (var insert = c.prepareStatement("INSERT INTO shipment_history(event_id,units) VALUES (?,?)")) {
            insert.setString(1, id);
            insert.setInt(2, units);
            insert.executeUpdate();
        }
    }

    // This processor owns the entire database transaction, not Camel's separate JDBC repository.
    private static String record(DataSource source, String id, int units, String mode) throws SQLException {
        if (units <= 0) throw new IllegalArgumentException("units must be positive");
        try (var c = source.getConnection()) {
            c.setAutoCommit(false);
            try {
                try (var insert = c.prepareStatement("INSERT INTO shipment_receipt VALUES (?,?)")) {
                    insert.setString(1, id);
                    insert.setInt(2, units);
                    insert.executeUpdate();
                } catch (SQLException duplicate) {
                    if (!"23505".equals(duplicate.getSQLState())) throw duplicate;
                    c.rollback();
                    try (var query = c.prepareStatement("SELECT units FROM shipment_receipt WHERE event_id=?")) {
                        query.setString(1, id);
                        try (var row = query.executeQuery()) {
                            if (!row.next()) throw new SQLException("receipt missing after duplicate", duplicate);
                            String answer = row.getInt(1) == units ? "replay" : "conflict";
                            c.commit();
                            return answer;
                        }
                    }
                }
                append(c, id, units);
                if ("before-commit".equals(mode)) Runtime.getRuntime().halt(HALT_CODE);
                c.commit();
                if ("after-commit".equals(mode)) Runtime.getRuntime().halt(HALT_CODE);
                return "applied";
            } catch (SQLException | RuntimeException failure) {
                c.rollback();
                throw failure;
            }
        }
    }

    private static String send(DataSource source, String mode, int units) throws Exception {
        try (var ctx = new DefaultCamelContext()) {
            ctx.addRoutes(new RouteBuilder() {
                @Override
                public void configure() {
                    if (mode.startsWith("legacy")) {
                        var repo = new JdbcMessageIdRepository(source, "shipment-crash");
                        from(INPUT)
                            .idempotentConsumer(header("eventId"), repo)
                                .eager(true).skipDuplicate(true).removeOnFailure(true)
                                .process(exchange -> {
                                    if ("legacy".equals(mode)) Runtime.getRuntime().halt(HALT_CODE);
                                    try (var c = source.getConnection()) {
                                        append(c, exchange.getMessage().getHeader("eventId", String.class),
                                                exchange.getMessage().getBody(Integer.class));
                                    }
                                    exchange.getMessage().setBody("applied");
                                })
                            .end();
                    } else {
                        from(INPUT).process(exchange -> exchange.getMessage().setBody(
                                record(source, exchange.getMessage().getHeader("eventId", String.class),
                                        exchange.getMessage().getBody(Integer.class), mode)));
                    }
                }
            });
            ctx.start();
            try (var producer = ctx.createProducerTemplate()) {
                var response = producer.request(INPUT, exchange -> {
                    exchange.getMessage().setHeader("eventId", EVENT);
                    exchange.getMessage().setBody(units);
                });
                if (response.getException() != null) throw response.getException();
                if (Boolean.TRUE.equals(response.getProperty(ExchangePropertyKey.DUPLICATE_MESSAGE, Boolean.class))) {
                    return "skipped";
                }
                return response.getMessage().getBody(String.class);
            }
        }
    }
}
