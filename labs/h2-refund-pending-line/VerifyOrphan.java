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

            // Fixture only: restore the known pointer and supply a synthetic final failure.
            update(db, "UPDATE order_line SET pending_id='A' WHERE id='failure'");
            equal(settle(db, "failure", "A", Result.FAILED), true);
            equal(reserve(db, "failure", "B", 1), new Attempt(1, 333, "PENDING"));
            equal(reserve(db, "failure", "B", 1), attempt(reader, "failure", "B"));
            equal(line(reader, "failure", false), new Line(3, 1000, 0, 0, "B"));
            System.out.println("A failed after reconciliation; B replay: 333 cents pending");
        }
    }
}
