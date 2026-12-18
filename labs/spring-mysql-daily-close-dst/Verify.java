import java.sql.*;
import java.time.*;
import java.util.*;
import org.springframework.scheduling.support.CronExpression;

class Verify {
    static final ZoneId ZONE = ZoneId.of("Europe/Berlin");
    static final LocalTime SLOT = LocalTime.of(2, 30);
    static final CronExpression CRON = CronExpression.parse("0 30 2 * * *");

    static void require(boolean ok, String message) {
        if (!ok) throw new AssertionError(message);
    }

    static Instant due(LocalDate day) {
        var civil = day.atTime(SLOT);
        var offsets = ZONE.getRules().getValidOffsets(civil);
        // Overlap: choose the first instant. Gap: first valid instant after the gap.
        return offsets.isEmpty() ? ZONE.getRules().getTransition(civil).getInstant()
                : civil.toInstant(offsets.get(0));
    }

    static boolean close(Connection db, LocalDate day, Instant observed) throws SQLException {
        if (observed.isBefore(due(day))) return false;
        try (var ps = db.prepareStatement(
                "INSERT INTO closed_day(warehouse, close_day, total_cents) "
                + "SELECT warehouse, close_day, total_cents FROM signed_input "
                + "WHERE warehouse = 'berlin-7' AND close_day = ?")) {
            ps.setObject(1, day);
            return ps.executeUpdate() == 1;
        } catch (SQLException e) {
            // This fixture has only one unique key, on warehouse and local close date.
            if (e.getErrorCode() == 1062) return false;
            throw e;
        }
    }

    static long number(Statement sql, String query) throws SQLException {
        try (var rs = sql.executeQuery(query)) {
            require(rs.next(), "no result for " + query);
            return rs.getLong(1);
        }
    }

    public static void main(String[] args) throws Exception {
        var oct = LocalDate.parse("2026-10-25");
        var mar = LocalDate.parse("2026-03-29");
        var first = CRON.next(oct.atStartOfDay(ZONE));
        var second = CRON.next(first);
        require(first.toInstant().equals(Instant.parse("2026-10-25T00:30:00Z"))
                && second.toInstant().equals(Instant.parse("2026-10-25T01:30:00Z")),
                "cron did not yield both fall offsets: " + List.of(first, second));
        var afterGap = CRON.next(mar.atStartOfDay(ZONE));
        require(afterGap.toLocalDate().equals(mar.plusDays(1)), "cron should skip gap date");
        require(due(mar).equals(Instant.parse("2026-03-29T01:00:00Z")), "gap due");

        var props = new Properties();
        props.setProperty("user", System.getenv("LAB_USER"));
        props.setProperty("password", System.getenv("LAB_PASSWORD"));
        try (var db = DriverManager.getConnection(System.getenv("LAB_JDBC"), props);
             var sql = db.createStatement()) {
            require(db.getAutoCommit(), "fixture must use autocommit");
            sql.execute("CREATE DATABASE daily_close_fixture");
            sql.execute("USE daily_close_fixture");
            sql.execute("CREATE TABLE signed_input(warehouse varchar(30) NOT NULL, "
                    + "close_day date NOT NULL, total_cents integer NOT NULL, "
                    + "PRIMARY KEY(warehouse, close_day)) ENGINE=InnoDB");
            sql.execute("CREATE TABLE closed_day LIKE signed_input");
            sql.execute("CREATE TABLE naive(trigger_epoch bigint PRIMARY KEY, cents integer NOT NULL) ENGINE=InnoDB");
            sql.execute("INSERT INTO signed_input VALUES ('berlin-7','2026-03-29',1120),('berlin-7','2026-10-25',1345)");
            for (var slot : List.of(first, second)) {
                sql.executeUpdate("INSERT INTO naive VALUES (" + slot.toEpochSecond() + ",1345)");
            }
            require(number(sql, "SELECT SUM(cents) FROM naive") == 2690, "fall control");
            require(close(db, oct, first.toInstant()), "first fall trigger");
            require(!close(db, oct, second.toInstant()), "repeated hour posted twice");
            require(number(sql, "SELECT SUM(total_cents) FROM closed_day") == 1345, "fall ledger");
            System.out.println("fall: two distinct trigger instants -> naive 2690 cents, actual ledger 1345 cents");

            require(!close(db, mar, due(mar).minusSeconds(1)), "early scan posted");
            require(close(db, mar, due(mar)), "due scanner did not cover gap");
            require(!close(db, mar, afterGap.toInstant()), "late replay posted twice");
            require(!close(db, mar.plusDays(1), afterGap.toInstant()), "missing signed input posted");
            require(number(sql, "SELECT COUNT(*) FROM closed_day") == 2
                    && number(sql, "SELECT SUM(total_cents) FROM closed_day") == 2465, "final ledger");
            System.out.println("spring: no 02:30 cron; scan at 03:00 closes 1120 once; next-day replay unchanged");
        }
    }
}
