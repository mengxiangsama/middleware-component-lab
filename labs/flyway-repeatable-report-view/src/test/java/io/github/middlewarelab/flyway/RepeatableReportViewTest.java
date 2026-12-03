package io.github.middlewarelab.flyway;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import org.flywaydb.core.Flyway;
import org.flywaydb.core.api.MigrationInfo;
import org.flywaydb.core.api.MigrationState;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import static java.nio.file.StandardCopyOption.REPLACE_EXISTING;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

class RepeatableReportViewTest {
    private static final String V1 = "V1__create_shipment_table.sql";
    private static final String V2 = "V2__seed_shipment_orders.sql";
    private static final String VIEW = "R__shipment_report.sql";
    private static final String VIEW_DISPATCHED = "shipment_report_dispatched_only.sql";

    @TempDir
    Path workspace;

    @Test
    void replaysTheViewOnlyWhenItsChecksumChanges() throws Exception {
        String jdbcUrl = "jdbc:h2:file:" + workspace.resolve("shipments");
        Path migrations = Files.createDirectory(workspace.resolve("migrations"));
        copyFixture(V1, migrations.resolve(V1));
        copyFixture(V2, migrations.resolve(V2));
        copyFixture(VIEW, migrations.resolve(VIEW));

        assertMigrations(3, migrationTool(jdbcUrl, migrations));
        List<HistoryRow> before = history(jdbcUrl);
        assertEquals(List.of(V1, V2, VIEW), before.stream().map(HistoryRow::script).toList());
        assertEquals(List.of("1", "2"), before.subList(0, 2).stream().map(HistoryRow::version).toList());
        assertNull(before.get(2).version());
        assertTrue(before.stream().allMatch(HistoryRow::success));
        List<Shipment> seed = shipments(jdbcUrl);
        assertEquals(List.of(new Shipment(101, "east", "DISPATCHED", 4), new Shipment(102, "east", "PENDING", 3),
                new Shipment(103, "west", "DISPATCHED", 6), new Shipment(104, "west", "CANCELED", 10)), seed);
        Map<String, Integer> originalView = report(jdbcUrl);
        assertEquals(Map.of("east", 7, "west", 16), originalView);
        System.out.println("Initial migrate applied V1, V2 and R; report=" + originalView);

        assertMigrations(0, migrationTool(jdbcUrl, migrations));
        assertEquals(before, history(jdbcUrl));
        assertEquals(originalView, report(jdbcUrl));
        System.out.println("Unchanged migrations applied 0 scripts; history and report are the same.");

        copyFixture(VIEW_DISPATCHED, migrations.resolve(VIEW));
        Flyway updated = migrationTool(jdbcUrl, migrations);
        assertMigrations(1, updated);
        List<HistoryRow> after = history(jdbcUrl);
        assertEquals(4, after.size());
        assertEquals(before, after.subList(0, 3), "existing versioned and repeatable history must stay intact");
        HistoryRow replacement = after.get(3);
        assertEquals(VIEW, replacement.script());
        assertNull(replacement.version());
        assertTrue(replacement.success());
        assertNotEquals(before.get(2).checksum(), replacement.checksum());
        assertEquals(seed, shipments(jdbcUrl));
        Map<String, Integer> updatedView = report(jdbcUrl);
        assertEquals(Map.of("east", 4, "west", 6), updatedView);
        System.out.printf("Changed R only: applied 1 script, checksum %d → %d, report=%s; same V1/V2 history and 4 source rows.%n",
                before.get(2).checksum(), replacement.checksum(), updatedView);

        List<MigrationState> statuses = Arrays.stream(updated.info().all())
                .filter(info -> VIEW.equals(info.getScript())).map(MigrationInfo::getState).toList();
        assertEquals(2, statuses.size());
        assertEquals(Set.of(MigrationState.SUPERSEDED, MigrationState.SUCCESS), Set.copyOf(statuses));
        assertMigrations(0, migrationTool(jdbcUrl, migrations));
        assertEquals(after, history(jdbcUrl));
        assertEquals(updatedView, report(jdbcUrl));
        System.out.println("Flyway info: prior R is Superseded and current R is Success; another unchanged run applied 0.");
    }

    private static Flyway migrationTool(String jdbcUrl, Path migrations) {
        return Flyway.configure().dataSource(jdbcUrl, "sa", "")
                .locations("filesystem:" + migrations).validateOnMigrate(true).load();
    }

    private static void copyFixture(String name, Path destination) throws IOException {
        try (var fixture = Objects.requireNonNull(RepeatableReportViewTest.class.getResourceAsStream("/report-view/" + name), name)) {
            Files.copy(fixture, destination, REPLACE_EXISTING);
        }
    }

    private static void assertMigrations(int expected, Flyway flyway) {
        var result = flyway.migrate();
        assertTrue(result.success);
        assertEquals(expected, result.migrationsExecuted);
    }

    private static List<HistoryRow> history(String jdbcUrl) throws SQLException {
        try (var connection = DriverManager.getConnection(jdbcUrl, "sa", "");
             var query = connection.createStatement();
             var rows = query.executeQuery("""
                     SELECT "installed_rank", "version", "script", "checksum", "success"
                     FROM "flyway_schema_history" WHERE "type" = 'SQL' ORDER BY "installed_rank"
                     """)) {
            List<HistoryRow> result = new ArrayList<>();
            while (rows.next()) {
                result.add(new HistoryRow(rows.getInt(1), rows.getString(2), rows.getString(3), rows.getInt(4), rows.getBoolean(5)));
            }
            return result;
        }
    }

    private static List<Shipment> shipments(String jdbcUrl) throws SQLException {
        try (var connection = DriverManager.getConnection(jdbcUrl, "sa", "");
             var query = connection.createStatement();
             var rows = query.executeQuery("SELECT id, warehouse, status, units FROM shipment_order ORDER BY id")) {
            List<Shipment> result = new ArrayList<>();
            while (rows.next()) {
                result.add(new Shipment(rows.getLong(1), rows.getString(2), rows.getString(3), rows.getInt(4)));
            }
            return result;
        }
    }

    private static Map<String, Integer> report(String jdbcUrl) throws SQLException {
        try (var connection = DriverManager.getConnection(jdbcUrl, "sa", "");
             var query = connection.createStatement();
             var rows = query.executeQuery("SELECT warehouse, reported_units FROM shipment_report ORDER BY warehouse")) {
            Map<String, Integer> result = new LinkedHashMap<>();
            while (rows.next()) {
                result.put(rows.getString(1), rows.getInt(2));
            }
            return result;
        }
    }

    private record HistoryRow(int rank, String version, String script, int checksum, boolean success) { }

    private record Shipment(long id, String warehouse, String status, int units) { }
}
