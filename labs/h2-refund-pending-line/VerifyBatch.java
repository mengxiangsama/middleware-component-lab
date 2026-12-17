import java.nio.file.*;
import java.sql.*;
import java.util.List;
import java.util.concurrent.*;

final class VerifyBatch extends Verify {
    static List<BatchRefund.Item> pair(String p) {
        return List.of(new BatchRefund.Item(p + "-a", 1), new BatchRefund.Item(p + "-b", 1));
    }

    static void seed(Connection db, String p, int prior, boolean extra) throws SQLException {
        update(db, "INSERT INTO payment_budget VALUES(?,?,?)", p, extra ? 1001 : 1000, prior);
        String sql = "INSERT INTO order_line(payment_id,id,total_units,paid_cents) VALUES(?,?,1,?)";
        update(db, sql, p, p + "-a", 600);
        update(db, sql, p, p + "-b", 400);
        if (extra) update(db, sql, p, p + "-c", 1);
    }

    // An independent connection observes BOTH slots, cumulative amounts and detail rows.
    static void audit(Connection db, String p, String id, String state, String owner) throws SQLException {
        for (var item : pair(p)) {
            int cents = item.lineId().endsWith("-a") ? 600 : 400;
            boolean paid = "SUCCESS".equals(state);
            equal(line(db, item.lineId(), false), new Line(1, cents, paid ? 1 : 0, paid ? cents : 0, owner));
            try (var q = db.prepareStatement("""
                    SELECT units,cents,status,is_batch FROM refund_attempt WHERE line_id=? AND id=?
                    """)) {
                q.setString(1, item.lineId());
                q.setString(2, id);
                try (var r = q.executeQuery()) {
                    equal(r.next(), state != null);
                    if (state != null) {
                        equal(r.getInt(1), 1);
                        equal(r.getInt(2), cents);
                        equal(r.getString(3), state);
                        equal(r.getBoolean(4), true);
                        equal(r.next(), false);
                    }
                }
            }
        }
    }

    static void prepare(Connection db, Connection observer) throws SQLException {
        seed(db, "short", 1, false);
        ZeroCash.reject("insufficient payment budget",
                () -> BatchRefund.reserveBatch(db, "short", "R", pair("short")));
        audit(observer, "short", "R", null, null);
        System.out.println("PASS available=999, request=600+400 denied, no details or slots");

        seed(db, "sale", 0, false);
        var items = pair("sale");
        var first = items.getFirst();
        ZeroCash.reject("invalid or duplicate batch line",
                () -> BatchRefund.reserveBatch(db, "sale", "R", List.of(first, first)));
        ZeroCash.reject("line belongs to different payment", () -> BatchRefund.reserveBatch(db, "sale", "R",
                List.of(first, pair("short").getLast())));
        SharedPayment.payment(db, "tiny", 0);
        ZeroCash.reject("batch requires positive cash on every line",
                () -> BatchRefund.reserveBatch(db, "tiny", "R", pair("tiny")));
        equal(ZeroCash.scalar(observer, "SELECT COUNT(*) FROM refund_attempt"), 0);

        try (var ddl = db.createStatement()) {
            ddl.execute("ALTER TABLE order_line ADD CONSTRAINT stop_b CHECK (id <> 'sale-b' OR pending_id IS NULL)");
            ZeroCash.sqlFailure("23513", () -> BatchRefund.reserveBatch(db, "sale", "R", items));
            audit(observer, "sale", "R", null, null);
            ddl.execute("ALTER TABLE order_line DROP CONSTRAINT stop_b");
        }
        equal(BatchRefund.reserveBatch(db, "sale", "R", items), new BatchRefund.Receipt(1000, "PENDING", true));
        equal(BatchRefund.reserveBatch(db, "sale", "R", items.reversed()),
                new BatchRefund.Receipt(1000, "PENDING", false));
        ZeroCash.reject("batch contents changed", () -> BatchRefund.reserveBatch(db, "sale", "R",
                List.of(first, new BatchRefund.Item("sale-b", 2))));
        ZeroCash.reject("use batch operation", () -> reserve(db, "sale-a", "R", 1));
        ZeroCash.reject("use batch operation", () -> settle(db, "sale-b", "R", Result.SUCCESS));
        ZeroCash.reject("batch amount mismatch",
                () -> BatchRefund.settleBatch(db, "sale", "R", items, 999, Result.SUCCESS));
        equal(BatchRefund.settleBatch(db, "sale", "R", items, 1000, Result.UNKNOWN), false);
        audit(observer, "sale", "R", "PENDING", "R");
        System.out.println("PASS hold B failed 23513: both rolled back; retry held 1000 once; UNKNOWN still held");
    }

