import java.sql.*;
import java.time.*;
import java.util.Objects;

class Verify {
    static final ZoneId BUSINESS = ZoneId.of("Asia/Shanghai");
    static final LocalDate REPORT_DAY = LocalDate.parse("2026-12-02");
    static final Instant BEGIN = REPORT_DAY.atStartOfDay(BUSINESS).toInstant();
    static final Instant END = REPORT_DAY.plusDays(1).atStartOfDay(BUSINESS).toInstant();

    static void equal(Object actual, Object expected) {
        if (!Objects.equals(actual, expected)) throw new AssertionError(actual + " != " + expected);
    }

    static Connection open(boolean force) throws SQLException {
        // Percent-encode the leading plus, otherwise URL parsing treats it as a space.
        return DriverManager.getConnection(System.getenv("LAB_JDBC")
                + "&connectionTimeZone=%2B00:00&preserveInstants=true&forceConnectionTimeZoneToSession=" + force,
                System.getenv("LAB_USER"), System.getenv("LAB_PASSWORD"));
    }

    static String sessionZone(Connection db) throws SQLException {
        try (var s = db.createStatement(); var r = s.executeQuery("SELECT @@session.time_zone")) {
            if (!r.next()) throw new SQLException("missing session time zone");
            return r.getString(1);
        }
    }

    static void insert(Connection db, String mode, int id, Instant when, int cents) throws SQLException {
        try (var p = db.prepareStatement("INSERT INTO jdbc_sales.payment VALUES (?,?,?,?)")) {
            p.setString(1, mode);
            p.setInt(2, id);
            p.setTimestamp(3, Timestamp.from(when));
            p.setInt(4, cents);
            equal(p.executeUpdate(), 1);
        }
    }

    static Instant read(Connection db, String mode, int id) throws SQLException {
        try (var p = db.prepareStatement("SELECT paid_at FROM jdbc_sales.payment WHERE mode=? AND id=?")) {
            p.setString(1, mode);
            p.setInt(2, id);
            try (var r = p.executeQuery()) {
                if (!r.next()) throw new SQLException("missing payment");
                return r.getTimestamp(1).toInstant();
            }
        }
    }

    static int tally(Connection db, String mode, Instant start, Instant end) throws SQLException {
        try (var p = db.prepareStatement("SELECT COALESCE(SUM(cents),0) FROM jdbc_sales.payment "
                + "WHERE mode=? AND paid_at >= ? AND paid_at < ?")) {
            p.setString(1, mode);
            p.setTimestamp(2, Timestamp.from(start));
            p.setTimestamp(3, Timestamp.from(end));
            try (var r = p.executeQuery()) {
                if (!r.next()) throw new SQLException("missing total");
                return r.getInt(1);
            }
        }
    }

    public static void main(String[] args) throws Exception {
        try (var wrong = open(false); var utc = open(true)) {
            equal(sessionZone(wrong), "+08:00");
            // Connector/J may render the fixed zero offset in either canonical form.
            if (!sessionZone(utc).matches("^\\+0?0:00$")) {
                throw new AssertionError("unexpected forced time zone: " + sessionZone(utc));
            }
            try (var ddl = utc.createStatement()) {
                ddl.execute("CREATE DATABASE jdbc_sales");
                ddl.execute("CREATE TABLE jdbc_sales.payment(mode varchar(8), id integer,"
                        + " paid_at timestamp(3) NOT NULL, cents integer NOT NULL, PRIMARY KEY(mode,id),"
                        + " KEY(mode,paid_at)) ENGINE=InnoDB");
            }
            insert(wrong, "wrong", 1, BEGIN, 1250);
            equal(read(wrong, "wrong", 1), BEGIN);
            equal(read(utc, "wrong", 1), BEGIN.minusSeconds(8 * 3600));
            equal(tally(utc, "wrong", BEGIN, END), 0);
            equal(tally(utc, "wrong", BEGIN.minusSeconds(86400), BEGIN), 1250);
            System.out.println("misaligned round-trip looks correct; independent UTC reader puts 1250 cents in yesterday");

            insert(utc, "correct", 1, BEGIN, 1250);
            insert(utc, "correct", 2, BEGIN.minusMillis(1), 70);
            insert(utc, "correct", 3, END, 90);
            equal(read(utc, "correct", 1), BEGIN);
            equal(read(utc, "correct", 2), BEGIN.minusMillis(1));
            equal(tally(utc, "correct", BEGIN, END), 1250);
            equal(tally(utc, "correct", BEGIN.minusSeconds(86400), BEGIN), 70);
            equal(tally(utc, "correct", END, END.plusSeconds(86400)), 90);
            System.out.println("aligned session: previous/current/next day totals are 70/1250/90 cents");
        }
    }
}
