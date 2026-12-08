import java.sql.*;
import java.util.Properties;

// Run only through the isolated, loopback fixture.
class VerifyJdbc {
    static Connection connect(boolean changed, boolean prepared) throws SQLException {
        var p = new Properties();
        p.setProperty("user", "root");
        p.setProperty("password", System.getenv("LAB_JDBC_PASSWORD"));
        p.setProperty("sslMode", "VERIFY_CA");
        p.setProperty("trustCertificateKeyStoreUrl", System.getenv("LAB_JDBC_TRUST"));
        p.setProperty("trustCertificateKeyStoreType", "PKCS12");
        p.setProperty("trustCertificateKeyStorePassword", System.getenv("LAB_JDBC_TRUST_PASSWORD"));
        p.setProperty("connectTimeout", "2500");
        p.setProperty("socketTimeout", "8000");
        p.setProperty("useAffectedRows", Boolean.toString(changed));
        p.setProperty("useServerPrepStmts", Boolean.toString(prepared));
        p.setProperty("compensateOnDuplicateKeyUpdateCounts", "false");
        return DriverManager.getConnection(
            "jdbc:mysql://127.0.0.1:" + System.getenv("LAB_JDBC_PORT") + "/", p);
    }

    static void expect(boolean ok, String context) {
        if (!ok) throw new IllegalStateException(context);
    }

    static void sql(Connection c, String text) throws SQLException {
        try (var q = c.createStatement()) { q.execute(text); }
    }

    static int update(Connection c, String text, Object... values) throws SQLException {
        try (var q = c.prepareStatement(text)) {
            for (int i = 0; i < values.length; i++) q.setObject(i + 1, values[i]);
            return q.executeUpdate();
        }
    }

    static long number(Connection c, String text, Object... values) throws SQLException {
        try (var q = c.prepareStatement(text)) {
            for (int i = 0; i < values.length; i++) q.setObject(i + 1, values[i]);
            try (var r = q.executeQuery()) {
                expect(r.next(), text);
                return r.getLong(1);
            }
        }
    }

    static void snapshot(Connection observer, int account, long pending, long ready, int markers, int legs)
        throws SQLException {
        String by = " WHERE account_id=?";
        expect(number(observer, "SELECT pending FROM balance" + by, account) == pending, "pending");
        expect(number(observer, "SELECT withdrawable FROM balance" + by, account) == ready, "withdrawable");
        expect(number(observer, "SELECT COUNT(*) FROM operation" + by, account) == markers, "operation");
        expect(number(observer, "SELECT COUNT(*) FROM ledger" + by, account) == legs, "legs");
    }

    static String settle(Connection c, int account, String ref, long amount) throws SQLException {
        expect(c.getAutoCommit(), "entry must own the transaction");
        c.setAutoCommit(false);
        try {
            long pending = number(c, "SELECT pending FROM balance WHERE account_id=? FOR UPDATE", account);
            try {
                update(c, "INSERT INTO operation VALUES(?,?,?)", account, ref, amount);
            } catch (SQLException e) {
                if (e.getErrorCode() != 1062) throw e;
                long stored = number(c, "SELECT amount FROM operation WHERE account_id=? AND ref=? FOR UPDATE",
                                     account, ref);
                c.rollback();
                return stored == amount ? "DUPLICATE" : "CONFLICT";
            }
            if (amount <= 0 || pending < amount) throw new IllegalArgumentException("insufficient or invalid amount");
            update(c, "UPDATE balance SET pending=pending-?, withdrawable=withdrawable+? WHERE account_id=?",
                   amount, amount, account);
            update(c, "INSERT INTO ledger VALUES(?,?,?,?),(?,?,?,?)",
                   account, ref, "pending", -amount, account, ref, "withdrawable", amount);
            c.commit();
            return "POSTED";
        } catch (SQLException | RuntimeException e) {
            c.rollback();
            throw e;
        }
    }

    static void safeCase(boolean changed, int account, long amount, String wanted)
        throws SQLException {
        try (var c = connect(changed, true)) {
            sql(c, "USE lab");
            expect(settle(c, account, "settle-one", amount).equals(wanted), wanted);
        }
    }