    static void finish(Connection db, Connection observer) throws SQLException {
        var items = pair("sale");
        audit(observer, "sale", "R", "PENDING", "R");
        equal(BatchRefund.settleBatch(db, "sale", "R", items, 1000, Result.FAILED), true);
        audit(observer, "sale", "R", "FAILED", null);
        equal(BatchRefund.reserveBatch(db, "sale", "S", items), new BatchRefund.Receipt(1000, "PENDING", true));
        equal(BatchRefund.settleBatch(db, "sale", "R", items, 1000, Result.FAILED), false);
        audit(observer, "sale", "R", "FAILED", "S");
        try (var ddl = db.createStatement()) {
            ddl.execute("ALTER TABLE order_line ADD CONSTRAINT stop_pay CHECK (id <> 'sale-b' OR refunded_units=0)");
            ZeroCash.sqlFailure("23513",
                    () -> BatchRefund.settleBatch(db, "sale", "S", items, 1000, Result.SUCCESS));
            audit(observer, "sale", "S", "PENDING", "S");
            ddl.execute("ALTER TABLE order_line DROP CONSTRAINT stop_pay");
        }
        equal(BatchRefund.settleBatch(db, "sale", "S", items.reversed(), 1000, Result.SUCCESS), true);
        equal(BatchRefund.settleBatch(db, "sale", "S", items, 1000, Result.SUCCESS), false);
        ZeroCash.reject("conflicting terminal outcome",
                () -> BatchRefund.settleBatch(db, "sale", "S", items, 1000, Result.FAILED));
        audit(observer, "sale", "S", "SUCCESS", null);
        System.out.println("PASS reopened: failed R freed both, late R left S; settle B failed 23513, retry paid 600+400 once");
    }

    static void blocked(Connection observer, int waiter, int owner) throws Exception {
        String sql = "SELECT COUNT(*) FROM INFORMATION_SCHEMA.SESSIONS WHERE SESSION_ID="
                + waiter + " AND BLOCKER_ID=" + owner;
        long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(4);
        while (ZeroCash.scalar(observer, sql) != 1) {
            if (System.nanoTime() > until) throw new AssertionError("lock wait not observed");
            Thread.sleep(5);
        }
    }

    static void race(Connection observer, boolean abort) throws Exception {
        String p = abort ? "abort" : "win";
        seed(observer, p, 1, true);
        var wrote = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var fault = new IllegalStateException("cancel one cent");
        try (var one = connect(); var many = connect(); var pool = Executors.newFixedThreadPool(2)) {
            int owner = ZeroCash.scalar(one, "SELECT SESSION_ID()");
            int waiter = ZeroCash.scalar(many, "SELECT SESSION_ID()");
            var cent = pool.submit(() -> {
                try {
                    return reserve(one, p + "-c", "C", 1, () -> {
                        wrote.countDown();
                        waitFor(release);
                        if (abort) throw fault;
                    }, () -> {});
                } catch (IllegalStateException ex) {
                    if (ex != fault) throw ex;
                    return null;
                }
            });
            try {
                waitFor(wrote);
                var batch = pool.submit(() -> {
                    if (abort) return BatchRefund.reserveBatch(many, p, "R", pair(p));
                    ZeroCash.reject("insufficient payment budget",
                            () -> BatchRefund.reserveBatch(many, p, "R", pair(p)));
                    return null;
                });
                blocked(observer, waiter, owner);
                audit(observer, p, "R", null, null);
                release.countDown();
                equal(cent.get(10, TimeUnit.SECONDS), abort ? null : new Attempt(1, 1, "PENDING"));
                equal(batch.get(10, TimeUnit.SECONDS), abort ? new BatchRefund.Receipt(1000, "PENDING", true) : null);
            } finally {
                release.countDown();
            }
        }
        audit(observer, p, "R", abort ? "PENDING" : null, abort ? "R" : null);
        if (abort) {
            ZeroCash.reject("insufficient payment budget", () -> reserve(observer, p + "-c", "C", 1));
            ZeroCash.reject("batch contents changed", () -> BatchRefund.reserveBatch(observer, p, "R",
                    List.of(pair(p).getFirst(), new BatchRefund.Item(p + "-c", 1))));
        }
        System.out.println("PASS payment lock wait: single 1 " + (abort
                ? "rolled back, batch held 1000, single retry denied" : "committed, no partial batch"));
    }

