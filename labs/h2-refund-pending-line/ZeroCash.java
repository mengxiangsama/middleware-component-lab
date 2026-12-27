import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.List;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

/** Local return decisions and positive cash outcomes are synthetic, never network requests. */
final class ZeroCash extends Verify {
    static final Attempt WAIT = new Attempt(2, 0, "AWAITING_RETURN");
    static final Attempt ACCEPTED = new Attempt(2, 0, "RETURNED_NO_CASH");
    static final Attempt REJECTED = new Attempt(2, 0, "RETURN_REJECTED");
    static final Line HELD = new Line(3, 1, 0, 0, "A");
    static final ReturnEvidence FIRST = accepted("tiny", "receipt-A");

    static ReturnEvidence accepted(String key, String reference) {
        return new ReturnEvidence(key, "A", 2, reference, Decision.ACCEPTED);
    }

    static void reject(String reason, Work<?> operation) throws SQLException {
        try {
            operation.run();
            throw new AssertionError("unexpected success: " + reason);
        } catch (IllegalArgumentException | IllegalStateException ex) {
            equal(ex.getMessage(), reason);
        }
    }

    static void sqlFailure(String expected, Work<?> operation) throws SQLException {
        try {
            operation.run();
            throw new AssertionError("missing SQL failure " + expected);
        } catch (SQLException ex) {
            equal(ex.getSQLState(), expected);
        }
    }

    static void boundaryChecks(Connection db, Connection other) throws SQLException {
        reject("missing line ID", () -> reserve(db, " ", "A", 2));
        reject("missing request ID", () -> reserve(db, "tiny", " ", 2));
        equal(scalar(other, "SELECT COUNT(*) FROM refund_attempt"), 0);

        // A zero delta can also occur between two positive refunds.
        singleLine(db, "middle", 4, 2);
        equal(reserve(db, "middle", "M1", 2), new Attempt(2, 1, "PENDING"));
        equal(settle(db, "middle", "M1", Result.SUCCESS), true);
        equal(reserve(db, "middle", "M2", 1), new Attempt(1, 0, "AWAITING_RETURN"));
        equal(decideReturn(db, "middle", "M2",
                new ReturnEvidence("middle", "M2", 1, "receipt-middle", Decision.ACCEPTED)), true);
        equal(line(other, "middle", false), new Line(4, 2, 3, 1, null));
        equal(reserve(db, "middle", "M3", 1), new Attempt(1, 1, "PENDING"));
        equal(settle(db, "middle", "M3", Result.SUCCESS), true);
        equal(line(other, "middle", false), new Line(4, 2, 4, 2, null));
        System.out.println("PASS blank IDs refused, middle zero delta: 1 + 0 + 1 cents, confirmed 4 units/2 cents");
    }

    static int pendingCash(Connection db) throws SQLException {
        return scalar(db, """
                SELECT COUNT(*) FROM refund_attempt a JOIN order_line l
                  ON a.line_id=l.id AND a.id=l.pending_id
                WHERE a.status='PENDING' AND a.cents>0
                """);
    }

    static void waiting(Connection db, Connection other) throws SQLException {
        equal(reserve(db, "tiny", "A", 2), WAIT);
        equal(reserve(db, "tiny", "A", 2), WAIT);
        reject("same request ID, different units", () -> reserve(db, "tiny", "A", 1));
        for (Result outcome : Result.values()) {
            reject("not a cash refund", () -> settle(db, "tiny", "A", outcome));
        }
        reject("another refund is unresolved", () -> reserve(other, "tiny", "B", 1));
        reject("return identity mismatch", () -> decideReturn(db, "tiny", "A", null));
        reject("return identity mismatch", () -> decideReturn(db, "tiny", "A", accepted("other", "r")));
        reject("return identity mismatch", () -> decideReturn(db, "tiny", "B", FIRST));
        reject("return quantity or amount mismatch", () -> decideReturn(db, "tiny", "A",
                new ReturnEvidence("tiny", "A", 1, "r", Decision.ACCEPTED)));
        reject("incomplete return evidence", () -> accepted("tiny", " "));
        reject("incomplete return evidence", () -> new ReturnEvidence("tiny", "A", 2, "r", null));
        sqlFailure("23513", () -> {
            update(db, "UPDATE refund_attempt SET status='SUCCESS' WHERE line_id='tiny' AND id='A'");
            return null;
        });
        equal(line(other, "tiny", false), HELD);
        equal(attempt(other, "tiny", "A"), WAIT);
        equal(attempt(other, "tiny", "B"), null);
        equal(reference(other, "tiny", "A"), null);
        equal(pendingCash(other), 0);
        System.out.println("PASS A=2 units/0 cents AWAITING_RETURN, cash outcomes and invalid evidence refused, B blocked");
    }

