import java.sql.Connection;
import java.sql.SQLException;
import org.springframework.core.SpringVersion;
import org.springframework.dao.PessimisticLockingFailureException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.transaction.support.TransactionTemplate;

public class Verify {
    static final String D = "checkout_lock_return.";
    enum Failure { SWALLOW, MARK_ROLLBACK, ESCAPE }

    static void check(boolean ok, String message) {
        if (!ok) throw new AssertionError(message);
    }

    static String checkout(TransactionTemplate tx, JdbcTemplate jdbc, int id, Failure mode) {
        try {
            return tx.execute(status -> {
                jdbc.execute("SET SESSION innodb_lock_wait_timeout=1");
                jdbc.update("INSERT INTO " + D + "receipt VALUES (?, 'BUILDING') "
                    + "ON DUPLICATE KEY UPDATE request_id=request_id", id);
                // Lock then inspect state; do not use an upsert affected-rows count for replay.
                var state = jdbc.queryForObject("SELECT state FROM " + D
                    + "receipt WHERE request_id=? FOR UPDATE", String.class, id);
                if ("RESERVED".equals(state)) return "OK";
                check(jdbc.update("UPDATE " + D + "coupon SET redeemed=1 WHERE id=? AND redeemed=0", id)
                    == 1, "coupon already used");
                try {
                    check(jdbc.update("UPDATE " + D + "stock SET available=available-1 WHERE id=? "
                        + "AND available>0", id) == 1, "out of stock");
                } catch (PessimisticLockingFailureException ex) {
                    check(ex.getMostSpecificCause() instanceof SQLException sql
                        && sql.getErrorCode() == 1205, "expected genuine MySQL error 1205");
                    if (mode == Failure.ESCAPE) throw ex;
                    if (mode == Failure.MARK_ROLLBACK) status.setRollbackOnly();
                    return "RETRY";
                }
                jdbc.update("UPDATE " + D + "receipt SET state='RESERVED' WHERE request_id=?", id);
                return "OK";
            });
        } catch (PessimisticLockingFailureException ex) {
            check(mode == Failure.ESCAPE && ex.getMostSpecificCause() instanceof SQLException sql
                && sql.getErrorCode() == 1205, "unexpected lock failure");
            return "RETRY";
        }
    }

    static void expect(JdbcTemplate observer, int id, int used, int stock, String state) {
        var coupon = observer.queryForObject("SELECT redeemed FROM " + D + "coupon WHERE id=?", Integer.class, id);
        var units = observer.queryForObject("SELECT available FROM " + D + "stock WHERE id=?", Integer.class, id);
        var states = observer.queryForList("SELECT state FROM " + D + "receipt WHERE request_id=?", String.class, id);
        check(coupon == used && units == stock
            && (state == null ? states.isEmpty() : states.equals(java.util.List.of(state))),
            "unexpected independent observer state for " + id + ": " + coupon + "/" + units + "/" + states);
        System.out.println(id + ": coupon=" + coupon + ", stock=" + units + ", receipt=" + states);
    }

    public static void main(String[] args) throws Exception {
        var ds = new DriverManagerDataSource(System.getenv("LAB_JDBC"),
                System.getenv("LAB_USER"), System.getenv("LAB_PASSWORD"));
        var jdbc = new JdbcTemplate(ds);
        var observer = new JdbcTemplate(ds); // Each independent query opens a fresh connection.
        System.out.println("Spring " + SpringVersion.getVersion() + "; MySQL "
            + jdbc.queryForObject("SELECT VERSION()", String.class));
        check(jdbc.queryForObject("SELECT @@innodb_rollback_on_timeout", Integer.class) == 0,
            "negative control requires statement-only timeout rollback");
        jdbc.execute("CREATE DATABASE checkout_lock_return");
        jdbc.execute("CREATE TABLE " + D + "coupon (id INT PRIMARY KEY, redeemed INT NOT NULL) ENGINE=InnoDB");
        jdbc.execute("CREATE TABLE " + D + "stock (id INT PRIMARY KEY, available INT NOT NULL) ENGINE=InnoDB");
        jdbc.execute("CREATE TABLE " + D + "receipt (request_id INT PRIMARY KEY, state VARCHAR(20) NOT NULL) ENGINE=InnoDB");
        jdbc.update("INSERT INTO " + D + "coupon VALUES (1,0),(2,0),(3,0)");
        jdbc.update("INSERT INTO " + D + "stock VALUES (1,5),(2,5),(3,5)");
        var tx = new TransactionTemplate(new DataSourceTransactionManager(ds));
        for (var mode : Failure.values()) {
            int id = mode.ordinal() + 1;
            expect(observer, id, 0, 5, null);
            try (Connection blocker = ds.getConnection()) {
                blocker.setAutoCommit(false);
                try (var lock = blocker.prepareStatement("SELECT id FROM " + D + "stock WHERE id=? FOR UPDATE")) {
                    lock.setInt(1, id);
                    try (var row = lock.executeQuery()) { check(row.next(), "real blocker lock"); }
                }
                check("RETRY".equals(checkout(tx, jdbc, id, mode)), "must map timeout to retry");
                if (mode == Failure.SWALLOW) expect(observer, id, 1, 5, "BUILDING");
                else expect(observer, id, 0, 5, null);
                blocker.rollback();
            }
            if (mode == Failure.SWALLOW) continue;
            check("OK".equals(checkout(tx, jdbc, id, mode)), "same-key retry after release");
            expect(observer, id, 1, 4, "RESERVED");
            check("OK".equals(checkout(tx, jdbc, id, mode)), "same-key replay after success");
            expect(observer, id, 1, 4, "RESERVED");
        }
    }
}
