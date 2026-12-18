import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.List;
import java.util.Map;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

/** Real H2 transactions; the caller supplies synthetic per-child channel evidence. */
final class VerifySplit extends Verify {
    static final List<BatchRefund.Item> ITEMS = List.of(new BatchRefund.Item("A", 1),
            new BatchRefund.Item("B", 1), new BatchRefund.Item("C", 1));
    static final Map<String, String> REFS = Map.of("A", "r1", "B", "r2", "C", "r3");

    static BatchRefund.PartResult result(String line, Result outcome) {
        return new BatchRefund.PartResult("pay", "S", line, REFS.get(line), 1,
                line.equals("A") ? 600 : 200, outcome);
    }

    static boolean post(Connection c, String line, Result outcome) throws SQLException {
        return BatchRefund.settlePart(c, result(line, outcome));
    }

    // Read the committed detail, the owning slot and the cumulative refund independently.
    static void audit(Connection c, String key, String state, String slot, int credited) throws SQLException {
        int amount = key.equals("A") ? 600 : 200;
        equal(line(c, key, false), new Line(1, amount, credited == 0 ? 0 : 1, credited, slot));
        try (var q = c.prepareStatement("""
                SELECT units,cents,status,part_ref FROM refund_attempt
                WHERE line_id=? AND id='S' AND is_batch
                """)) {
            q.setString(1, key);
            try (var rows = q.executeQuery()) {
                equal(rows.next(), true);
                equal(rows.getInt(1), 1);
                equal(rows.getInt(2), amount);
                equal(rows.getString(3), state);
                equal(rows.getString(4), REFS.get(key));
                equal(rows.next(), false);
            }
        }
    }

    static void totals(Connection c, int success, int pending) throws SQLException {
        try (var q = c.createStatement(); var rows = q.executeQuery("""
                SELECT SUM(CASE WHEN a.status='SUCCESS' THEN a.cents ELSE 0 END),
                       SUM(CASE WHEN a.status='PENDING' THEN a.cents ELSE 0 END)
                FROM refund_attempt a JOIN order_line l ON l.id=a.line_id
                WHERE l.payment_id='pay'
                """)) {
            equal(rows.next(), true);
            equal(rows.getLong(1), (long) success);
            equal(rows.getLong(2), (long) pending);
        }
    }

    static void prepare(Connection db, Connection observer) throws Exception {
        update(db, "INSERT INTO payment_budget VALUES('pay',1001,1)");
        String sql = "INSERT INTO order_line(payment_id,id,total_units,paid_cents) VALUES('pay',?,1,?)";
        for (var item : ITEMS) update(db, sql, item.lineId(), result(item.lineId(), Result.SUCCESS).cents());
        update(db, sql, "D", 1);
        ZeroCash.reject("invalid child references", () -> BatchRefund.reserveSplit(db, "pay", "S",
                ITEMS, Map.of("A", "r1", "B", "r2", "C", "r2")));
        ZeroCash.reject("invalid child references", () -> BatchRefund.reserveSplit(db, "pay", "S",
                ITEMS, Map.of("A", "r1", "B", "r2")));
        equal(BatchRefund.reserveSplit(db, "pay", "S", ITEMS, REFS).created(), true);
        totals(observer, 0, 1000);
        for (var item : ITEMS) audit(observer, item.lineId(), "PENDING", "S", 0);
        ZeroCash.reject("insufficient payment budget", () -> reserve(db, "D", "extra", 1));
        ZeroCash.reject("batch mode or child reference changed",
                () -> BatchRefund.reserveBatch(db, "pay", "S", ITEMS));
        ZeroCash.reject("batch mode or child reference changed",
                () -> BatchRefund.settleBatch(db, "pay", "S", ITEMS, 1000, Result.SUCCESS));
        ZeroCash.reject("use batch operation", () -> settle(db, "B", "S", Result.SUCCESS));
        ZeroCash.reject("batch mode or child reference changed", () -> BatchRefund.reserveSplit(db,
                "pay", "S", ITEMS, Map.of("A", "r1", "B", "r3", "C", "r2")));
        ZeroCash.reject("unknown child", () -> BatchRefund.settlePart(db,
                new BatchRefund.PartResult("pay", "S", "C", "r2", 1, 200, Result.SUCCESS)));
        ZeroCash.reject("child quantity or amount mismatch", () -> BatchRefund.settlePart(db,
                new BatchRefund.PartResult("pay", "S", "C", "r3", 1, 199, Result.UNKNOWN)));
        ZeroCash.reject("child quantity or amount mismatch", () -> BatchRefund.settlePart(db,
                new BatchRefund.PartResult("pay", "S", "C", "r3", 2, 200, Result.SUCCESS)));
        ZeroCash.reject("line belongs to different payment", () -> BatchRefund.settlePart(db,
                new BatchRefund.PartResult("other", "S", "B", "r2", 1, 200, Result.SUCCESS)));
        ZeroCash.reject("unknown child", () -> BatchRefund.settlePart(db,
                new BatchRefund.PartResult("pay", "wrong", "B", "r2", 1, 200, Result.SUCCESS)));
        ZeroCash.reject("batch contents changed", () -> BatchRefund.reserveSplit(db, "pay", "S",
                ITEMS.subList(0, 2), Map.of("A", "r1", "B", "r2")));
        VerifyBatch.seed(db, "other", 0, false);
        var pair = VerifyBatch.pair("other");
        var reused = Map.of("other-a", "fresh", "other-b", "r3");
        ZeroCash.sqlFailure("23505", () -> BatchRefund.reserveSplit(db, "other", "S", pair, reused));
        VerifyBatch.audit(observer, "other", "S", null, null);
        BatchRefund.reserveBatch(db, "other", "S", pair);
        ZeroCash.reject("batch mode or child reference changed",
                () -> BatchRefund.reserveSplit(db, "other", "S", pair, reused));
        ZeroCash.reject("unknown child", () -> BatchRefund.settlePart(db,
                new BatchRefund.PartResult("other", "S", "other-a", "fresh", 1, 600, Result.FAILED)));
        VerifyBatch.audit(observer, "other", "S", "PENDING", "S");
        System.out.println("PASS reserved 600+200+200; swapped IDs and wrong modes rejected; duplicate child 23505 rolled back both rows");

        try (var ddl = db.createStatement()) {
            ddl.execute("ALTER TABLE order_line ADD CONSTRAINT stop_a CHECK (id <> 'A' OR refunded_cents=0)");
            ZeroCash.sqlFailure("23513", () -> post(db, "A", Result.SUCCESS));
            audit(observer, "A", "PENDING", "S", 0);
            totals(observer, 0, 1000);
            ddl.execute("ALTER TABLE order_line DROP CONSTRAINT stop_a");
        }
        race(observer);
        equal(post(db, "B", Result.UNKNOWN), false);
        ZeroCash.reject("another refund is unresolved", () -> reserve(db, "B", "next", 1));
        ZeroCash.reject("insufficient payment budget", () -> reserve(db, "D", "extra", 1));
        equal(post(db, "C", Result.FAILED), true);
        audit(observer, "A", "SUCCESS", null, 600);
        audit(observer, "B", "PENDING", "S", 0);
        audit(observer, "C", "FAILED", null, 0);
        totals(observer, 600, 200);
        System.out.println("PASS A SUCCESS 600, B UNKNOWN holds 200, C FAILED releases 200; history=1, available=200");
    }

