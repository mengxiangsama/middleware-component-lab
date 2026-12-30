import java.sql.Connection;
import java.sql.SQLException;

/** Offline repair of one missing pointer. Never submit or settle a refund here. */
final class RestorePointer extends Verify {
    // From an independently retained, reviewed single-line cash reservation.
    record Approval(String payment, String key, String request, Line before, int units, int cents) {
        Approval {
            if (payment == null || payment.isBlank() || key == null || key.isBlank()
                    || request == null || request.isBlank() || before == null
                    || before.pending() != null || cents <= 0 || units <= 0)
                throw new IllegalArgumentException("incomplete approval");
        }
    }

    static boolean restore(Connection db, Approval approval) throws SQLException {
        return inTransaction(db, () -> {
            String key = approval.key();
            Line row = line(db, key, true, approval.payment());
            Line actual = new Line(row.totalUnits(), row.paidCents(), row.refundedUnits(),
                                   row.refundedCents(), null);
            if (!actual.equals(approval.before()) || (row.pending() != null
                    && !row.pending().equals(approval.request())))
                throw new IllegalStateException("line snapshot conflict");
            if (refundCents(actual, approval.units()) != approval.cents())
                throw new IllegalStateException("allocation conflict");

            // Count every unresolved kind, including a waiting return or a batch part.
            try (var q = db.prepareStatement("""
                    SELECT id, units, cents, status, is_batch FROM refund_attempt
                    WHERE line_id=? AND status IN ('PENDING','AWAITING_RETURN')
                    """)) {
                q.setString(1, key);
                try (var rows = q.executeQuery()) {
                    if (!rows.next() || !approval.request().equals(rows.getString(1))
                            || approval.units() != rows.getInt(2) || approval.cents() != rows.getInt(3)
                            || !"PENDING".equals(rows.getString(4)) || rows.getBoolean(5) || rows.next())
                        throw new IllegalStateException("no unique matching cash attempt");
                }
            }
            // The original PENDING amount already occupies budget.
            checkBudget(db, key, 0);
            if (row.pending() != null) return false;
            update(db, "UPDATE order_line SET pending_id=? WHERE id=? AND pending_id IS NULL",
                   approval.request(), key);
            return true;
        });
    }
}
