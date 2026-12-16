import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

/** Real H2 file, synthetic final decisions. No channel calls. */
final class SharedPayment extends Verify {
    static final Attempt ZERO = new Attempt(2, 0, "AWAITING_RETURN");
    static final Attempt LARGE = new Attempt(1, 999, "PENDING");
    static final Attempt TAIL = new Attempt(1, 1, "PENDING");
    static final String FULL = "insufficient payment budget";

    static void payment(Connection db, String p, int prior) throws SQLException {
        update(db, "INSERT INTO payment_budget(id,paid_cents,prior_refunded_cents) VALUES(?,1000,?)", p, prior);
        update(db, "INSERT INTO order_line(payment_id,id,total_units,paid_cents) VALUES(?,?,3,1)", p, p + "-a");
        update(db, "INSERT INTO order_line(payment_id,id,total_units,paid_cents) VALUES(?,?,1,999)", p, p + "-b");
    }

    // An independent read. Never sum the opening amount once per attempt.
    static void audit(Connection db, String p, int prior, int held, int returned) throws SQLException {
        try (var q = db.prepareStatement("""
                SELECT b.paid_cents,b.prior_refunded_cents,
                       SUM(CASE WHEN a.status='PENDING' THEN a.cents ELSE 0 END),
                       SUM(CASE WHEN a.status='SUCCESS' THEN a.cents ELSE 0 END)
                FROM payment_budget b JOIN order_line l ON l.payment_id=b.id
                LEFT JOIN refund_attempt a ON a.line_id=l.id
                WHERE b.id=? GROUP BY b.id,b.paid_cents,b.prior_refunded_cents
                """)) {
            q.setString(1, p);
            try (var r = q.executeQuery()) {
                equal(r.next(), true);
                equal(r.getLong(1), 1000L);
                equal(r.getLong(2), (long) prior);
                equal(r.getLong(3), (long) held);
                equal(r.getLong(4), (long) returned);
                equal((long) prior + held + returned <= r.getLong(1), true);
                equal(r.next(), false);
            }
        }
        equal(line(db, p + "-a", false).refundedCents() + line(db, p + "-b", false).refundedCents(), returned);
    }

    static void accept(Connection db, String p) throws SQLException {
        String a = p + "-a";
        var evidence = new ReturnEvidence(a, "Z", 2, "accepted-" + p, Decision.ACCEPTED);
        equal(decideReturn(db, a, "Z", evidence), true);
        equal(decideReturn(db, a, "Z", evidence), false);
        equal(line(db, a, false), new Line(3, 1, 2, 0, null));
    }

    static void noTail(Connection db, String p) throws SQLException {
        String a = p + "-a";
        ZeroCash.reject(FULL, () -> reserve(db, a, "T", 1));
        equal(attempt(db, a, "T"), null);
        equal(line(db, a, false), new Line(3, 1, 2, 0, null));
    }

    static void prepare(Connection db, Connection observer) throws SQLException {
        payment(db, "exact", 0);
        equal(reserve(db, "exact-a", "Z", 2), ZERO);
        ZeroCash.reject("another refund is unresolved", () -> reserve(db, "exact-a", "T", 1));
        equal(reserve(db, "exact-b", "B", 1), LARGE);
        accept(db, "exact");
        equal(reserve(db, "exact-a", "T", 1), TAIL);
        audit(observer, "exact", 0, 1000, 0);
        equal(settle(db, "exact-a", "T", Result.SUCCESS), true);
        equal(settle(db, "exact-b", "B", Result.SUCCESS), true);
        equal(reserve(db, "exact-b", "B", 1), new Attempt(1, 999, "SUCCESS"));
        audit(observer, "exact", 0, 0, 1000);
        System.out.println("PASS exact: Z blocked only A, B held 999, A accepted 2/0 then held 1, success=1000");

        payment(db, "full", 1);
        equal(reserve(db, "full-b", "B", 1), LARGE);
        equal(settle(db, "full-b", "B", Result.UNKNOWN), false);
        equal(reserve(db, "full-b", "B", 1), LARGE); // full budget, replay not a new debit
        equal(reserve(db, "full-a", "Z", 2), ZERO);
        accept(db, "full");
        noTail(db, "full");
        audit(observer, "full", 1, 999, 0);
        System.out.println("PASS full: prior 1 + unknown 999, replay OK, accepted 2/0, tail refused with no slot");
    }

