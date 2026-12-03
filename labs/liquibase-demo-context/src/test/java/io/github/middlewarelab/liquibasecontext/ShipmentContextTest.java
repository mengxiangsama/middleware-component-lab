package io.github.middlewarelab.liquibasecontext;

import liquibase.Contexts;
import liquibase.LabelExpression;
import liquibase.Liquibase;
import liquibase.database.DatabaseFactory;
import liquibase.database.jvm.JdbcConnection;
import liquibase.resource.ClassLoaderResourceAccessor;
import org.junit.jupiter.api.Test;

import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentContextTest {
    @Test
    void createsTheTableAndSeedsOnlyAfterTheDemoContextIsExplicit() throws Exception {
        String url = "jdbc:h2:mem:explicit-demo-shipments";
        try (Connection database = DriverManager.getConnection(url)) {
            apply(url, new Contexts());
            assertEquals(0, count(database, "SELECT COUNT(*) FROM shipment"));
            assertEquals(1, count(database, "SELECT COUNT(*) FROM DATABASECHANGELOG"));

            apply(url, new Contexts("demo"));
            assertEquals(1, count(database,
                    "SELECT COUNT(*) FROM shipment WHERE id = 81001 AND status = 'PENDING_PICKUP'"));
            assertEquals(1, count(database,
                    "SELECT COUNT(*) FROM DATABASECHANGELOG WHERE ID = 'seed-demo-shipment'"));

            apply(url, new Contexts("demo"));
            assertEquals(1, count(database, "SELECT COUNT(*) FROM shipment"));
            assertEquals(2, count(database, "SELECT COUNT(*) FROM DATABASECHANGELOG"));
            System.out.println("No context: 0 shipments. Explicit demo after two updates: 1 shipment.");
        }
    }

    @Test
    void appliesSchemaWithoutDemoDataInAnExplicitProductionContext() throws Exception {
        String url = "jdbc:h2:mem:production-shipments";
        try (Connection database = DriverManager.getConnection(url)) {
            apply(url, new Contexts("production"));
            assertEquals(0, count(database, "SELECT COUNT(*) FROM shipment"));
            assertEquals(1, count(database,
                    "SELECT COUNT(*) FROM DATABASECHANGELOG WHERE ID = 'create-shipment'"));
            assertEquals(0, count(database,
                    "SELECT COUNT(*) FROM DATABASECHANGELOG WHERE ID = 'seed-demo-shipment'"));
        }
    }

    private static void apply(String url, Contexts contexts) throws Exception {
        try (Connection connection = DriverManager.getConnection(url)) {
            var database = DatabaseFactory.getInstance()
                    .findCorrectDatabaseImplementation(new JdbcConnection(connection));
            try (var liquibase = new Liquibase("shipment-changelog.xml",
                    new ClassLoaderResourceAccessor(), database)) {
                liquibase.update(contexts, new LabelExpression());
            }
        }
    }

    private static int count(Connection connection, String sql) throws SQLException {
        try (var statement = connection.createStatement();
             var rows = statement.executeQuery(sql)) {
            assertTrue(rows.next());
            return rows.getInt(1);
        }
    }
}
