import java.nio.file.Path;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.List;
import java.util.Map;

/** Lose the worker while posting a verified result, then rebuild the query list from H2. */
final class SplitRecovery extends Verify {
    enum Cut { BEFORE, AFTER }

    static void audit(Connection db, boolean posted) throws SQLException {
        VerifySplit.audit(db, "A", "SUCCESS", null, 600);
        VerifySplit.audit(db, "B", posted ? "SUCCESS" : "PENDING", posted ? null : "S", posted ? 200 : 0);
        VerifySplit.audit(db, "C", "FAILED", "C2", 0);
        equal(attempt(db, "C", "C2"), new Attempt(1, 200, "PENDING"));
        VerifySplit.totals(db, posted ? 800 : 600, posted ? 200 : 400);
    }

    static void setup(Connection db) throws SQLException {
        update(db, "INSERT INTO payment_budget VALUES('pay',1001,1)");
        for (var item : VerifySplit.ITEMS)
            update(db, "INSERT INTO order_line(payment_id,id,total_units,paid_cents) VALUES('pay',?,1,?)",
                    item.lineId(), VerifySplit.result(item.lineId(), Result.SUCCESS).cents());
        update(db, "INSERT INTO order_line(payment_id,id,total_units,paid_cents) VALUES('pay','D',1,1)");
        equal(BatchRefund.reserveSplit(db, "pay", "S", VerifySplit.ITEMS, VerifySplit.REFS).created(), true);
        equal(VerifySplit.post(db, "A", Result.SUCCESS), true);
        equal(VerifySplit.post(db, "C", Result.FAILED), true);
        // A different, separately approved request now owns C. Never infer S from that slot.
        equal(reserve(db, "C", "C2", 1), new Attempt(1, 200, "PENDING"));
        VerifyBatch.seed(db, "other", 0, false);
        BatchRefund.reserveSplit(db, "other", "S", VerifyBatch.pair("other"),
                Map.of("other-a", "x1", "other-b", "x2"));
        VerifyBatch.seed(db, "whole", 0, false);
        BatchRefund.reserveBatch(db, "whole", "S", VerifyBatch.pair("whole"));
        audit(db, false);
    }

    static void worker(Path file, Cut cut) throws Exception {
        url = CrashRecovery.database(file, false) + ";IFEXISTS=TRUE";
        try (var db = connect()) {
            CrashRecovery.verifyDelay(db, false);
            audit(db, false);
            var intercepted = CrashRecovery.atCommit(db, cut, cut == Cut.BEFORE, () -> audit(db, true));
            VerifySplit.post(intercepted, "B", Result.SUCCESS);
            throw new AssertionError("unexpected worker return");
        }
    }

    static List<String> pending(Connection db, boolean posted) throws SQLException {
        var snapshot = BatchRefund.inspectSplit(db, "pay", "S");
        equal(snapshot, List.of(new BatchRefund.Child("A", "r1", 1, 600, "SUCCESS"),
                new BatchRefund.Child("B", "r2", 1, 200, posted ? "SUCCESS" : "PENDING"),
                new BatchRefund.Child("C", "r3", 1, 200, "FAILED")));
        return snapshot.stream().filter(row -> row.status().equals("PENDING"))
                .map(BatchRefund.Child::ref).toList();
    }

    // Negative controls on isolated fixture rows. Never repair real slots by guessing.
    static void rejectUnsafeReads(Connection db) throws SQLException {
        db.setAutoCommit(false);
        try {
            ZeroCash.reject("inspect on a fresh READ_COMMITTED connection",
                    () -> BatchRefund.inspectSplit(db, "pay", "S"));
        } finally {
            db.rollback();
            db.setAutoCommit(true);
        }
        update(db, "UPDATE order_line SET pending_id=NULL WHERE id='other-a' AND pending_id='S'");
        ZeroCash.reject("inconsistent pending slot", () -> BatchRefund.inspectSplit(db, "other", "S"));
        update(db, "UPDATE order_line SET pending_id='S' WHERE id='other-a' AND pending_id IS NULL");
        System.out.println("PASS refused caller transaction and missing pending slot");
    }

    static void recover(Cut cut) throws SQLException {
        boolean posted = cut == Cut.AFTER;
        try (var db = connect()) {
            audit(db, posted);
            ZeroCash.reject("unknown batch", () -> BatchRefund.inspectSplit(db, "pay", "absent"));
            ZeroCash.reject("not a split refund", () -> BatchRefund.inspectSplit(db, "whole", "S"));
            var refs = pending(db, posted);
            equal(refs, posted ? List.of() : List.of("r2"));
            ZeroCash.reject("insufficient payment budget", () -> reserve(db, "D", "extra", 1));
            if (!posted) {
                equal(VerifySplit.post(db, "B", Result.UNKNOWN), false);
                equal(pending(db, false), refs);
                ZeroCash.reject("another refund is unresolved", () -> reserve(db, "B", "new", 1));
            }
            // Independently supplied synthetic evidence, never derived from a PENDING balance.
            var evidence = new BatchRefund.PartResult("pay", "S", "B", "r2", 1, 200, Result.SUCCESS);
            equal(BatchRefund.settlePart(db, evidence), !posted);
            equal(BatchRefund.settlePart(db, evidence), false);
            ZeroCash.reject("conflicting terminal outcome", () -> VerifySplit.post(db, "B", Result.FAILED));
            System.out.println("PASS " + cut + " query=" + refs + " writes=" + (posted ? 0 : 1)
                    + " replay=0 conflict=rejected");
        }
        try (var db = connect()) {
            equal(pending(db, true), List.of());
            audit(db, true);
            equal(BatchRefund.inspectSplit(db, "other", "S").stream()
                    .map(BatchRefund.Child::ref).toList(), List.of("x1", "x2"));
            ZeroCash.reject("insufficient payment budget", () -> reserve(db, "D", "extra", 1));
            System.out.println("PASS reopen S=800 r3=FAILED C2=200-held history=1 extra=denied other=[x1, x2]");
        }
    }

    public static void main(String[] args) throws Exception {
        if (args.length == 3 && args[0].equals("--worker")) {
            worker(Path.of(args[1]), Cut.valueOf(args[2]));
            return;
        }
        Runtime.getRuntime().addShutdownHook(new Thread(() -> stopChild(activeChild)));
        for (var cut : Cut.values()) {
            var file = Path.of(args[1]).resolve("parts-" + cut);
            CrashRecovery.prepare(Path.of(args[0]), file, false);
            try (var db = connect()) {
                setup(db);
                rejectUnsafeReads(db);
            }
            CrashRecovery.killAt(file, cut, SplitRecovery.class);
            recover(cut);
        }
    }
}
