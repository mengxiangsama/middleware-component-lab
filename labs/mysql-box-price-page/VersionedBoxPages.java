import java.math.BigDecimal;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.sql.Types;
import java.util.ArrayList;
import java.util.List;
import java.util.Objects;
import java.util.Properties;

public class VersionedBoxPages {
    record Row(long id, int status, BigDecimal price) {}
    // Typed internal value: expose only a trusted, authenticated encoding or
    // server-side handle to an HTTP client. This example does not implement that adapter.
    record Mark(Long viewer, long generation, Row last) {}
    record Page(String result, long generation, List<Row> rows, Mark next) {}
    interface AfterVersion { void run() throws SQLException; }

    static String listSql;
    static final AfterVersion NO_CHANGE = () -> {};

    static Connection open() throws SQLException {
        var env = System.getenv();
        var p = new Properties();
        p.setProperty("user", "root");
        p.setProperty("password", env.get("LAB_JDBC_PASSWORD"));
        p.setProperty("sslMode", "VERIFY_CA");
        p.setProperty("fallbackToSystemTrustStore", "false");
        p.setProperty("trustCertificateKeyStoreUrl", env.get("LAB_JDBC_TRUST"));
        p.setProperty("trustCertificateKeyStoreType", "PKCS12");
        p.setProperty("trustCertificateKeyStorePassword", env.get("LAB_JDBC_TRUST_PASSWORD"));
        p.setProperty("connectTimeout", "3000");
        p.setProperty("socketTimeout", "8000");
        return DriverManager.getConnection("jdbc:mysql://127.0.0.1:" + env.get("LAB_JDBC_PORT") + "/lab", p);
    }

    static Page page(Long viewer, Mark mark, int isolation, AfterVersion interleave) throws SQLException {
        if (mark != null && !Objects.equals(mark.viewer(), viewer)) {
            return new Page("WRONG_VIEWER", -1, List.of(), null);
        }
        try (var c = open()) {
            c.setTransactionIsolation(isolation);
            c.setReadOnly(true);
            c.setAutoCommit(false);
            try {
                long generation;
                try (var s = c.prepareStatement("SELECT generation FROM listing_generation WHERE scope_id=1");
                     var r = s.executeQuery()) {
                    if (!r.next()) throw new IllegalStateException("listing generation missing");
                    generation = r.getLong(1);
                }
                if (mark != null && mark.generation() != generation) {
                    return new Page("RESTART", generation, List.of(), null);
                }
                interleave.run();
                List<Row> rows = new ArrayList<>();
                Row last = mark == null ? null : mark.last();
                Integer status = last == null ? null : last.status();
                BigDecimal price = last == null ? null : last.price();
                Long id = last == null ? null : last.id();
                try (var s = c.prepareStatement(listSql)) {
                    s.setObject(1, viewer, Types.BIGINT);
                    s.setObject(2, status, Types.TINYINT);
                    s.setObject(3, status, Types.TINYINT);
                    s.setObject(4, status, Types.TINYINT);
                    s.setBigDecimal(5, price);
                    s.setObject(6, status, Types.TINYINT);
                    s.setBigDecimal(7, price);
                    s.setObject(8, id, Types.BIGINT);
                    s.setInt(9, 3);
                    try (var r = s.executeQuery()) {
                        while (r.next()) rows.add(new Row(r.getLong(1), r.getInt(2), r.getBigDecimal(3)));
                    }
                }
                boolean more = rows.size() == 3;
                if (more) rows.removeLast();
                return new Page("OK", generation, List.copyOf(rows),
                        more ? new Mark(viewer, generation, rows.getLast()) : null);
            } finally {
                c.rollback(); // Short read transaction, never kept between requests.
            }
        }
    }

    static void publish(int code, boolean commit) throws SQLException {
        try (var c = open(); var s = c.createStatement()) {
            c.setAutoCommit(false);
            try {
                // Every list-affecting writer must participate. Lock the generation
                // row before changing facts to serialize this example's publishers.
                if (s.executeUpdate("UPDATE listing_generation SET generation=generation+1 WHERE scope_id=1") != 1) {
                    throw new IllegalStateException("listing generation missing");
                }
                if (code == 2) {
                    s.executeUpdate("DELETE FROM visitor_quote WHERE viewer_id=101 AND box_id=11");
                    s.executeUpdate("INSERT INTO visitor_quote VALUES (101,41,2.00)");
                } else {
                    s.executeUpdate("UPDATE visitor_quote SET eligible_price=20 WHERE viewer_id=101 AND box_id=41");
                    s.executeUpdate("INSERT INTO visitor_quote VALUES (101,11,1.00)");
                }
                if (commit) c.commit();
            } finally {
                c.rollback(); // Also covers an interrupted publication before commit.
            }
        }
    }

    static List<Long> ids(Page result) {
        return result.rows().stream().map(Row::id).toList();
    }
    static void check(Object got, Object expected) {
        if (!Objects.equals(got, expected)) throw new AssertionError("expected " + expected + ", got " + got);
    }

    public static void main(String[] args) throws Exception {
        listSql = Files.readString(Path.of(args[0])).replace("%s", "?");
        int rr = Connection.TRANSACTION_REPEATABLE_READ;
        int rc = Connection.TRANSACTION_READ_COMMITTED;
        try (var c = open(); var s = c.createStatement(); var rows = s.executeQuery("SHOW SESSION STATUS LIKE 'Ssl_cipher'")) {
            if (!rows.next() || rows.getString(2).isBlank()) throw new AssertionError("expected TLS");
            check(c.getMetaData().getDatabaseProductVersion(), "8.0.46");
            if (!c.getMetaData().getDriverVersion().contains("8.4.0")) throw new AssertionError("wrong JDBC version");
        }
        Page first = page(101L, null, rr, NO_CHANGE);
        check(ids(first), List.of(11L, 21L));
        check(first.generation(), 1L);
        check(page(102L, first.next(), rr, NO_CHANGE).result(), "WRONG_VIEWER");
        check(page(null, first.next(), rr, NO_CHANGE).result(), "WRONG_VIEWER");
        publish(2, false);
        Page coherent = page(101L, first.next(), rr, () -> publish(2, true));
        check(coherent.generation(), 1L);
        check(ids(coherent), List.of(31L, 41L));
        check(coherent.rows().getLast().price(), new BigDecimal("15.00"));
        Page rejected = page(101L, coherent.next(), rr, NO_CHANGE);
        check(rejected.result(), "RESTART");
        check(rejected.generation(), 2L);
        check(rejected.rows().isEmpty(), true);
        check(rejected.next(), null);
        Page v2 = page(101L, null, rr, NO_CHANGE);
        check(ids(v2), List.of(41L, 21L));
        check(ids(page(null, null, rr, NO_CHANGE)), List.of(21L, 31L));
        Page mixed = page(101L, v2.next(), rc, () -> publish(3, true));
        check(mixed.generation(), 2L);
        check(ids(mixed), List.of(31L, 41L)); // 41 repeated, 11 moved above cursor.
        check(page(101L, v2.next(), rr, NO_CHANGE).result(), "RESTART");
        Page v3 = page(101L, null, rr, NO_CHANGE);
        check(v3.generation(), 3L);
        check(ids(v3), List.of(11L, 21L));
        System.out.println("Connector/J 8.4.0 + MySQL 8.0.46 TLS");
        System.out.println("RR: generation 1 -> [31, 41] at old price despite commit; next request RESTART at 2");
        System.out.println("RC control: generation 2 but rows [31, 41] from generation 3; 41 repeats");
        System.out.println("PASS rollback, viewer scope, no partial page on restart, refresh");
    }
}
