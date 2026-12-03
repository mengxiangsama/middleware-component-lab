package io.github.middlewarelab.sharding;

import org.apache.shardingsphere.driver.api.yaml.YamlShardingSphereDataSourceFactory;
import org.apache.shardingsphere.driver.jdbc.core.datasource.ShardingSphereDataSource;
import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.List;
import java.util.Properties;

import static java.nio.charset.StandardCharsets.UTF_8;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;

class OrderRoutingTest {
    private static final String FIND_BY_ID =
            "SELECT order_id, order_status FROM t_order WHERE order_id = ?";
    private static final String FIND_BY_STATUS =
            "SELECT order_id, order_status FROM t_order WHERE order_status = ? ORDER BY order_id";
    private static final Order ODD = new Order(1001, "NEW");
    private static final Order EVEN = new Order(1002, "NEW");

    @Test
    void routesWritesAndKeyedLookupsAndMergesStatusLookup() throws Exception {
        int port = Integer.parseInt(required("MCL_ORDERS_MYSQL_PORT"));
        String password = required("MCL_ORDERS_MYSQL_PASSWORD");
        String url = "jdbc:mysql://127.0.0.1:" + port + "/order_lab"
                + "?sslMode=DISABLED&allowPublicKeyRetrieval=true&useServerPrepStmts=false";

        try (var sharding = (ShardingSphereDataSource) YamlShardingSphereDataSourceFactory
                     .createDataSource(configuration(url, password));
             var logical = sharding.getConnection()) {
            try (var insert = logical.prepareStatement(
                    "INSERT INTO t_order (order_id, order_status) VALUES (?, ?)")) {
                for (Order order : List.of(ODD, EVEN)) {
                    insert.setLong(1, order.id());
                    insert.setString(2, order.status());
                    assertEquals(1, insert.executeUpdate());
                }
            }

            try (var byId = logical.prepareStatement(FIND_BY_ID)) {
                byId.setLong(1, ODD.id());
                assertEquals(List.of(ODD), query(byId));
                byId.setLong(1, EVEN.id());
                assertEquals(List.of(EVEN), query(byId));
            }
            try (var byStatus = logical.prepareStatement(FIND_BY_STATUS)) {
                byStatus.setString(1, "NEW");
                assertEquals(List.of(ODD, EVEN), query(byStatus));
            }
        }

        var properties = new Properties();
        properties.setProperty("user", "order_lab");
        properties.setProperty("password", password);
        try (Connection physical = DriverManager.getConnection(url, properties)) {
            assertEquals(List.of(EVEN), readShard(physical, "t_order_0"));
            assertEquals(List.of(ODD), readShard(physical, "t_order_1"));
        }
        System.out.println("Physical placement: t_order_0 -> 1002, t_order_1 -> 1001");
        System.out.println("Logical status query returned both NEW orders in order_id order.");
    }

    private static List<Order> readShard(Connection connection, String table) throws SQLException {
        try (var statement = connection.createStatement();
             var result = statement.executeQuery("SELECT * FROM " + table + " ORDER BY order_id")) {
            return orders(result);
        }
    }

    private static List<Order> query(PreparedStatement statement) throws SQLException {
        try (var result = statement.executeQuery()) {
            return orders(result);
        }
    }

    private static List<Order> orders(ResultSet result) throws SQLException {
        var orders = new ArrayList<Order>();
        while (result.next()) {
            orders.add(new Order(result.getLong("order_id"), result.getString("order_status")));
        }
        return orders;
    }

    private static byte[] configuration(String url, String password) throws IOException {
        try (var yaml = OrderRoutingTest.class.getResourceAsStream("/sharding.yaml")) {
            assertNotNull(yaml);
            return new String(yaml.readAllBytes(), UTF_8)
                    .replace("__MYSQL_URL__", url)
                    .replace("__MYSQL_PASSWORD__", password)
                    .getBytes(UTF_8);
        }
    }

    private static String required(String name) {
        String value = System.getenv(name);
        if (value == null || value.isBlank()) {
            throw new IllegalStateException("Run the lab's verify.py to set " + name);
        }
        return value;
    }

    private record Order(long id, String status) {}
}