    static void reversedRequests(Connection guard, Connection observer) throws Exception {
        seed(observer, "same", 0, false);
        var items = pair("same");
        try (var one = connect(); var two = connect(); var pool = Executors.newFixedThreadPool(2)) {
            int owner = ZeroCash.scalar(guard, "SELECT SESSION_ID()");
            int a = ZeroCash.scalar(one, "SELECT SESSION_ID()");
            int b = ZeroCash.scalar(two, "SELECT SESSION_ID()");
            guard.setAutoCommit(false);
            try {
                line(guard, "same-a", true);
                var left = pool.submit(() -> BatchRefund.reserveBatch(one, "same", "R", items));
                var right = pool.submit(() -> BatchRefund.reserveBatch(two, "same", "R", items.reversed()));
                blocked(observer, a, owner);
                blocked(observer, b, owner);
                // The reversed request must not have taken B before waiting on A.
                try (var q = observer.createStatement()) {
                    q.execute("SET LOCK_TIMEOUT 300");
                    line(observer, "same-b", true);
                }
                guard.commit();
                var results = List.of(left.get(10, TimeUnit.SECONDS), right.get(10, TimeUnit.SECONDS));
                equal(results.contains(new BatchRefund.Receipt(1000, "PENDING", true)), true);
                equal(results.contains(new BatchRefund.Receipt(1000, "PENDING", false)), true);
            } finally {
                guard.rollback();
                guard.setAutoCommit(true);
            }
        }
        audit(observer, "same", "R", "PENDING", "R");
        System.out.println("PASS concurrent AB/BA: both waited on A, B free, one creation and one replay");
    }

    static void wide(Connection db) throws SQLException {
        update(db, "INSERT INTO payment_budget VALUES('wide',3000000000,0)");
        for (var item : pair("wide"))
            update(db, """
                    INSERT INTO order_line(payment_id,id,total_units,paid_cents)
                    VALUES('wide',?,1,1500000000)
                    """, item.lineId());
        equal(BatchRefund.reserveBatch(db, "wide", "R", pair("wide")),
                new BatchRefund.Receipt(3_000_000_000L, "PENDING", true));
        equal(BatchRefund.settleBatch(db, "wide", "R", pair("wide"), 3_000_000_000L, Result.SUCCESS), true);
        for (var item : pair("wide"))
            equal(line(db, item.lineId(), false).refundedCents(), 1_500_000_000);
        System.out.println("PASS two positive lines settled 3000000000 cents without int overflow");
    }

    public static void main(String[] args) throws Exception {
        url = "jdbc:h2:file:" + Path.of(args[1]).toAbsolutePath() + ";WRITE_DELAY=0;LOCK_TIMEOUT=8000";
        try (var db = connect(); var ddl = db.createStatement(); var observer = connect()) {
            equal(db.getMetaData().getDatabaseProductVersion().startsWith("2.3.232 "), true);
            for (String sql : Files.readString(Path.of(args[0])).split(";"))
                if (!sql.isBlank()) ddl.execute(sql);
            prepare(db, observer);
        }
        url += ";IFEXISTS=TRUE";
        try (var db = connect(); var observer = connect()) {
            finish(db, observer);
            race(observer, true);
            race(observer, false);
            reversedRequests(db, observer);
            wide(db);
        }
        try (var db = connect()) {
            audit(db, "sale", "S", "SUCCESS", null);
            equal(BatchRefund.reserveBatch(db, "sale", "S", pair("sale")),
                    new BatchRefund.Receipt(1000, "SUCCESS", false));
            System.out.println("PASS final reopen: S SUCCESS, two details, total 1000, both slots free");
        }
    }
}