    static void afterReopen(Connection db, Connection other) throws SQLException {
        equal(line(other, "tiny", false), HELD);
        equal(attempt(other, "tiny", "A"), WAIT);
        try (var ddl = other.createStatement()) {
            // DDL is deliberately outside the business transaction.
            ddl.execute("ALTER TABLE order_line ADD CONSTRAINT stop_units CHECK (id <> 'tiny' OR refunded_units=0)");
            sqlFailure("23513", () -> decideReturn(db, "tiny", "A", FIRST));
            equal(attempt(other, "tiny", "A"), WAIT);
            equal(reference(other, "tiny", "A"), null);
            equal(line(other, "tiny", false), HELD);
            ddl.execute("ALTER TABLE order_line DROP CONSTRAINT stop_units");
        }
        equal(decideReturn(db, "tiny", "A", FIRST), true);
        equal(reference(other, "tiny", "A"), FIRST.reference());
        equal(line(other, "tiny", false), new Line(3, 1, 2, 0, null));
        equal(reserve(db, "tiny", "A", 2), ACCEPTED);
        reject("conflicting return evidence", () -> decideReturn(db, "tiny", "A", accepted("tiny", "another")));
        reject("conflicting return evidence", () -> decideReturn(db, "tiny", "A",
                new ReturnEvidence("tiny", "A", 2, FIRST.reference(), Decision.REJECTED)));
        System.out.println("PASS reopen: 23513 rolled back receipt and decision, retry counted 2 units/0 cents once");

        equal(reserve(db, "tiny", "B", 1), new Attempt(1, 1, "PENDING"));
        reject("return quantity or amount mismatch", () -> decideReturn(db, "tiny", "B",
                new ReturnEvidence("tiny", "B", 1, "wrong-kind", Decision.ACCEPTED)));
        equal(settle(db, "tiny", "B", Result.UNKNOWN), false);
        equal(pendingCash(other), 1);
        equal(decideReturn(other, "tiny", "A", FIRST), false);
        reject("not a cash refund", () -> settle(db, "tiny", "A", Result.SUCCESS));
        equal(line(other, "tiny", false), new Line(3, 1, 2, 0, "B"));
        equal(settle(db, "tiny", "B", Result.SUCCESS), true);
        equal(settle(db, "tiny", "B", Result.SUCCESS), false);
        reject("invalid units", () -> reserve(db, "tiny", "C", 1));
        System.out.println("PASS late A replay kept B pending, B=1 cent settled once, excess units refused");
    }

    static void rejection(Connection db, Connection other) throws SQLException {
        equal(reserve(db, "declined", "A", 2), WAIT);
        for (String padded : List.of("receipt-A ", " receipt-A", "\treceipt-A", "receipt-A\u00a0")) {
            reject("padded return reference",
                    () -> decideReturn(db, "declined", "A", accepted("declined", padded)));
            equal(line(other, "declined", false), HELD);
            equal(attempt(other, "declined", "A"), WAIT);
            equal(reference(other, "tiny", "A"), FIRST.reference());
        }
        System.out.println("PASS 4 padded receipts refused, declined/A still awaiting return, credited=0");
        sqlFailure("23505", () -> decideReturn(db, "declined", "A", accepted("declined", FIRST.reference())));
        equal(line(other, "declined", false), HELD);
        equal(attempt(other, "declined", "A"), WAIT);
        var no = new ReturnEvidence("declined", "A", 2, "receipt-no", Decision.REJECTED);
        equal(decideReturn(db, "declined", "A", no), true);
        equal(decideReturn(db, "declined", "A", no), false);
        equal(reserve(db, "declined", "A", 2), REJECTED);
        equal(line(other, "declined", false), new Line(3, 1, 0, 0, null));
        equal(reserve(db, "declined", "B", 1), new Attempt(1, 0, "AWAITING_RETURN"));
        equal(decideReturn(db, "declined", "B",
                new ReturnEvidence("declined", "B", 1, "receipt-B", Decision.ACCEPTED)), true);
        equal(reserve(db, "declined", "C", 2), new Attempt(2, 1, "PENDING"));
        equal(settle(db, "declined", "C", Result.SUCCESS), true);
        System.out.println("PASS reused receipt 23505, rejection changed no totals, B=0 and C=1 cent");
    }

    static int scalar(Connection c, String query) throws SQLException {
        try (var s = c.createStatement(); var rows = s.executeQuery(query)) {
            equal(rows.next(), true);
            return rows.getInt(1);
        }
    }

