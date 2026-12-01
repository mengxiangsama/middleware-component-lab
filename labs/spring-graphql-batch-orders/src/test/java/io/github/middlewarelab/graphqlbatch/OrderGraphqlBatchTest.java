package io.github.middlewarelab.graphqlbatch;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.List;

import org.junit.jupiter.api.Test;
import org.skyscreamer.jsonassert.JSONAssert;
import org.skyscreamer.jsonassert.JSONCompareMode;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.jdbc.core.JdbcTemplate;

import static org.junit.jupiter.api.Assertions.assertEquals;

@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = "server.address=127.0.0.1")
class OrderGraphqlBatchTest {
    private static final String WAREHOUSE_SQL = "SELECT id, name FROM warehouse WHERE id IN (?, ?)";
    private static final String ORDERS_WITH_WAREHOUSES = """
            {"data":{"orders":[
              {"id":"101","warehouse":{"id":"7","name":"North Hub"}},
              {"id":"102","warehouse":{"id":"7","name":"North Hub"}},
              {"id":"103","warehouse":{"id":"9","name":"South Hub"}}
            ]}}
            """;

    @LocalServerPort
    private int port;

    @Autowired
    private JdbcTemplate database;

    private final HttpClient http = HttpClient.newBuilder()
            .connectTimeout(Duration.ofSeconds(5))
            .build();

    @Test
    void loadsDistinctWarehouseIdsOncePerRequestOnlyWhenSelected() throws Exception {
        database.execute("SET QUERY_STATISTICS TRUE");

        assertGraphql("{ orders { id } }", """
                {"data":{"orders":[{"id":"101"},{"id":"102"},{"id":"103"}]}}
                """);
        assertEquals(List.of(), warehouseQueries());

        assertGraphql("{ orders { id warehouse { id name } } }", ORDERS_WITH_WAREHOUSES);
        assertEquals(List.of(new QueryCount(WAREHOUSE_SQL, 1)), warehouseQueries());

        assertGraphql("{ orders { id warehouse { id name } } }", ORDERS_WITH_WAREHOUSES);
        assertEquals(List.of(new QueryCount(WAREHOUSE_SQL, 2)), warehouseQueries());
        System.out.println("Warehouse SQL executions: orders only=0, nested warehouses=1, repeated request=2 total");
    }

    private void assertGraphql(String query, String expected) throws Exception {
        var request = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + "/graphql"))
                .timeout(Duration.ofSeconds(5))
                .header("Content-Type", "application/json")
                .header("Accept", "application/graphql-response+json")
                .POST(HttpRequest.BodyPublishers.ofString("{\"query\":\"" + query + "\"}"))
                .build();
        var response = http.send(request, HttpResponse.BodyHandlers.ofString());
        assertEquals(200, response.statusCode(), response.body());
        JSONAssert.assertEquals(expected, response.body(), JSONCompareMode.STRICT);
    }

    private List<QueryCount> warehouseQueries() {
        return database.query("""
                SELECT SQL_STATEMENT, EXECUTION_COUNT
                FROM INFORMATION_SCHEMA.QUERY_STATISTICS
                WHERE UPPER(SQL_STATEMENT) LIKE ?
                """, (rows, rowNum) -> new QueryCount(rows.getString(1), rows.getLong(2)),
                "SELECT%FROM WAREHOUSE%");
    }

    private record QueryCount(String sql, long executions) {}
}
