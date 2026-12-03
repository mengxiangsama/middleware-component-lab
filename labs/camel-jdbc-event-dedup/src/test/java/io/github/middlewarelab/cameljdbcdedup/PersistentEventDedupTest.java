package io.github.middlewarelab.cameljdbcdedup;

import org.apache.camel.ExchangePropertyKey;
import org.apache.camel.ProducerTemplate;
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
import java.util.ArrayList;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotSame;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

class PersistentEventDedupTest {
    private static final String INPUT = "direct:shipment-events";
    private static final String PROCESSOR_NAME = "shipment-history";
    private static final String PAID_EVENT = "event-101-paid";
    private static final String SHIPPED_EVENT = "event-101-shipped";

    @TempDir
    Path temporaryDirectory;

    @Test
    void skipsAnAlreadyWrittenEventAfterReplacingTheContextAndRepository() throws Exception {
        Path database = temporaryDirectory.resolve("shipments");
        var initialSource = dataSource(database);
        createBusinessTable(initialSource);
        var paid = new OrderStatus(101, "PAID");
        var shipped = new OrderStatus(101, "SHIPPED");
        var firstWrite = new EventRow(PAID_EVENT, 101, "PAID");

        String camelVersion;
        var firstRepository = new JdbcMessageIdRepository(initialSource, PROCESSOR_NAME);
        var firstContext = startContext(initialSource, firstRepository);
        try (firstContext; var producer = firstContext.createProducerTemplate()) {
            camelVersion = firstContext.getVersion();
            assertFalse(send(producer, PAID_EVENT, paid));
        }

        assertTrue(Files.isRegularFile(temporaryDirectory.resolve("shipments.mv.db")),
                "the first context must leave a physical H2 database file");

        var reopenedSource = dataSource(database);
        assertEquals(List.of(firstWrite), history(reopenedSource));
        assertEquals(List.of(PROCESSOR_NAME + ":" + PAID_EVENT), repositoryIds(reopenedSource));

        var reopenedRepository = new JdbcMessageIdRepository(reopenedSource, PROCESSOR_NAME);
        try (var context = startContext(reopenedSource, reopenedRepository);
             var producer = context.createProducerTemplate()) {
            assertNotSame(firstContext, context);
            assertTrue(send(producer, PAID_EVENT, paid), "the replay must be marked as a duplicate");
            assertEquals(List.of(firstWrite), history(reopenedSource), "the replay must not append a row");

            assertFalse(send(producer, SHIPPED_EVENT, shipped), "a new ID for the same order must be delivered");
        }

        var finalHistory = history(reopenedSource);
        var finalKeys = repositoryIds(reopenedSource);
        assertEquals(List.of(firstWrite, new EventRow(SHIPPED_EVENT, 101, "SHIPPED")), finalHistory);
        assertEquals(List.of(PROCESSOR_NAME + ":" + PAID_EVENT, PROCESSOR_NAME + ":" + SHIPPED_EVENT), finalKeys);
        System.out.printf("Camel %s | H2 %s%n", camelVersion, databaseVersion(reopenedSource));
        System.out.printf("Business writes=%d, history=%s, JDBC repository keys=%s%n",
                finalHistory.size(), finalHistory, finalKeys);
    }

    private static DefaultCamelContext startContext(
            DataSource source, JdbcMessageIdRepository repository) throws Exception {
        var context = new DefaultCamelContext();
        try {
            context.addRoutes(new RouteBuilder() {
                @Override
                public void configure() {
                    from(INPUT)
                            .idempotentConsumer(header("eventId"), repository)
                                .eager(true)
                                .skipDuplicate(true)
                                .removeOnFailure(true)
                                .process(exchange -> appendHistory(source,
                                        exchange.getMessage().getHeader("eventId", String.class),
                                        exchange.getMessage().getBody(OrderStatus.class)))
                            .end();
                }
            });
            context.start();
            return context;
        } catch (Exception failure) {
            context.close();
            throw failure;
        }
    }

    private static boolean send(ProducerTemplate producer, String eventId, OrderStatus status) {
        var completed = producer.request(INPUT, exchange -> {
            exchange.getMessage().setHeader("eventId", eventId);
            exchange.getMessage().setBody(status);
        });
        assertNull(completed.getException(), "the synchronous route should complete");
        return Boolean.TRUE.equals(completed.getProperty(ExchangePropertyKey.DUPLICATE_MESSAGE, Boolean.class));
    }

    private static JdbcDataSource dataSource(Path database) {
        var source = new JdbcDataSource();
        source.setURL("jdbc:h2:file:" + database.toAbsolutePath());
        source.setUser("sa");
        return source;
    }

    private static void createBusinessTable(DataSource source) throws SQLException {
        try (var connection = source.getConnection(); var statement = connection.createStatement()) {
            statement.execute("""
                    CREATE TABLE shipment_history (
                        write_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                        event_id VARCHAR(100) NOT NULL,
                        order_id BIGINT NOT NULL,
                        shipment_status VARCHAR(32) NOT NULL
                    )
                    """);
        }
    }

    private static void appendHistory(DataSource source, String eventId, OrderStatus change) throws SQLException {
        try (var connection = source.getConnection();
             var insert = connection.prepareStatement("""
                     INSERT INTO shipment_history (event_id, order_id, shipment_status)
                     VALUES (?, ?, ?)
                     """)) {
            insert.setString(1, eventId);
            insert.setLong(2, change.orderId());
            insert.setString(3, change.status());
            insert.executeUpdate();
        }
    }

    private static List<EventRow> history(DataSource source) throws SQLException {
        try (var connection = source.getConnection();
             var statement = connection.createStatement();
             var rows = statement.executeQuery("""
                     SELECT event_id, order_id, shipment_status FROM shipment_history ORDER BY write_id
                     """)) {
            var history = new ArrayList<EventRow>();
            while (rows.next()) {
                history.add(new EventRow(rows.getString(1), rows.getLong(2), rows.getString(3)));
            }
            return history;
        }
    }

    private static List<String> repositoryIds(DataSource source) throws SQLException {
        try (var connection = source.getConnection();
             var statement = connection.createStatement();
             var rows = statement.executeQuery("""
                     SELECT processorName, messageId FROM CAMEL_MESSAGEPROCESSED ORDER BY processorName, messageId
                     """)) {
            var keys = new ArrayList<String>();
            while (rows.next()) {
                keys.add(rows.getString(1) + ":" + rows.getString(2));
            }
            return keys;
        }
    }

    private static String databaseVersion(DataSource source) throws SQLException {
        try (var connection = source.getConnection()) {
            return connection.getMetaData().getDatabaseProductVersion();
        }
    }

    private record OrderStatus(long orderId, String status) { }

    private record EventRow(String eventId, long orderId, String status) { }
}
