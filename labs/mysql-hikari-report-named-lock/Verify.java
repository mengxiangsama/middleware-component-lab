import com.zaxxer.hikari.HikariConfig;
import com.zaxxer.hikari.HikariDataSource;
import java.sql.*;
import java.util.Objects;

class Verify {
    static final String NAME = "lab:shipment-report:warehouse-7:2026-12-18";

    static void equal(Long actual, Long expected) {
        if (!Objects.equals(actual, expected)) throw new AssertionError(actual + " != " + expected);
    }

    static Long read(Connection c, String sql, String key) throws SQLException {
        try (var p = c.prepareStatement(sql)) {
            if (key != null) p.setString(1, key);
            try (var r = p.executeQuery()) {
                if (!r.next()) throw new SQLException("expected one result");
                long n = r.getLong(1);
                return r.wasNull() ? null : n;
            }
        }
    }

    static Long scalar(Connection c, String sql) throws SQLException { return read(c, sql, null); }
    static Long acquire(Connection c) throws SQLException { return read(c, "SELECT GET_LOCK(?, 0)", NAME); }
    static Long release(Connection c) throws SQLException { return read(c, "SELECT RELEASE_LOCK(?)", NAME); }
    static Long owner(Connection c) throws SQLException { return read(c, "SELECT IS_USED_LOCK(?)", NAME); }

    static int write(Connection c) throws SQLException {
        try (var s = c.createStatement()) {
            return s.executeUpdate("INSERT INTO report_lock_test.result VALUES (7,'2026-12-18',1250)");
        }
    }

    static void failAfterInsert(HikariDataSource pool) throws SQLException {
        try (var c = pool.getConnection()) {
            Long acquired;
            try {
                acquired = acquire(c);
            } catch (SQLException uncertain) {
                pool.evictConnection(c); // Might have acquired before the reply was lost.
                throw uncertain;
            }
            if (!Long.valueOf(1).equals(acquired)) throw new SQLException("report lock not acquired");
            try {
                c.setAutoCommit(false);
                try {
                    equal((long) write(c), 1L);
                    throw new SQLException("fixture: business computation failed");
                } catch (SQLException failure) {
                    c.rollback();
                    throw failure;
                }
            } finally {
                try {
                    if (!Long.valueOf(1).equals(release(c))) {
                        throw new SQLException("unexpected report unlock result");
                    }
                } catch (SQLException uncertain) {
                    pool.evictConnection(c);
                    throw uncertain;
                }
            }
        }
    }

    public static void main(String[] args) throws Exception {
        String url = System.getenv("LAB_JDBC"), user = System.getenv("LAB_USER"), pass = System.getenv("LAB_PASSWORD");
        var config = new HikariConfig();
        config.setJdbcUrl(url);
        config.setUsername(user);
        config.setPassword(pass);
        config.setMaximumPoolSize(1);
        try (var pool = new HikariDataSource(config);
             var peer = DriverManager.getConnection(url, user, pass)) {
            try (var s = peer.createStatement()) {
                s.execute("CREATE DATABASE report_lock_test");
                s.execute("CREATE TABLE report_lock_test.result (warehouse int NOT NULL, business_day date NOT NULL,"
                        + " total_cents int NOT NULL, PRIMARY KEY(warehouse,business_day)) ENGINE=InnoDB");
            }
            Long first;
            try (var a = pool.getConnection()) {
                first = scalar(a, "SELECT CONNECTION_ID()");
                if (Objects.equals(first, scalar(peer, "SELECT CONNECTION_ID()"))) throw new AssertionError();
                equal(acquire(a), 1L);
                a.setAutoCommit(false);
                equal((long) write(a), 1L);
                a.rollback();
                a.commit();
                equal(owner(peer), first);
            }
            equal(owner(peer), first);
            equal(acquire(peer), 0L);
            equal(scalar(peer, "SELECT COUNT(*) FROM report_lock_test.result"), 0L);
            try (var reused = pool.getConnection()) {
                equal(scalar(reused, "SELECT CONNECTION_ID()"), first);
                equal(acquire(reused), 1L); // Reentrant for the same server session.
                equal(release(reused), 1L);
                equal(acquire(peer), 0L); // One release did not cancel both acquisitions.
                equal(release(reused), 1L); // Exact cleanup of the intentional leakage.
            }
            equal(owner(peer), null);
            System.out.println("control: rollback/commit/pool return kept the lock; same session reacquired, one release was insufficient");

            try {
                failAfterInsert(pool);
                throw new AssertionError("expected business failure");
            } catch (SQLException e) {
                if (!"fixture: business computation failed".equals(e.getMessage())) throw e;
            }
            equal(owner(peer), null);
            equal(scalar(peer, "SELECT COUNT(*) FROM report_lock_test.result"), 0L);
            equal(acquire(peer), 1L);
            try {
                equal((long) write(peer), 1L);
            } finally {
                equal(release(peer), 1L);
            }
            equal(scalar(peer, "SELECT COUNT(*) FROM report_lock_test.result"), 1L);
            equal(scalar(peer, "SELECT SUM(total_cents) FROM report_lock_test.result"), 1250L);
            System.out.println("fixed: failed attempt left no row or lock; independent worker published one report, 1250 cents");
        }
    }
}
