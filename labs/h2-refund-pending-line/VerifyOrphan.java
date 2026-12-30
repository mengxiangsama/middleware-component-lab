import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

/** Simulate an incomplete restore: open attempts survived, line pointers did not. */
final class VerifyOrphan extends Verify {
    public static void main(String[] args) throws Exception {
        url = "jdbc:h2:file:" + Path.of(args[1]).toAbsolutePath() + ";WRITE_DELAY=0";
        try (var db = connect(); var init = db.createStatement()) {
            for (String sql : Files.readString(Path.of(args[0])).split(";"))
                if (!sql.isBlank()) init.execute(sql);
            update(db, "INSERT INTO order_line(payment_id,id,total_units,paid_cents) VALUES(?,?,?,?)",
                   "failure", "extra", 1, 100);
            update(db, "UPDATE order_line SET paid_cents=1 WHERE id='late'");
            equal(reserve(db, "failure", "A", 1), new Attempt(1, 333, "PENDING"));
            equal(reserve(db, "late", "Z", 2), new Attempt(2, 0, "AWAITING_RETURN"));
            for (String id : List.of("failure", "late"))
                update(db, "UPDATE order_line SET pending_id=NULL WHERE id=?", id);
        }
        try (var db = connect(); var reader = connect()) {
            String reason = "reconcile missing pending pointer";
            ZeroCash.reject(reason, () -> reserve(db, "failure", "B", 1));
            ZeroCash.reject(reason, () -> reserve(db, "late", "Y", 2));
            var items = List.of(new BatchRefund.Item("extra", 1), new BatchRefund.Item("failure", 1));
            ZeroCash.reject(reason, () -> BatchRefund.reserveBatch(db, "failure", "G", items));
            equal(line(reader, "failure", false), new Line(3, 1000, 0, 0, null));
            equal(line(reader, "late", false), new Line(3, 1, 0, 0, null));
            equal(line(reader, "extra", false), new Line(1, 100, 0, 0, null));
            equal(attempt(reader, "failure", "A"), new Attempt(1, 333, "PENDING"));
            equal(attempt(reader, "late", "Z"), new Attempt(2, 0, "AWAITING_RETURN"));
            try (var q = reader.createStatement();
                 var rows = q.executeQuery("SELECT COUNT(*) FROM refund_attempt")) {
                rows.next();
                equal(rows.getInt(1), 2);
            }
            System.out.println("reopened: cash, zero and batch blocked; original attempts: 2");

            var before = new Line(3, 1000, 0, 0, null);
            var approved = new RestorePointer.Approval("failure", "failure", "A", before, 1, 333);
            String mismatch = "no unique matching cash attempt";
            ZeroCash.reject(mismatch, () -> RestorePointer.restore(db,
                    new RestorePointer.Approval("failure", "failure", "X", before, 1, 333)));
            ZeroCash.reject("allocation conflict", () -> RestorePointer.restore(db,
                    new RestorePointer.Approval("failure", "failure", "A", before, 1, 334)));
            ZeroCash.reject("line belongs to different payment", () -> RestorePointer.restore(db,
                    new RestorePointer.Approval("late", "failure", "A", before, 1, 333)));
            update(db, "INSERT INTO refund_attempt(line_id,id,units,cents,status) VALUES(?,?,?,?,?)",
                   "failure", "other", 1, 333, "PENDING");
            ZeroCash.reject(mismatch, () -> RestorePointer.restore(db, approved));
            equal(line(reader, "failure", false), before);
            // Remove only the deliberately injected duplicate in this disposable fixture.
            update(db, "DELETE FROM refund_attempt WHERE line_id='failure' AND id='other'");
            update(db, "UPDATE payment_budget SET prior_refunded_cents=668 WHERE id='failure'");
            ZeroCash.reject("insufficient payment budget", () -> RestorePointer.restore(db, approved));
            equal(line(reader, "failure", false), before);
            update(db, "UPDATE payment_budget SET prior_refunded_cents=667 WHERE id='failure'");
            equal(RestorePointer.restore(db, approved), true);
            try (var retry = connect()) {
                equal(RestorePointer.restore(retry, approved), false);
            }
            equal(line(reader, "failure", false), new Line(3, 1000, 0, 0, "A"));
            equal(attempt(reader, "failure", "A"), new Attempt(1, 333, "PENDING"));
            ZeroCash.reject("another refund is unresolved", () -> reserve(db, "failure", "B", 1));
            System.out.println("wrong identity, amount, ambiguity and short budget blocked");
            System.out.println("A restored once at exact budget; 333 pending, B blocked");
            equal(settle(db, "failure", "A", Result.FAILED), true);
            equal(reserve(db, "failure", "B", 1), new Attempt(1, 333, "PENDING"));
            equal(reserve(db, "failure", "B", 1), attempt(reader, "failure", "B"));
            equal(line(reader, "failure", false), new Line(3, 1000, 0, 0, "B"));
            ZeroCash.reject("line snapshot conflict", () -> RestorePointer.restore(db, approved));
            equal(line(reader, "failure", false).pending(), "B");
            System.out.println("A failed after reconciliation; B replay: 333 cents pending");
        }
    }
}
