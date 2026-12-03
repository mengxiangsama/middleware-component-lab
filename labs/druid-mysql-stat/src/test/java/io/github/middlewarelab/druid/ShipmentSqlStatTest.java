package io.github.middlewarelab.druid;

import com.alibaba.druid.filter.stat.StatFilter;
import com.alibaba.druid.pool.DruidDataSource;
import com.alibaba.druid.proxy.jdbc.StatementProxy;
import com.alibaba.druid.stat.JdbcSqlStat;
import org.junit.jupiter.api.Test;

import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Statement;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentSqlStatTest {
    private static final String USER = "shipment_lab";
    private static final long SLOW_SQL_MILLIS = 500;

    @Test
    void mergesShipmentLookupsAndCountsSlowStatement() throws SQLException {
        String port = Objects.requireNonNull(System.getenv("DRUID_LAB_PORT"), "Run verify.sh first");
        String password = Objects.requireNonNull(System.getenv("DRUID_LAB_PASSWORD"), "Run verify.sh first");
        String url = "jdbc:mysql://127.0.0.1:" + port
                + "/warehouse?sslMode=DISABLED&allowPublicKeyRetrieval=true&connectTimeout=3000&socketTimeout=5000";
        seedShipments(url, password);

        AtomicInteger slowCalls = new AtomicInteger();
        StatFilter statFilter = new StatFilter() {
            @Override
            protected void handleSlowSql(StatementProxy ignored) {
                slowCalls.incrementAndGet();
            }
        };
        statFilter.setMergeSql(true);
        statFilter.setSlowSqlMillis(SLOW_SQL_MILLIS);
        statFilter.setLogSlowSql(false);

        try (DruidDataSource pool = new DruidDataSource()) {
            pool.setName("shipment-lab");
            pool.setUrl(url);
            pool.setUsername(USER);
            pool.setPassword(password);
            pool.setInitialSize(1);
            pool.setMaxActive(2);
            pool.setMaxWait(3000);
            pool.setProxyFilters(List.of(statFilter));

            assertEquals("READY", readStatus(pool,
                    "select status from shipments where order_id = ? and deleted = 0", 101));
            assertEquals("SHIPPED", readStatus(pool, """
                    SELECT status
                    FROM shipments
                    WHERE order_id = ? AND deleted = 0
                    """, 102));

            Map<String, JdbcSqlStat> lookupStats = pool.getSqlStatMap();
            assertEquals(1, lookupStats.size(), "Both SELECT forms must share one SQL statistics entry");
            JdbcSqlStat lookup = lookupStats.values().iterator().next();
            String template = lookup.getSql().replaceAll("\\s+", " ");
            assertEquals("SELECT status FROM shipments WHERE order_id = ? AND deleted = ?", template);
            assertEquals(2, lookup.getExecuteSuccessCount());
            assertEquals(0, lookup.getErrorCount());
            assertEquals(0, slowCalls.get());

            try (Connection connection = pool.getConnection();
                 Statement statement = connection.createStatement();
                 ResultSet result = statement.executeQuery("SELECT SLEEP(0.75)")) {
                assertTrue(result.next());
                assertEquals(0, result.getInt(1), "MySQL completed the controlled delay");
                assertFalse(result.next());
            }

            Map<String, JdbcSqlStat> allStats = pool.getSqlStatMap();
            assertEquals(2, allStats.size());
            JdbcSqlStat delay = allStats.values().stream()
                    .filter(entry -> entry.getSql().startsWith("SELECT SLEEP("))
                    .findFirst().orElseThrow();
            assertEquals(1, delay.getExecuteSuccessCount());
            assertEquals(0, delay.getErrorCount());
            assertEquals(1, slowCalls.get());
            assertTrue(delay.getExecuteMillisMax() >= SLOW_SQL_MILLIS);
            assertEquals(0, pool.getActiveCount());
            assertEquals(1, pool.getPoolingCount());

            System.out.printf("Shipment lookup normalized SQL: %s%n", template);
            System.out.printf("Lookup executions=%d, delay executions=%d, slow callbacks=%d, delay max=%d ms%n",
                    lookup.getExecuteSuccessCount(), delay.getExecuteSuccessCount(),
                    slowCalls.get(), delay.getExecuteMillisMax());
            System.out.printf("After return: active=%d idle=%d%n", pool.getActiveCount(), pool.getPoolingCount());
        }
    }

    private static void seedShipments(String url, String password) throws SQLException {
        try (Connection connection = DriverManager.getConnection(url, USER, password);
             Statement statement = connection.createStatement()) {
            System.out.println("MySQL " + connection.getMetaData().getDatabaseProductVersion());
            statement.executeUpdate("""
                    CREATE TABLE shipments (
                        order_id BIGINT PRIMARY KEY,
                        status VARCHAR(16) NOT NULL,
                        deleted BOOLEAN NOT NULL DEFAULT FALSE
                    )
                    """);
            statement.executeUpdate("INSERT INTO shipments (order_id, status) VALUES (101, 'READY'), (102, 'SHIPPED')");
        }
    }

    private static String readStatus(DruidDataSource pool, String sql, long orderId) throws SQLException {
        try (Connection connection = pool.getConnection();
             PreparedStatement statement = connection.prepareStatement(sql)) {
            assertEquals(1, pool.getActiveCount());
            statement.setLong(1, orderId);
            try (ResultSet result = statement.executeQuery()) {
                assertTrue(result.next());
                String status = result.getString(1);
                assertFalse(result.next());
                return status;
            }
        }
    }
}
