import java.sql.*;
import java.util.Objects;
import java.util.Properties;

class VerifyTrackingJdbc {
    static Connection open(boolean changed) throws SQLException {
        var p = new Properties();
        p.setProperty("user", "root");
        p.setProperty("password", System.getenv("LAB_JDBC_PASSWORD"));
        p.setProperty("sslMode", "VERIFY_CA");
        p.setProperty("trustCertificateKeyStoreUrl", System.getenv("LAB_JDBC_TRUST"));
        p.setProperty("trustCertificateKeyStoreType", "PKCS12");
        p.setProperty("trustCertificateKeyStorePassword", System.getenv("LAB_JDBC_TRUST_PASSWORD"));
        p.setProperty("useAffectedRows", Boolean.toString(changed));
        p.setProperty("connectTimeout", "2500");
        p.setProperty("socketTimeout", "8000");
        return DriverManager.getConnection(
                "jdbc:mysql://127.0.0.1:" + System.getenv("LAB_JDBC_PORT") + "/", p);
    }

    static PreparedStatement query(Connection c, String sql, Object... values) throws SQLException {
        var stmt = c.prepareStatement(sql);
        for (int i = 0; i < values.length; i++) {
            if (values[i] == null) stmt.setNull(i + 1, Types.VARCHAR);
            else stmt.setObject(i + 1, values[i]);
        }
        return stmt;
    }

    static int write(Connection c, String sql, Object... values) throws SQLException {
        try (var q = query(c, sql, values)) { return q.executeUpdate(); }
    }

    static void expect(Object got, Object want) {
        if (!Objects.equals(got, want)) throw new AssertionError(got + " != " + want);
    }

    record Stored(int revision, String tracking) {}

    static Stored read(Connection c, int shop, boolean lock) throws SQLException {
        try (var q = query(c, "SELECT revision,tracking FROM shipment WHERE shop_id=? AND shipment_id=42"
                + (lock ? " FOR UPDATE" : ""), shop); var rows = q.executeQuery()) {
            if (!rows.next()) throw new SQLException("unknown shipment");
            return new Stored(rows.getInt(1), rows.getString(2));
        }
    }

    static String apply(Connection c, int shop, int revision, String tracking) throws SQLException {
        // Only invoke for an explicit field update. Omitted fields never become null writes.
        c.setAutoCommit(false);
        try {
            var old = read(c, shop, true);
            String result;
            if (revision < old.revision()) {
                result = "STALE";
            } else if (revision == old.revision()) {
                result = Objects.equals(old.tracking(), tracking) ? "REPLAY" : "CONFLICT";
            } else {
                // Revision advancement is distinct from a real change in the visible value.
                expect(write(c, """
                        UPDATE shipment SET revision=?,tracking=?
                        WHERE shop_id=? AND shipment_id=42 AND revision=?
                        """, revision, tracking, shop, old.revision()), 1);
                if (!Objects.equals(old.tracking(), tracking)) {
                    expect(write(c, "INSERT INTO tracking_outbox VALUES (?,42,?,?)",
                            shop, revision, tracking), 1);
                    result = "CHANGED";
                } else {
                    result = "REVISION_ONLY";
                }
            }
            c.commit();
            return result;
        } catch (SQLException | RuntimeException | Error error) {
            try { c.rollback(); } catch (SQLException rollback) { error.addSuppressed(rollback); }
            throw error;
        }
    }

    public static void main(String[] args) throws Exception {
        try (var observer = open(true); var admin = observer.createStatement()) {
            try (var v = admin.executeQuery("SELECT VERSION()")) {
                v.next();
                expect(v.getString(1), "8.0.46");
            }
            admin.execute("CREATE DATABASE tracking_lab");
            admin.execute("USE tracking_lab");
            admin.execute("""
                    CREATE TABLE shipment(shop_id INT NOT NULL, shipment_id INT NOT NULL,
                        revision INT NOT NULL, tracking VARCHAR(40) NULL,
                        PRIMARY KEY(shop_id,shipment_id)) ENGINE=InnoDB
                    """);
            admin.execute("""
                    CREATE TABLE tracking_outbox(shop_id INT NOT NULL, shipment_id INT NOT NULL,
                        revision INT NOT NULL, tracking VARCHAR(40) NULL,
                        PRIMARY KEY(shop_id,shipment_id,revision)) ENGINE=InnoDB
                    """);
            for (boolean changed : new boolean[]{false, true}) {
                int shop = changed ? 2 : 1;
                try (var c = open(changed)) {
                    write(c, "USE tracking_lab");
                    write(c, "INSERT INTO shipment VALUES (?,42,7,'T-old')", shop);
                    expect(write(c, "UPDATE shipment SET tracking=NULL WHERE shop_id=? AND tracking <> NULL", shop), 0);
                    expect(read(observer, shop, false), new Stored(7, "T-old"));
                    expect(write(c, "UPDATE shipment SET tracking='T-old' WHERE shop_id=? AND shipment_id=42", shop),
                            changed ? 0 : 1);
                    expect(apply(c, shop, 8, null), "CHANGED");
                    expect(apply(c, shop, 8, null), "REPLAY");
                    expect(apply(c, shop, 8, "T-conflict"), "CONFLICT");
                    expect(apply(c, shop, 9, null), "REVISION_ONLY");
                    expect(apply(c, shop, 7, "T-old"), "STALE");
                    expect(apply(c, shop, 8, "T-old"), "STALE");
                    expect(read(observer, shop, false), new Stored(9, null));
                    try (var q = query(observer, "SELECT revision,tracking FROM tracking_outbox WHERE shop_id=?", shop);
                         var r = q.executeQuery()) {
                        expect(r.next(), true);
                        expect(new Stored(r.getInt(1), r.getString(2)), new Stored(8, null));
                        expect(r.next(), false);
                    }
                    System.out.printf("useAffectedRows=%b: no-op=%d, revision 9 remains cleared, outbox only revision 8%n",
                            changed, changed ? 0 : 1);
                }
            }
        }
    }
}