    static void race(Connection observer, String p, boolean abort) throws Exception {
        payment(observer, p, 1);
        singleLine(observer, p + "-other", 1, 10);
        var wrote = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var injected = new IllegalStateException("abort before commit");
        try (var first = connect(); var second = connect(); var pool = Executors.newFixedThreadPool(2)) {
            int owner = ZeroCash.scalar(first, "SELECT SESSION_ID()");
            int waiter = ZeroCash.scalar(second, "SELECT SESSION_ID()");
            var large = pool.submit(() -> {
                try {
                    return reserve(first, p + "-b", "B", 1, () -> {
                        wrote.countDown();
                        waitFor(release);
                        if (abort) throw injected;
                    }, () -> {});
                } catch (IllegalStateException e) {
                    if (e != injected) throw e;
                    return null;
                }
            });
            try {
                waitFor(wrote);
                // B still holds the payment lock. The zero-cent return needs only its own line.
                equal(reserve(observer, p + "-a", "Z", 2), ZERO);
                accept(observer, p);
                try (var impatient = connect(); var s = impatient.createStatement()) {
                    s.execute("SET LOCK_TIMEOUT 150");
                    try {
                        reserve(impatient, p + "-a", "T", 1);
                        throw new AssertionError("tail ignored payment lock");
                    } catch (SQLException timeout) {
                        equal(timeout.getErrorCode(), 50200);
                        equal(impatient.getAutoCommit(), true);
                    }
                }
                equal(attempt(observer, p + "-a", "T"), null);
                equal(line(observer, p + "-a", false), new Line(3, 1, 2, 0, null));
                var tail = pool.submit(() -> {
                    if (abort) return reserve(second, p + "-a", "T", 1);
                    noTail(second, p);
                    return null;
                });
                try {
                    String blocked = "SELECT COUNT(*) FROM INFORMATION_SCHEMA.SESSIONS WHERE SESSION_ID="
                            + waiter + " AND BLOCKER_ID=" + owner;
                    long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(4);
                    while (ZeroCash.scalar(observer, blocked) != 1) {
                        if (System.nanoTime() > until) throw new AssertionError("payment lock wait not observed");
                        Thread.sleep(5);
                    }
                    audit(observer, p, 1, 0, 0); // no dirty read of B
                    equal(reserve(observer, p + "-other", "X", 1), new Attempt(1, 10, "PENDING"));
                    equal(settle(observer, p + "-other", "X", Result.SUCCESS), true);
                    equal(tail.isDone(), false);
                } finally {
                    release.countDown();
                }
                equal(large.get(10, TimeUnit.SECONDS), abort ? null : LARGE);
                equal(tail.get(10, TimeUnit.SECONDS), abort ? TAIL : null);
            } finally {
                release.countDown();
            }
        }
        if (abort) {
            equal(attempt(observer, p + "-b", "B"), null);
            equal(line(observer, p + "-b", false), new Line(1, 999, 0, 0, null));
        } else {
            audit(observer, p, 1, 999, 0);
            ZeroCash.reject("abort settlement", () -> settle(observer, p + "-b", "B", Result.FAILED,
                    () -> { throw new IllegalStateException("abort settlement"); }));
            noTail(observer, p);
            audit(observer, p, 1, 999, 0);
            equal(settle(observer, p + "-b", "B", Result.FAILED), true);
            equal(settle(observer, p + "-b", "B", Result.FAILED), false);
            equal(reserve(observer, p + "-a", "T", 1), TAIL);
        }
        audit(observer, p, 1, 1, 0);
        equal(settle(observer, p + "-a", "T", Result.SUCCESS), true);
        ZeroCash.reject(FULL, () -> reserve(observer, p + "-b", "B2", 1));
        audit(observer, p, 1, 0, 1);
        System.out.println("PASS lock: accepted 2/0, tail timeout=50200 no slot, other payment completed, B " + (abort
                ? "rolled back, waiting A took 1" : "committed, A refused until FAILED committed")
                + ", available=998 cannot cover 999");
    }

    public static void main(String[] args) throws Exception {
        url = "jdbc:h2:file:" + Path.of(args[1]).toAbsolutePath() + ";WRITE_DELAY=0;LOCK_TIMEOUT=8000";
        try (var db = connect(); var init = db.createStatement(); var observer = connect()) {
            equal(db.getMetaData().getDatabaseProductVersion().startsWith("2.3.232 "), true);
            for (String sql : Files.readString(Path.of(args[0])).split(";"))
                if (!sql.isBlank()) init.execute(sql);
            ZeroCash.sqlFailure("23513", () -> {
                update(db, "INSERT INTO payment_budget VALUES('invalid',1000,1001)");
                return null;
            });
            ZeroCash.sqlFailure("23506", () -> {
                update(db, "INSERT INTO order_line(payment_id,id,total_units,paid_cents) VALUES('missing','bad',1,1)");
                return null;
            });
            db.setTransactionIsolation(Connection.TRANSACTION_REPEATABLE_READ);
            ZeroCash.reject("payment budget requires READ_COMMITTED", () -> reserve(db, "late", "X", 1));
            equal(attempt(observer, "late", "X"), null);
            db.setTransactionIsolation(Connection.TRANSACTION_READ_COMMITTED);
            System.out.println("PASS input: excessive prior, unknown payment and non-READ_COMMITTED cash writer refused");
            prepare(db, observer);
            race(observer, "won", false);
            race(observer, "lost", true);
        }
        url += ";IFEXISTS=TRUE";
        try (var db = connect(); var observer = connect()) {
            audit(observer, "full", 1, 999, 0);
            noTail(db, "full");
            equal(settle(db, "full-b", "B", Result.SUCCESS), true);
            equal(settle(db, "full-b", "B", Result.SUCCESS), false);
            equal(line(observer, "full-b", false).pending(), null);
            noTail(db, "full");
            audit(observer, "full", 1, 0, 999);
            audit(observer, "exact", 0, 0, 1000);
            audit(observer, "won", 1, 0, 1);
            audit(observer, "lost", 1, 0, 1);
            System.out.println("PASS reopen: B pending then success once, 1+999 still full, no tail, all budgets reconciled");
        }
    }
}
