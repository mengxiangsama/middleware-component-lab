import com.zaxxer.hikari.HikariConfig;
import com.zaxxer.hikari.HikariDataSource;
import java.sql.*;
import org.h2.jdbcx.JdbcDataSource;

class Verify {
    static void check(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    static int query(Connection c, String sql) throws SQLException {
        try (var s = c.createStatement(); var r = s.executeQuery(sql)) {
            check(r.next(), "empty result");
            return r.getInt(1);
        }
    }

    static int stock(Connection c) throws SQLException {
        return query(c, "SELECT units FROM stock WHERE id = 1");
    }

    public static void main(String[] args) throws Exception {
        var db = new JdbcDataSource();
        db.setURL("jdbc:h2:mem:inventory;DB_CLOSE_DELAY=-1");
        try (var audit = db.getConnection(); var stmt = audit.createStatement()) {
            stmt.execute("CREATE TABLE stock(id INT PRIMARY KEY, units INT NOT NULL)");
            stmt.execute("INSERT INTO stock VALUES(1, 7)");
            var config = new HikariConfig();
            config.setDataSource(db);
            config.setMaximumPoolSize(1);
            config.setMinimumIdle(0);
            config.setConnectionTimeout(650);
            int activeId;
            int idleId;
            try (var pool = new HikariDataSource(config)) {
                var control = pool.getHikariPoolMXBean();
                try (var active = pool.getConnection()) {
                    activeId = query(active, "SELECT SESSION_ID()");
                    active.setAutoCommit(false);
                    try (var update = active.prepareStatement("UPDATE stock SET units = 5 WHERE id = 1")) {
                        check(update.executeUpdate() == 1, "nothing updated");
                    }
                    check(stock(audit) == 7, "uncommitted data escaped");
                    control.softEvictConnections();
                    check(query(active, "SELECT SESSION_ID()") == activeId && stock(active) == 5,
                          "soft eviction interrupted the existing transaction");
                    try (var unexpected = pool.getConnection()) {
                        throw new AssertionError("borrow succeeded while the only slot was in use");
                    } catch (SQLTransientConnectionException expected) {
                        // Soft eviction did not grow the pool or free the borrowed slot early.
                    }
                    active.commit();
                    check(stock(audit) == 5, "old borrower could not commit");
                }
                try (var next = pool.getConnection()) {
                    idleId = query(next, "SELECT SESSION_ID()");
                    check(idleId != activeId && stock(next) == 5, "evicted physical connection was reused");
                }
                // The second physical session is now idle. A separate eviction replaces it.
                control.softEvictConnections();
                try (var afterIdleEvict = pool.getConnection()) {
                    int newest = query(afterIdleEvict, "SELECT SESSION_ID()");
                    check(newest != idleId && newest != activeId, "idle physical connection was reused");
                    check(stock(afterIdleEvict) == 5, "commit was not durable within this database");
                }
            }
            stmt.execute("SHUTDOWN");
            System.out.println("active borrower committed 7 -> 5; full pool timed out; both evicted sessions replaced");
        }
    }
}