    static String compete(Connection c, ReturnEvidence evidence) throws SQLException {
        try {
            return decideReturn(c, evidence.lineId(), "A", evidence) ? "applied" : "replay";
        } catch (IllegalStateException ex) {
            equal(ex.getMessage(), "conflicting return evidence");
            return "conflict";
        }
    }

    static void race(Connection guard, Connection observer, String key, boolean same) throws Exception {
        equal(reserve(guard, key, "A", 2), WAIT);
        var yes = accepted(key, key + "-yes");
        var second = same ? yes : new ReturnEvidence(key, "A", 2, key + "-no", Decision.REJECTED);
        try (var a = connect(); var b = connect(); var pool = Executors.newFixedThreadPool(2)) {
            int owner = scalar(guard, "SELECT SESSION_ID()");
            int one = scalar(a, "SELECT SESSION_ID()");
            int two = scalar(b, "SELECT SESSION_ID()");
            guard.setAutoCommit(false);
            try {
                equal(line(guard, key, true), HELD);
                var left = pool.submit(() -> compete(a, yes));
                var right = pool.submit(() -> compete(b, second));
                try {
                    String blocked = "SELECT COUNT(*) FROM INFORMATION_SCHEMA.SESSIONS " +
                            "WHERE SESSION_ID IN (" + one + "," + two + ") AND BLOCKER_ID=" + owner;
                    long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(4);
                    while (scalar(observer, blocked) != 2) {
                        if (System.nanoTime() > deadline) throw new AssertionError("both writers must wait");
                        Thread.sleep(5);
                    }
                    equal(attempt(observer, key, "A"), WAIT);
                } finally {
                    guard.rollback();
                }
                var outcomes = List.of(left.get(9, TimeUnit.SECONDS), right.get(9, TimeUnit.SECONDS));
                equal(outcomes.contains("applied"), true);
                equal(outcomes.contains(same ? "replay" : "conflict"), true);
            } finally {
                guard.setAutoCommit(true);
            }
        }
        boolean won = yes.reference().equals(reference(observer, key, "A"));
        if (same) equal(won, true);
        if (!won) equal(reference(observer, key, "A"), second.reference());
        equal(attempt(observer, key, "A"), won ? ACCEPTED : REJECTED);
        equal(line(observer, key, false), new Line(3, 1, won ? 2 : 0, 0, null));
        System.out.println("PASS two H2 lock waiters: " + (same ? "one applied, one replay" : "one applied, one conflict"));
    }

    static void audit(Connection db, String key, int localUnits) throws SQLException {
        try (var q = db.prepareStatement("""
                SELECT SUM(CASE WHEN status='RETURNED_NO_CASH' THEN units ELSE 0 END),
                       SUM(CASE WHEN status='SUCCESS' THEN units ELSE 0 END),
                       SUM(CASE WHEN status='SUCCESS' THEN cents ELSE 0 END),
                       SUM(CASE WHEN status IN ('AWAITING_RETURN','PENDING') THEN 1 ELSE 0 END)
                FROM refund_attempt WHERE line_id=?
                """)) {
            q.setString(1, key);
            try (var r = q.executeQuery()) {
                equal(r.next(), true);
                equal(r.getInt(1), localUnits);
                equal(r.getInt(2), 3 - localUnits);
                equal(r.getInt(3), 1);
                equal(r.getInt(4), 0);
            }
        }
        equal(line(db, key, false), new Line(3, 1, 3, 1, null));
    }

    public static void main(String[] args) throws Exception {
        url = "jdbc:h2:file:" + Path.of(args[1]).toAbsolutePath() + ";WRITE_DELAY=0;LOCK_TIMEOUT=8000";
        try (var db = connect(); var init = db.createStatement(); var other = connect()) {
            equal(db.getMetaData().getDatabaseProductVersion().startsWith("2.3.232 "), true);
            for (String sql : Files.readString(Path.of(args[0])).split(";")) {
                if (!sql.isBlank()) init.execute(sql);
            }
            for (String key : List.of("tiny", "declined", "same", "opposite")) {
                singleLine(db, key, 3, 1);
            }
            boundaryChecks(db, other);
            waiting(db, other);
        }
        url += ";IFEXISTS=TRUE";
        try (var db = connect(); var other = connect()) {
            afterReopen(db, other);
            rejection(db, other);
            race(db, other, "same", true);
            race(db, other, "opposite", false);
        }
        try (var db = connect()) {
            equal(decideReturn(db, "tiny", "A", FIRST), false);
            audit(db, "tiny", 2);
            audit(db, "declined", 1);
            equal(pendingCash(db), 0);
            equal(line(db, "middle", false), new Line(4, 2, 4, 2, null));
            System.out.println("PASS reopened audit: tiny=2 local + 1 cash, declined=1 local + 2 cash, each 3 units/1 cent, pending=0");
        }
    }
}