    static void race(Connection observer) throws Exception {
        try (var owner = connect(); var left = connect(); var right = connect();
             var pool = Executors.newFixedThreadPool(2)) {
            int holder = ZeroCash.scalar(owner, "SELECT SESSION_ID()");
            int first = ZeroCash.scalar(left, "SELECT SESSION_ID()");
            int second = ZeroCash.scalar(right, "SELECT SESSION_ID()");
            owner.setAutoCommit(false);
            line(owner, "A", true);
            var a = pool.submit(() -> post(left, "A", Result.SUCCESS));
            var b = pool.submit(() -> post(right, "A", Result.SUCCESS));
            try {
                VerifyBatch.blocked(observer, first, holder);
                VerifyBatch.blocked(observer, second, holder);
                audit(observer, "A", "PENDING", "S", 0);
            } finally {
                owner.rollback();
            }
            equal(a.get(5, TimeUnit.SECONDS) ^ b.get(5, TimeUnit.SECONDS), true);
        }
        audit(observer, "A", "SUCCESS", null, 600);
        totals(observer, 600, 400);
        System.out.println("PASS after 23513 rollback: two blocked A confirmations, one write, one replay");
    }

    static void resume(Connection db, Connection observer) throws SQLException {
        var replay = BatchRefund.reserveSplit(db, "pay", "S", ITEMS.reversed(), REFS);
        equal(replay.created(), false);
        equal(replay.lines(), Map.of("A", new Attempt(1, 600, "SUCCESS"),
                "B", new Attempt(1, 200, "PENDING"), "C", new Attempt(1, 200, "FAILED")));
        totals(observer, 600, 200);
        equal(post(db, "A", Result.SUCCESS), false);
        // Separate approved application after definitive failure, never an automatic retry.
        equal(reserve(db, "C", "C2", 1), new Attempt(1, 200, "PENDING"));
        equal(post(db, "C", Result.FAILED), false);
        audit(observer, "C", "FAILED", "C2", 0);
        ZeroCash.reject("insufficient payment budget", () -> reserve(db, "D", "extra", 1));
        equal(post(db, "B", Result.SUCCESS), true);
        equal(post(db, "B", Result.SUCCESS), false);
        totals(observer, 800, 200);
        audit(observer, "B", "SUCCESS", null, 200);
        equal(settle(db, "C", "C2", Result.SUCCESS), true);
        equal(settle(db, "C", "C2", Result.SUCCESS), false);
        System.out.println("PASS reopen: mixed replay, late C failure left C2 held; B confirmed once, C2 settled once");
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
            resume(db, observer);
        }
        try (var db = connect()) {
            // An inconsistent old outcome must stop here for investigation, never reopen C.
            ZeroCash.reject("conflicting terminal outcome", () -> post(db, "C", Result.SUCCESS));
            ZeroCash.reject("conflicting terminal outcome", () -> post(db, "A", Result.FAILED));
            audit(db, "A", "SUCCESS", null, 600);
            audit(db, "B", "SUCCESS", null, 200);
            audit(db, "C", "FAILED", null, 200);
            equal(attempt(db, "C", "C2"), new Attempt(1, 200, "SUCCESS"));
            totals(db, 1000, 0);
            ZeroCash.reject("insufficient payment budget", () -> reserve(db, "D", "extra", 1));
            System.out.println("PASS final reopen: original S paid 800, separate C2 paid 200, pending=0, 1+1000=1001; extra cent denied");
        }
    }
}
