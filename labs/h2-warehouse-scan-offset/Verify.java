import java.sql.DriverManager;
import java.sql.Connection;
import java.sql.SQLException;
import java.sql.Types;
import java.time.LocalDateTime;
import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.List;

class Verify {
    static final String DB = "jdbc:h2:mem:warehouse_scan_clock";

    static void check(boolean condition, Object result) {
        if (!condition) throw new AssertionError(result);
    }

    static void insert(Connection con, String id, OffsetDateTime event) throws SQLException {
        try (var ps = con.prepareStatement("INSERT INTO scan VALUES (?,?,?)")) {
            ps.setString(1, id);
            ps.setObject(2, event.toLocalDateTime(), Types.TIMESTAMP);
            ps.setObject(3, event, Types.TIMESTAMP_WITH_TIMEZONE);
            check(ps.executeUpdate() == 1, id);
        }
    }

    record Cursor(OffsetDateTime at, String id) {}

    static Cursor next(Connection con, OffsetDateTime cutoff, Cursor after) throws SQLException {
        var sql = "SELECT scanned_at, id FROM manifest WHERE scanned_at < ?"
            + (after == null ? "" : " AND (scanned_at > ? OR (scanned_at = ? AND id > ?))")
            + " ORDER BY scanned_at, id FETCH FIRST 1 ROW ONLY";
        try (var ps = con.prepareStatement(sql)) {
            ps.setObject(1, cutoff, Types.TIMESTAMP_WITH_TIMEZONE);
            if (after != null) {
                ps.setObject(2, after.at(), Types.TIMESTAMP_WITH_TIMEZONE);
                ps.setObject(3, after.at(), Types.TIMESTAMP_WITH_TIMEZONE);
                ps.setString(4, after.id());
            }
            try (var rs = ps.executeQuery()) {
                return rs.next() ? new Cursor(rs.getObject(1, OffsetDateTime.class), rs.getString(2)) : null;
            }
        }
    }

    static void verifyManifest(Connection writer, Connection reader, OffsetDateTime cutoff)
            throws SQLException {
        try (var schema = writer.createStatement()) {
            schema.execute("CREATE TABLE manifest(id VARCHAR PRIMARY KEY,"
                + " coarse TIMESTAMP WITH TIME ZONE NOT NULL,"
                + " scanned_at TIMESTAMP(9) WITH TIME ZONE NOT NULL)");
        }
        var first = new Cursor(OffsetDateTime.parse("2026-12-08T08:00:00+08:00"), "A");
        var second = new Cursor(OffsetDateTime.parse("2026-12-08T09:00:00+09:00"), "B");
        var last = new Cursor(cutoff.minusNanos(1), "C");
        try (var ps = writer.prepareStatement("INSERT INTO manifest VALUES (?, ?, ?)")) {
            for (var row : List.of(second, new Cursor(cutoff, "D"), last, first)) {
                ps.setString(1, row.id());
                ps.setObject(2, row.at(), Types.TIMESTAMP_WITH_TIMEZONE);
                ps.setObject(3, row.at(), Types.TIMESTAMP_WITH_TIMEZONE);
                check(ps.executeUpdate() == 1, row.id());
            }
        }
        writer.commit();
        try (var ps = reader.prepareStatement("SELECT id, coarse FROM manifest WHERE scanned_at < ?"
                + " AND scanned_at > ?")) {
            ps.setObject(1, cutoff, Types.TIMESTAMP_WITH_TIMEZONE);
            ps.setObject(2, first.at(), Types.TIMESTAMP_WITH_TIMEZONE);
            try (var rs = ps.executeQuery()) {
                check(rs.next() && rs.getString(1).equals("C"), "timestamp-only cursor");
                check(rs.getObject(2, OffsetDateTime.class).isEqual(cutoff), "rounded to cutoff");
                check(!rs.next(), "unexpected additional scan");
            }
        }
        var a = next(reader, cutoff, null);
        check(first.equals(a), a);
        var b = next(reader, cutoff, a);
        check(second.equals(b), b);
        check(second.equals(next(reader, cutoff, a)), "retry after A");
        var c = next(reader, cutoff, b);
        check(last.equals(c), c);
        check(next(reader, cutoff, c) == null, "exclusive cutoff");
        System.out.println("default C rounded to cutoff; timestamp-only after A=[C]");
        System.out.println("nanosecond pages=[A,B,C]; retry after A=B; D excluded");
    }

    public static void main(String[] args) throws SQLException {
        var shanghai = OffsetDateTime.parse("2026-12-08T09:00:00+08:00");
        var tokyo = OffsetDateTime.parse("2026-12-08T09:00:00+09:00");
        try (var writer = DriverManager.getConnection(DB);
             var reader = DriverManager.getConnection(DB);
             var schema = writer.createStatement()) {
            schema.execute("CREATE TABLE scan(id VARCHAR(10) PRIMARY KEY, wall TIMESTAMP,"
                + " happened TIMESTAMP WITH TIME ZONE NOT NULL)");
            writer.setAutoCommit(false);
            insert(writer, "A-sha", shanghai);
            insert(writer, "B-tyo", tokyo);
            writer.commit();
            try (var query = reader.createStatement()) {
                query.execute("SET TIME ZONE '-04:00'");
                var order = new ArrayList<String>();
                try (var rs = query.executeQuery("SELECT id,wall,happened FROM scan ORDER BY happened")) {
                    while (rs.next()) {
                        var id = rs.getString(1);
                        var naive = rs.getObject(2, LocalDateTime.class);
                        var instant = rs.getObject(3, OffsetDateTime.class);
                        check(naive.equals(shanghai.toLocalDateTime()), naive);
                        check(instant.equals(id.equals("A-sha") ? shanghai : tokyo), instant);
                        order.add(id);
                    }
                }
                check(order.equals(List.of("B-tyo", "A-sha")), order);
            }
            var before = OffsetDateTime.parse("2026-12-08T00:30:00Z");
            try (var range = reader.prepareStatement("SELECT id FROM scan WHERE happened < ? ORDER BY id")) {
                range.setObject(1, before, Types.TIMESTAMP_WITH_TIMEZONE);
                try (var marked = range.executeQuery()) {
                    check(marked.next() && marked.getString(1).equals("B-tyo") && !marked.next(),
                        "only Tokyo scan should precede 00:30Z");
                }
            }
            verifyManifest(writer, reader, before);
            System.out.printf("H2 %s; wall_times_both=09:00; ordered=[Tokyo 00:00Z, Shanghai 01:00Z]; "
                + "before_00:30Z=[Tokyo]; read_session=-04:00%n", writer.getMetaData().getDatabaseProductVersion());
        }
    }
}
