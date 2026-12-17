import java.sql.*;
import java.util.*;

/** One local request per (payment, request ID), with one authoritative cash outcome. */
final class BatchRefund extends Verify {
    record Item(String lineId, int units) {}
    record Receipt(long cents, String status, boolean created) {}

    private static TreeMap<String, Integer> normalize(String payment, String id, List<Item> items) {
        if (payment == null || payment.isBlank() || id == null || id.isBlank()
                || items == null || items.size() < 2)
            throw new IllegalArgumentException("missing batch identity or lines");
        var quantities = new TreeMap<String, Integer>();
        for (Item item : items) {
            if (item == null || item.lineId == null || item.lineId.isBlank() || item.units < 1
                    || quantities.putIfAbsent(item.lineId, item.units) != null)
                throw new IllegalArgumentException("invalid or duplicate batch line");
        }
        return quantities;
    }

    // Both transitions lock the complete set in the same natural String order.
    private static Map<String, Line> lockLines(Connection c, String payment, Set<String> keys)
            throws SQLException {
        var lines = new LinkedHashMap<String, Line>();
        for (String key : keys) lines.put(key, line(c, key, true, payment));
        return lines;
    }

    // After the payment lock, read the WHOLE original request, not just overlapping lines.
    private static Map<String, Attempt> load(Connection c, String payment, String id,
                                             Map<String, Integer> quantities) throws SQLException {
        var saved = new TreeMap<String, Attempt>();
        try (var q = c.prepareStatement("""
                SELECT a.line_id,a.units,a.cents,a.status FROM refund_attempt a
                JOIN order_line l ON l.id=a.line_id
                WHERE l.payment_id=? AND a.id=? AND a.is_batch
                """)) {
            q.setString(1, payment);
            q.setString(2, id);
            try (var rows = q.executeQuery()) {
                while (rows.next()) {
                    String key = rows.getString(1);
                    var part = new Attempt(rows.getInt(2), rows.getInt(3), rows.getString(4));
                    if (!Objects.equals(quantities.get(key), part.units()))
                        throw new IllegalArgumentException("batch contents changed");
                    if (!saved.isEmpty() && !saved.firstEntry().getValue().status().equals(part.status()))
                        throw new IllegalStateException("mixed batch states");
                    saved.put(key, part);
                }
            }
        }
        if (!saved.isEmpty() && !saved.keySet().equals(quantities.keySet()))
            throw new IllegalArgumentException("batch contents changed");
        return saved;
    }

    private static Receipt receipt(Map<String, Attempt> parts, boolean created) {
        long total = parts.values().stream().mapToLong(Attempt::cents).sum();
        return new Receipt(total, parts.values().iterator().next().status(), created);
    }

    static Receipt reserveBatch(Connection c, String payment, String id, List<Item> items)
            throws SQLException {
        var quantities = normalize(payment, id, items);
        return inTransaction(c, () -> {
            var lines = lockLines(c, payment, quantities.keySet());
            Budget budget = lockPayment(c, quantities.firstKey());
            var parts = load(c, payment, id, quantities);
            if (!parts.isEmpty()) return receipt(parts, false);
            for (var entry : lines.entrySet()) {
                String key = entry.getKey();
                if (attempt(c, key, id) != null)
                    throw new IllegalArgumentException("request ID used on single line");
                int units = quantities.get(key);
                int cents = refundCents(entry.getValue(), units);
                if (cents <= 0) throw new IllegalArgumentException("batch requires positive cash on every line");
                parts.put(key, new Attempt(units, cents, "PENDING"));
            }
            Receipt result = receipt(parts, true);
            checkBudget(c, budget, result.cents);
            for (var entry : parts.entrySet()) {
                String key = entry.getKey();
                Attempt part = entry.getValue();
                update(c, """
                        INSERT INTO refund_attempt(line_id,id,units,cents,status,is_batch)
                        VALUES(?,?,?,?,'PENDING',TRUE)
                        """, key, id, part.units(), part.cents());
                update(c, "UPDATE order_line SET pending_id=? WHERE id=? AND pending_id IS NULL", id, key);
            }
            return result;
        });
    }

    static boolean settleBatch(Connection c, String payment, String id, List<Item> items,
                               long cents, Result outcome) throws SQLException {
        var quantities = normalize(payment, id, items);
        Objects.requireNonNull(outcome);
        return inTransaction(c, () -> {
            lockLines(c, payment, quantities.keySet());
            lockPayment(c, quantities.firstKey());
            var parts = load(c, payment, id, quantities);
            if (parts.isEmpty()) throw new IllegalArgumentException("unknown batch");
            Receipt saved = receipt(parts, false);
            if (cents != saved.cents) throw new IllegalArgumentException("batch amount mismatch");
            if (outcome == Result.UNKNOWN || saved.status.equals(outcome.name())) return false;
            if (!saved.status.equals("PENDING"))
                throw new IllegalStateException("conflicting terminal outcome");
            for (var entry : parts.entrySet()) {
                String key = entry.getKey();
                Attempt part = entry.getValue();
                update(c, """
                        UPDATE refund_attempt SET status=?
                        WHERE line_id=? AND id=? AND is_batch AND status='PENDING'
                        """, outcome.name(), key, id);
                update(c, """
                        UPDATE order_line SET refunded_units=refunded_units+?,
                            refunded_cents=refunded_cents+?,pending_id=NULL
                        WHERE id=? AND pending_id=?
                        """, outcome == Result.SUCCESS ? part.units() : 0,
                        outcome == Result.SUCCESS ? part.cents() : 0, key, id);
            }
            return true;
        });
    }
}
