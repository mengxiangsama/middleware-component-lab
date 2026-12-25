import java.sql.*;
import java.util.concurrent.*;

class RevisedDeadline {
    static String url;

    static void check(boolean ok, String message) {
        if (!ok) throw new AssertionError(message);
    }

    static Connection open() throws SQLException {
        var properties = new java.util.Properties();
        properties.setProperty("busy_timeout", "80");
        return DriverManager.getConnection(url, properties);
    }

    static boolean closeDue(int revision) throws SQLException {
        try (var db = open();
             var close = db.prepareStatement("""
                UPDATE orders SET state='CLOSED'
                WHERE id=1 AND state='OPEN' AND revision=? AND due<=unixepoch()
                """);
             var inventory = db.createStatement()) {
            db.setAutoCommit(false);
            try {
                close.setInt(1, revision);
                boolean changed = close.executeUpdate() == 1;
                if (changed && inventory.executeUpdate(
                        "UPDATE stock SET available=available+1 WHERE sku='A'") != 1)
                    throw new SQLException("missing stock");
                db.commit();
                return changed;
            } catch (SQLException e) {
                db.rollback();
                throw e;
            }
        }
    }

    static void expect(Statement s, String state, int revision, int units) throws SQLException {
        try (var rs = s.executeQuery("SELECT state, revision, available FROM orders CROSS JOIN stock")) {
            check(rs.next() && state.equals(rs.getString(1)) && rs.getInt(2) == revision
                    && rs.getInt(3) == units && !rs.next(), state + "/" + revision + "/" + units);
        }
    }

    static boolean sweep() throws SQLException {
        int revision;
        try (var db = open();
             var candidate = db.createStatement();
             var rs = candidate.executeQuery("""
                 SELECT revision FROM orders WHERE id=1 AND state='OPEN' AND due<=unixepoch()
                 """)) {
            if (!rs.next()) return false;
            revision = rs.getInt(1);
        }
        return closeDue(revision);
    }

    static class PeriodicSweep implements Runnable {
        // Test probe only. Production code should emit counters instead.
        final BlockingQueue<String> events = new ArrayBlockingQueue<>(8);
        volatile int consecutiveBusy;

        public void run() {
            try {
                boolean changed = sweep();
                consecutiveBusy = 0;
                events.offer(changed ? "closed" : "idle");
            } catch (SQLException e) {
                if (e.getErrorCode() != 5 || ++consecutiveBusy >= 2)
                    throw new IllegalStateException("sweep stopped", e);
                events.offer("busy");
            }
        }

        void expectEvent(String event) throws InterruptedException {
            check(event.equals(events.poll(5, TimeUnit.SECONDS)), "expected " + event);
        }
    }

    static void verifyPeriodic(ScheduledThreadPoolExecutor pool, Statement locker) throws Exception {
        locker.execute("BEGIN IMMEDIATE");
        var blocked = new PeriodicSweep();
        var stopped = pool.scheduleWithFixedDelay(blocked, 0, 50, TimeUnit.MILLISECONDS);
        try {
            stopped.get(5, TimeUnit.SECONDS);
            throw new AssertionError("expected a failed task");
        } catch (ExecutionException e) {
            check(e.getCause().getCause() instanceof SQLException sql && sql.getErrorCode() == 5
                    && blocked.consecutiveBusy == 2, "unexpected failure");
        } finally {
            stopped.cancel(false);
        }
        expect(locker, "OPEN", 3, 9);
        System.out.println("two SQLITE_BUSY failures: future failed, OPEN/9");

        // Test barrier: release the write lock only after the replacement's first busy result.
        var unlock = new CountDownLatch(1);
        var retry = new PeriodicSweep();
        var task = pool.scheduleWithFixedDelay(() -> {
            retry.run();
            try {
                check(unlock.await(5, TimeUnit.SECONDS), "unlock timeout");
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                throw new IllegalStateException(e);
            }
        }, 0, 50, TimeUnit.MILLISECONDS);
        try {
            retry.expectEvent("busy");
            locker.execute("ROLLBACK");
            unlock.countDown();
            retry.expectEvent("closed");
            retry.expectEvent("idle");
            check(!task.isDone() && retry.consecutiveBusy == 0, "sweep did not recover");
            System.out.println("replacement: busy -> closed -> idle; stock released once");
        } finally {
            unlock.countDown();
            task.cancel(false);
        }
    }

    static void verify(Statement s) throws Exception {
        s.execute("CREATE TABLE orders(id INTEGER PRIMARY KEY, state TEXT, revision INTEGER, due INTEGER)");
        s.execute("CREATE TABLE stock(sku TEXT PRIMARY KEY, available INTEGER)");
        s.execute("INSERT INTO stock VALUES('A', 9)");
        s.execute("INSERT INTO orders VALUES(1,'OPEN',1,unixepoch()-1)");
        var started = new CountDownLatch(1);
        var resume = new CountDownLatch(1);
        var outcome = new CompletableFuture<Boolean>();
        try (var pool = new ScheduledThreadPoolExecutor(1)) {
            var old = pool.schedule(() -> {
                started.countDown();
                try {
                    check(resume.await(5, TimeUnit.SECONDS), "resume");
                    outcome.complete(closeDue(1));
                } catch (Throwable e) {
                    outcome.completeExceptionally(e);
                }
            }, 0, TimeUnit.SECONDS);
            try {
                check(started.await(5, TimeUnit.SECONDS), "start");
                check(s.executeUpdate("UPDATE orders SET revision=2, due=unixepoch()+1800 "
                        + "WHERE id=1 AND revision=1 AND state='OPEN'") == 1, "extend");
                check(old.cancel(false), "cancel");
            } finally {
                resume.countDown();
            }
            check(!outcome.get(5, TimeUnit.SECONDS) && !closeDue(2), "premature close");
            expect(s, "OPEN", 2, 9);
            System.out.println("cancelled callback finished; extended v2 OPEN stock=9");

            // Move the deadline back into the past without sleeping for 30 minutes.
            s.execute("UPDATE orders SET revision=3, due=unixepoch()-1 WHERE id=1");
            check(!closeDue(2), "stale revision closed due replacement");
            s.execute("CREATE TRIGGER fail_release BEFORE UPDATE ON stock BEGIN "
                    + "SELECT RAISE(ABORT,'release failed'); END");
            try {
                closeDue(3);
                throw new AssertionError("release did not fail");
            } catch (SQLException e) {
                if (!e.getMessage().contains("release failed")) throw e;
            }
            expect(s, "OPEN", 3, 9);
            s.execute("DROP TRIGGER fail_release");
            verifyPeriodic(pool, s);
            check(!closeDue(3), "duplicate after sweep");
            check(s.executeUpdate("UPDATE orders SET state='PAID' WHERE id=1 AND state='OPEN'") == 0,
                    "late payment overwrote closure");
            expect(s, "CLOSED", 3, 10);
            System.out.println("stale v2 ignored; release rollback OPEN/9; sweep and replay CLOSED/10");
        }
    }

    public static void main(String[] args) throws Exception {
        url = "jdbc:sqlite:" + args[0];
        try (var db = open(); var s = db.createStatement()) {
            System.out.println("SQLite " + db.getMetaData().getDatabaseProductVersion());
            verify(s);
        }
        try (var db = open(); var s = db.createStatement()) {
            expect(s, "CLOSED", 3, 10);
            System.out.println("reopened CLOSED/10; late payment rejected");
        }
    }
}