    public static void main(String[] args) throws SQLException {
        try (var observer = connect(false, true)) {
            expect(observer.getMetaData().getDatabaseProductVersion().equals("8.0.46"), "wrong MySQL");
            expect(observer.getMetaData().getDriverVersion().contains("8.4.0"), "wrong JDBC driver");
            expect(number(observer, "SELECT @@innodb_rollback_on_timeout") == 0, "timeout contract");
            sql(observer, "CREATE DATABASE lab");
            sql(observer, "USE lab");
            sql(observer, "CREATE TABLE noop_guard(id INT PRIMARY KEY, amount BIGINT) ENGINE=InnoDB");
            sql(observer, """
                CREATE TABLE balance(account_id INT PRIMARY KEY, pending BIGINT NOT NULL,
                  withdrawable BIGINT NOT NULL, CHECK(pending>=0 AND withdrawable>=0)) ENGINE=InnoDB
                """);
            sql(observer, """
                CREATE TABLE operation(account_id INT NOT NULL, ref VARBINARY(40) NOT NULL,
                  amount BIGINT NOT NULL, PRIMARY KEY(account_id, ref)) ENGINE=InnoDB
                """);
            sql(observer, """
                CREATE TABLE ledger(account_id INT NOT NULL, ref VARBINARY(40) NOT NULL,
                  leg VARCHAR(16) NOT NULL, delta BIGINT NOT NULL, PRIMARY KEY(account_id,ref,leg),
                  FOREIGN KEY(account_id,ref) REFERENCES operation(account_id,ref)) ENGINE=InnoDB
                """);
            sql(observer, "INSERT INTO balance VALUES(1,2,0),(2,2,0),(3,2,0)");

            String noop = "INSERT INTO noop_guard VALUES(?,2) ON DUPLICATE KEY UPDATE amount=noop_guard.amount";
            int k = 0;
            for (boolean prepared : new boolean[]{false, true}) {
                for (boolean changed : new boolean[]{false, true}) {
                    try (var writer = connect(changed, prepared)) {
                        sql(writer, "USE lab");
                        int row = ++k;
                        int fresh = update(writer, noop, row);
                        int replay = update(writer, noop, row);
                        expect(fresh == 1 && replay == (changed ? 0 : 1), "unexpected row counts");
                        System.out.printf("serverPrepared=%b useAffectedRows=%b fresh=%d no-op replay=%d%n",
                                          prepared, changed, fresh, replay);
                    }
                }
            }
            for (int account : new int[]{1, 2}) {
                boolean changed = account == 2;
                safeCase(changed, account, 2, "POSTED");
                safeCase(changed, account, 2, "DUPLICATE");
                safeCase(changed, account, 1, "CONFLICT");
                snapshot(observer, account, 0, 2, 1, 2);
            }

            // Negative control: model code that writes the marker before locking the balance.
            try (var holder = connect(false, true); var blocked = connect(false, true)) {
                sql(holder, "USE lab");
                sql(blocked, "USE lab");
                sql(blocked, "SET SESSION innodb_lock_wait_timeout=1");
                holder.setAutoCommit(false);
                blocked.setAutoCommit(false);
                try {
                    expect(number(holder, "SELECT pending FROM balance WHERE account_id=3 FOR UPDATE") == 2,
                           "holder did not get row");
                    update(blocked, "INSERT INTO operation VALUES(3,'settle-one',2)");
                    try {
                        number(blocked, "SELECT pending FROM balance WHERE account_id=3 FOR UPDATE");
                        throw new IllegalStateException("expected InnoDB lock timeout");
                    } catch (SQLException e) {
                        if (e.getErrorCode() != 1205) throw e;
                        expect(number(blocked, "SELECT COUNT(*) FROM operation WHERE account_id=3") == 1,
                               "statement timeout should leave earlier marker in same transaction");
                        snapshot(observer, 3, 2, 0, 0, 0);
                    }
                } finally {
                    try { blocked.rollback(); } finally { holder.rollback(); }
                }
            }
            snapshot(observer, 3, 2, 0, 0, 0);
            safeCase(false, 3, 2, "POSTED");
            safeCase(false, 3, 2, "DUPLICATE");
            snapshot(observer, 3, 0, 2, 1, 2);
            System.out.println("MySQL 8.0.46 / Connector/J 8.4.0: safe branch 1 operation/2 legs; "
                + "1205 left uncommitted marker; explicit rollback removed it; retry posted once");
        }
    }
}
