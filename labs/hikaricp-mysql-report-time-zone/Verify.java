import com.zaxxer.hikari.HikariConfig;
import com.zaxxer.hikari.HikariDataSource;
import java.sql.*;
import java.time.LocalDate;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.util.Objects;

class Verify {
    record Report(int count, int cents, String ids) {}
    static final LocalDate DAY = LocalDate.parse("2026-12-22");
    static final ZoneId BUSINESS = ZoneId.of("Asia/Shanghai");
    static final Report EXPECTED = new Report(2, 130, "2,3");

    static HikariDataSource pool(String url, String init) {
        var cfg = new HikariConfig();
        cfg.setJdbcUrl(url);
        cfg.setUsername("root");
        cfg.setPassword(System.getenv("LAB_MYSQL_PASSWORD"));
        cfg.setMaximumPoolSize(1);
        cfg.setConnectionInitSql(init);
        return new HikariDataSource(cfg);
    }

    static String scalar(Connection c, String sql) throws SQLException {
        try (var s = c.createStatement(); var rs = s.executeQuery(sql)) {
            if (!rs.next()) throw new SQLException("missing result");
            return rs.getString(1);
        }
    }

    static void eq(Object actual, Object expected) {
        if (!Objects.equals(actual, expected))
            throw new AssertionError("expected " + expected + "; got " + actual);
    }

    static Report report(Connection c, String start, String end) throws SQLException {
        try (var ps = c.prepareStatement("""
                SELECT count(*), coalesce(sum(cents),0), group_concat(id ORDER BY id) FROM payment
                WHERE paid_at >= ? AND paid_at < ?
                """)) {
            ps.setString(1, start);
            ps.setString(2, end);
            try (var rs = ps.executeQuery()) {
                if (!rs.next()) throw new SQLException("missing aggregate");
                return new Report(rs.getInt(1), rs.getInt(2), rs.getString(3));
            }
        }
    }

    static Report checkedUtcReport(Connection c) throws SQLException {
        if (!"+00:00".equals(scalar(c, "SELECT @@session.time_zone")))
            throw new SQLException("report requires UTC session");
        return report(c, utcBoundary(DAY), utcBoundary(DAY.plusDays(1)));
    }

    static String utcBoundary(LocalDate date) {
        return date.atStartOfDay(BUSINESS).withZoneSameInstant(ZoneOffset.UTC)
            .toLocalDateTime().toString().replace('T', ' ');
    }

    static void legacyExport(Connection c) throws SQLException {
        c.setAutoCommit(false);
        try (var s = c.createStatement()) {
            s.execute("SET SESSION time_zone = '+08:00'");
            s.executeUpdate("INSERT INTO payment VALUES (5,'2026-12-22 12:00:00',999)");
        } finally {
            c.rollback();
        }
    }

    public static void main(String[] args) throws Exception {
        final String zone = "SELECT @@session.time_zone";
        final String id = "SELECT CONNECTION_ID()";
        try (var shared = pool(args[0], "SET SESSION time_zone = '+00:00'")) {
            String original;
            try (var c = shared.getConnection()) {
                original = scalar(c, id);
                eq(checkedUtcReport(c), EXPECTED);
                legacyExport(c);
            }
            try (var c = shared.getConnection()) {
                eq(scalar(c, id), original);
                eq(c.getAutoCommit(), true);
                eq(scalar(c, "SELECT count(*) FROM payment"), "4");
                eq(scalar(c, zone), "+08:00");
                var wrong = report(c, utcBoundary(DAY), utcBoundary(DAY.plusDays(1)));
                eq(wrong, new Report(2, 100, "1,2"));
                try {
                    checkedUtcReport(c);
                    throw new AssertionError("dirty connection accepted");
                } catch (SQLException expected) {
                    eq(expected.getMessage(), "report requires UTC session");
                }
                System.out.println("shared: same session, rolled back row 5; 130 -> 100 cents; guard rejects");
            }
        }
        try (var utc = pool(args[0], "SET SESSION time_zone = '+00:00'");
             var export = pool(args[0], "SET SESSION time_zone = '+08:00'")) {
            String reportId;
            try (var c = utc.getConnection()) {
                reportId = scalar(c, id);
                eq(checkedUtcReport(c), EXPECTED);
            }
            try (var c = export.getConnection()) {
                eq(scalar(c, zone), "+08:00");
                if (reportId.equals(scalar(c, id))) throw new AssertionError("same physical session");
                legacyExport(c);
            }
            try (var c = utc.getConnection()) {
                eq(scalar(c, id), reportId);
                eq(checkedUtcReport(c), EXPECTED);
                System.out.println("separate pools: UTC report 130 cents before/after export");
            }
        }
    }
}
