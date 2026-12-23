import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.sql.*;
import java.util.*;

class ShipmentBatch {
    record Row(String line, String tracking) {}
    static final Row A = new Row("A", "000101");
    static final Row OLD_B = new Row("B", "000042");
    static final Row BAD_B = new Row("B", "999999");
    static final Row C = new Row("C", "000103");
    static final Row D = new Row("D", "000104");

    static void expect(Object actual, Object wanted) {
        if (!Objects.equals(actual, wanted))
            throw new AssertionError("expected " + wanted + ", got " + actual);
    }

    static int[] flush(PreparedStatement ps, int supplier, Row... rows) throws SQLException {
        ps.clearBatch();
        for (Row row : rows) {
            ps.setInt(1, supplier);
            ps.setString(2, row.line());
            ps.setString(3, row.tracking());
            ps.addBatch();
        }
        return ps.executeBatch();
    }

    static List<Row> read(Connection db, int supplier) throws SQLException {
        try (var ps = db.prepareStatement(
                "SELECT order_line,tracking FROM shipment WHERE supplier_id=? ORDER BY order_line")) {
            ps.setInt(1, supplier);
            try (var rs = ps.executeQuery()) {
                var rows = new ArrayList<Row>();
                while (rs.next()) rows.add(new Row(rs.getString(1), rs.getString(2)));
                return rows;
            }
        }
    }

    // Use one connection and one transaction for all flushes of the validated file.
    static void write(Connection db, Connection observer, int supplier, boolean atomic,
                      Row second, boolean success) throws SQLException {
        if (atomic) db.setAutoCommit(false);
        try (var ps = db.prepareStatement(
                "INSERT INTO shipment(supplier_id,order_line,tracking) VALUES (?,?,?)")) {
            flush(ps, supplier, A);
            flush(ps, supplier, second, C);
            if (atomic) {
                if (success) {
                    expect(read(db, supplier), List.of(A, OLD_B, C, D));
                    expect(read(observer, supplier), List.of(OLD_B));
                }
                db.commit();
            }
        } catch (SQLException | RuntimeException | Error ex) {
            if (atomic) {
                try { db.rollback(); }
                catch (SQLException rollback) { ex.addSuppressed(rollback); }
            }
            throw ex;
        }
        // The caller owns and closes this connection; never reset autoCommit after failed rollback.
    }

    static Properties mode(Properties base, boolean stop, boolean rewrite) {
        var props = new Properties();
        props.putAll(base);
        if (stop) props.setProperty("continueBatchOnError", "false");
        if (rewrite) props.setProperty("rewriteBatchedStatements", "true");
        return props;
    }

    static void rejected(String url, Properties settings, Connection obs, int supplier,
                         boolean atomic, List<Row> expected, String counts, String label) throws SQLException {
        try (var db = DriverManager.getConnection(url, settings)) {
            try {
                write(db, obs, supplier, atomic, BAD_B, false);
                throw new AssertionError("duplicate unexpectedly committed");
            } catch (BatchUpdateException e) {
                expect(e.getErrorCode(), 1062);
                expect(e.getSuppressed().length, 0);
                expect(Arrays.toString(e.getUpdateCounts()), counts);
                var rows = read(obs, supplier);
                expect(rows, expected);
                System.out.printf("%s: second flush counts=%s; observer=%s%n",
                                  label, Arrays.toString(e.getUpdateCounts()), rows);
            }
        }
    }

    public static void main(String[] args) throws Exception {
        var password = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8)).readLine();
        if (password == null) throw new IllegalArgumentException("test password required on stdin");
        String url = "jdbc:mysql://127.0.0.1:" + args[0] + "/lab";
        var base = new Properties();
        base.setProperty("user", "shipment_import");
        base.setProperty("password", password);
        base.setProperty("sslMode", "VERIFY_CA");
        base.setProperty("trustCertificateKeyStoreUrl", args[1]);
        base.setProperty("trustCertificateKeyStoreType", "PKCS12");
        base.setProperty("trustCertificateKeyStorePassword", "local-fixture-ca");
        base.setProperty("connectTimeout", "5000");
        base.setProperty("socketTimeout", "5000");
        try (var observer = DriverManager.getConnection(url, base)) {
            System.out.printf("MySQL %s; Connector/J %s; Java %s%n",
                              observer.getMetaData().getDatabaseProductVersion(),
                              observer.getMetaData().getDriverVersion(), Runtime.version());
            rejected(url, base, observer, 1, false, List.of(A, OLD_B, C), "[-3, 1]", "autocommit, default");
            rejected(url, mode(base,true,false), observer, 2, false, List.of(A, OLD_B), "[]",
                     "autocommit, stop on error");
            rejected(url, mode(base,false,true), observer, 3, false, List.of(A, OLD_B), "[-3, -3]",
                     "autocommit, rewritten batch");
            rejected(url, base, observer, 4, true, List.of(OLD_B), "[-3, 1]", "transaction, default");
            rejected(url, mode(base,false,true), observer, 5, true, List.of(OLD_B), "[-3, -3]",
                     "transaction, rewritten batch");
            try (var db = DriverManager.getConnection(url, base)) {
                write(db, observer, 4, true, D, true);
            }
            var sent = read(observer, 4);
            expect(sent, List.of(A, OLD_B, C, D));
            System.out.println("corrected import: 3 new rows visible together after commit; " + sent);
        }
    }
}
