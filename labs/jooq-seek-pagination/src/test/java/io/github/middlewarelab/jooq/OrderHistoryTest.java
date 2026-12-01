package io.github.middlewarelab.jooq;

import org.h2.tools.RunScript;
import org.jooq.DSLContext;
import org.jooq.SQLDialect;
import org.jooq.impl.DSL;
import org.junit.jupiter.api.Test;

import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.sql.Connection;
import java.sql.DriverManager;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.UUID;

import static io.github.middlewarelab.jooq.OrderHistory.CREATED_AT;
import static io.github.middlewarelab.jooq.OrderHistory.ID;
import static io.github.middlewarelab.jooq.OrderHistory.ORDERS;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class OrderHistoryTest {
    private static final OffsetDateTime BASE_TIME = OffsetDateTime.parse("2026-12-01T02:00:00Z");

    @Test
    void seekAvoidsRepeatingBoundaryOrderWhenANewerOrderArrives() throws Exception {
        String url = newDatabaseUrl();
        try (Connection reader = DriverManager.getConnection(url);
             Connection writer = DriverManager.getConnection(url)) {
            initialize(reader);
            DSLContext writeDatabase = DSL.using(writer, SQLDialect.H2);
            insertOrder(writeDatabase, 105, BASE_TIME.plusMinutes(2));
            insertOrder(writeDatabase, 104, BASE_TIME.plusMinutes(1));
            insertOrder(writeDatabase, 103, BASE_TIME.plusMinutes(1));
            insertOrder(writeDatabase, 102, BASE_TIME);
            insertOrder(writeDatabase, 101, BASE_TIME.minusMinutes(1));

            DSLContext readDatabase = DSL.using(reader, SQLDialect.H2);
            OrderHistory history = new OrderHistory(readDatabase);
            var first = history.firstPage(2);
            assertEquals(List.of(105L, 104L), ids(first));

            insertOrder(writeDatabase, 106, BASE_TIME.plusMinutes(3));
            assertEquals(List.of(106L, 105L), ids(history.firstPage(2)));

            List<Long> offsetPage = readDatabase.select(ID)
                    .from(ORDERS)
                    .orderBy(CREATED_AT.desc(), ID.desc())
                    .limit(2)
                    .offset(2)
                    .fetch(ID);
            assertEquals(List.of(104L, 103L), offsetPage);

            var second = history.pageAfter(first.getLast(), 2);
            assertEquals(List.of(103L, 102L), ids(second));
            var third = history.pageAfter(second.getLast(), 2);
            assertEquals(List.of(101L), ids(third));
            assertTrue(history.pageAfter(third.getLast(), 2).isEmpty());
            System.out.printf("first=%s, offset page 2=%s, seek page 2=%s, seek page 3=%s%n",
                    ids(first), offsetPage, ids(second), ids(third));
        }
    }

    @Test
    void advancesOneOrderAtATimeAcrossATimestampTie() throws Exception {
        try (Connection connection = DriverManager.getConnection(newDatabaseUrl())) {
            initialize(connection);
            DSLContext database = DSL.using(connection, SQLDialect.H2);
            insertOrder(database, 3, BASE_TIME);
            insertOrder(database, 2, BASE_TIME);
            insertOrder(database, 1, BASE_TIME.minusMinutes(1));

            OrderHistory history = new OrderHistory(database);
            var first = history.firstPage(1);
            assertEquals(List.of(3L), ids(first));

            var second = history.pageAfter(first.getLast(), 1);
            assertEquals(List.of(2L), ids(second));
            assertEquals(first.getLast().createdAt(), second.getLast().createdAt());

            var third = history.pageAfter(second.getLast(), 1);
            assertEquals(List.of(1L), ids(third));
            System.out.printf("timestamp tie traversal=%s -> %s -> %s%n", ids(first), ids(second), ids(third));
        }
    }

    private static String newDatabaseUrl() {
        return "jdbc:h2:mem:seek-" + UUID.randomUUID();
    }

    private static void initialize(Connection connection) throws Exception {
        try (var input = OrderHistoryTest.class.getResourceAsStream("/schema.sql");
             var reader = new InputStreamReader(input, StandardCharsets.UTF_8)) {
            RunScript.execute(connection, reader);
        }
    }

    private static void insertOrder(DSLContext database, long id, OffsetDateTime createdAt) {
        database.insertInto(ORDERS, ID, CREATED_AT)
                .values(id, createdAt)
                .execute();
    }

    private static List<Long> ids(List<OrderHistory.OrderSummary> orders) {
        return orders.stream().map(OrderHistory.OrderSummary::id).toList();
    }
}
