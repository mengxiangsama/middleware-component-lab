import java.sql.*;
import java.util.*;

/** One local request per (payment, request ID), with either one outcome or a fixed child reference per line. */
final class BatchRefund extends Verify {
    record Item(String lineId, int units) {}
    record Receipt(long cents, String status, boolean created) {}

    record Group(Map<String, Attempt> lines, boolean created) {
        Group { lines = Map.copyOf(lines); }
    }

    // Supply only after verifying the provider, merchant, currency and status semantics.
    record PartResult(String payment, String id, String lineId, String ref,
                      int units, int cents, Result outcome) {}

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

    // Reserve and whole-batch settlement lock every line in natural String order.
    private static Map<String, Line> lockLines(Connection c, String payment, Set<String> keys)
            throws SQLException {
        var lines = new LinkedHashMap<String, Line>();
        for (String key : keys) lines.put(key, line(c, key, true, payment));
        return lines;
    }

    // After the payment lock, read the WHOLE original request, not just overlapping lines.
    private static Map<String, Attempt> load(Connection c, String payment, String id,
                                             Map<String, Integer> quantities,
                                             Map<String, String> refs) throws SQLException {
        var saved = new TreeMap<String, Attempt>();
        try (var q = c.prepareStatement("""
                SELECT a.line_id,a.units,a.cents,a.status,a.part_ref FROM refund_attempt a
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
                    if (!Objects.equals(refs.get(key), rows.getString(5)))
                        throw new IllegalArgumentException("batch mode or child reference changed");
                    if (refs.isEmpty() && !saved.isEmpty()
                            && !saved.firstEntry().getValue().status().equals(part.status()))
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
        Group group = reserveGroup(c, payment, id, items, Map.of());
        return receipt(group.lines(), group.created());
    }

    static Group reserveSplit(Connection c, String payment, String id, List<Item> items,
                              Map<String, String> childRefs) throws SQLException {
        if (childRefs == null || childRefs.isEmpty())
            throw new IllegalArgumentException("missing child references");
        return reserveGroup(c, payment, id, items, Map.copyOf(childRefs));
    }

    // An empty map selects one outcome for the entire batch.
    private static Group reserveGroup(Connection c, String payment, String id, List<Item> items,
                                      Map<String, String> refs) throws SQLException {
        var quantities = normalize(payment, id, items);
        if (!refs.isEmpty() && (!refs.keySet().equals(quantities.keySet())
                || refs.values().stream().anyMatch(ref -> ref.isBlank() || ref.length() > 64)
                || new HashSet<>(refs.values()).size() != refs.size()))
            throw new IllegalArgumentException("invalid child references");
        return inTransaction(c, () -> {
            var lines = lockLines(c, payment, quantities.keySet());
            Budget budget = lockPayment(c, quantities.firstKey());
            var parts = load(c, payment, id, quantities, refs);
            if (!parts.isEmpty()) return new Group(parts, false);
            for (var entry : lines.entrySet()) {
                String key = entry.getKey();
                if (attempt(c, key, id) != null)
                    throw new IllegalArgumentException("request ID used on single line");
                int units = quantities.get(key);
                int cents = reserveCents(c, key, entry.getValue(), units);
                if (cents <= 0) throw new IllegalArgumentException("batch requires positive cash on every line");
                parts.put(key, new Attempt(units, cents, "PENDING"));
            }
            checkBudget(c, budget, parts.values().stream().mapToLong(Attempt::cents).sum());
            for (var entry : parts.entrySet()) {
                String key = entry.getKey();
                Attempt part = entry.getValue();
                update(c, """
                        INSERT INTO refund_attempt(line_id,id,units,cents,status,is_batch,part_ref)
                        VALUES(?,?,?,?,'PENDING',TRUE,?)
                        """, key, id, part.units(), part.cents(), refs.get(key));
                update(c, "UPDATE order_line SET pending_id=? WHERE id=? AND pending_id IS NULL", id, key);
            }
            return new Group(parts, true);
        });
    }

    static boolean settleBatch(Connection c, String payment, String id, List<Item> items,
                               long cents, Result outcome) throws SQLException {
        var quantities = normalize(payment, id, items);
        Objects.requireNonNull(outcome);
        return inTransaction(c, () -> {
            lockLines(c, payment, quantities.keySet());
            lockPayment(c, quantities.firstKey());
            var parts = load(c, payment, id, quantities, Map.of());
            if (parts.isEmpty()) throw new IllegalArgumentException("unknown batch");
            Receipt saved = receipt(parts, false);
            if (cents != saved.cents) throw new IllegalArgumentException("batch amount mismatch");
            if (outcome == Result.UNKNOWN || saved.status.equals(outcome.name())) return false;
            if (!saved.status.equals("PENDING"))
                throw new IllegalStateException("conflicting terminal outcome");
            for (var entry : parts.entrySet())
                apply(c, entry.getKey(), id, entry.getValue(), outcome);
            return true;
        });
    }

    record Child(String lineId, String ref, int units, int cents, String status) {}

    // Rebuild a reconciliation list, never reserve or send. One committed statement
    // keeps the attempt and the owning slot in the same H2 snapshot.
    static List<Child> inspectSplit(Connection c, String payment, String id) throws SQLException {
        if (payment == null || payment.isBlank() || id == null || id.isBlank())
            throw new IllegalArgumentException("missing batch identity");
        if (!c.getAutoCommit() || c.getTransactionIsolation() != Connection.TRANSACTION_READ_COMMITTED)
            throw new IllegalStateException("inspect on a fresh READ_COMMITTED connection");
        var children = new ArrayList<Child>();
        try (var q = c.prepareStatement("""
                SELECT a.line_id,a.part_ref,a.units,a.cents,a.status,l.pending_id
                FROM refund_attempt a JOIN order_line l ON l.id=a.line_id
                WHERE l.payment_id=? AND a.id=? AND a.is_batch ORDER BY a.line_id
                """)) {
            q.setString(1, payment);
            q.setString(2, id);
            try (var rows = q.executeQuery()) {
                while (rows.next()) {
                    String ref = rows.getString(2);
                    if (ref == null) throw new IllegalArgumentException("not a split refund");
                    String state = rows.getString(5);
                    if (state.equals("PENDING") != id.equals(rows.getString(6)))
                        throw new IllegalStateException("inconsistent pending slot");
                    children.add(new Child(rows.getString(1), ref, rows.getInt(3),
                            rows.getInt(4), state));
                }
            }
        }
        if (children.isEmpty()) throw new IllegalArgumentException("unknown batch");
        if (children.size() < 2) throw new IllegalStateException("incomplete split refund");
        return List.copyOf(children);
    }

    // Obtain independently at approval time. The approval is not a channel outcome.
    record ApprovedChild(String lineId, String ref, int units, int cents) {}

    static List<Child> inspectApproved(Connection c, String payment, String id,
                                       List<ApprovedChild> approval) throws SQLException {
        var expected = new HashMap<String, ApprovedChild>();
        var refs = new HashSet<String>();
        if (approval == null || approval.size() < 2)
            throw new IllegalArgumentException("missing split approval");
        for (var part : approval) {
            if (part == null || part.lineId() == null || part.lineId().isBlank()
                    || part.ref() == null || part.ref().isBlank()
                    || part.units() <= 0 || part.cents() <= 0
                    || !refs.add(part.ref()) || expected.put(part.lineId(), part) != null)
                throw new IllegalArgumentException("invalid split approval");
        }
        var saved = inspectSplit(c, payment, id);
        for (var child : saved) {
            var identity = new ApprovedChild(child.lineId(), child.ref(), child.units(), child.cents());
            if (!identity.equals(expected.remove(child.lineId())))
                throw new IllegalStateException("unexpected split detail");
        }
        if (!expected.isEmpty()) throw new IllegalStateException("missing split detail");
        return saved;
    }

    // Capture before migration while writes are paused, never from the target copy.
    record FrozenStatus(String ref, String status) {}
    record Cutover(String payment, String id, List<FrozenStatus> states) {
        Cutover { states = List.copyOf(states); }
    }

    static List<Child> inspectCutover(Connection c, String payment, String id,
                                      List<ApprovedChild> approval, Cutover snapshot) throws SQLException {
        if (snapshot == null || !Objects.equals(payment, snapshot.payment())
                || !Objects.equals(id, snapshot.id()))
            throw new IllegalArgumentException("wrong cutover identity");
        var expected = new HashMap<String, String>();
        for (var row : snapshot.states()) {
            if (row.ref() == null || row.ref().isBlank() || row.status() == null
                    || !Set.of("SUCCESS", "FAILED", "PENDING").contains(row.status())
                    || expected.putIfAbsent(row.ref(), row.status()) != null)
                throw new IllegalArgumentException("invalid cutover row");
        }
        // Reuse the rows from the same query rather than selecting pending IDs again.
        var saved = inspectApproved(c, payment, id, approval);
        for (var child : saved) {
            if (!child.status().equals(expected.remove(child.ref())))
                throw new IllegalStateException("split status mismatch");
        }
        if (!expected.isEmpty()) throw new IllegalStateException("extra cutover row");
        return saved;
    }

    static boolean settlePart(Connection c, PartResult evidence) throws SQLException {
        Objects.requireNonNull(evidence.outcome());
        if (evidence.payment() == null || evidence.payment().isBlank()
                || evidence.ref() == null || evidence.ref().isBlank())
            throw new IllegalArgumentException("missing payment or child reference");
        return inTransaction(c, () -> {
            String key = evidence.lineId();
            line(c, key, true, evidence.payment());
            lockPayment(c, key);
            Attempt saved;
            try (var q = c.prepareStatement("""
                    SELECT units,cents,status FROM refund_attempt
                    WHERE line_id=? AND id=? AND is_batch AND part_ref=?
                    """)) {
                q.setString(1, key);
                q.setString(2, evidence.id());
                q.setString(3, evidence.ref());
                try (var rows = q.executeQuery()) {
                    if (!rows.next()) throw new IllegalArgumentException("unknown child");
                    saved = new Attempt(rows.getInt(1), rows.getInt(2), rows.getString(3));
                }
            }
            if (saved.units() != evidence.units() || saved.cents() != evidence.cents())
                throw new IllegalArgumentException("child quantity or amount mismatch");
            Result outcome = evidence.outcome();
            if (outcome == Result.UNKNOWN || saved.status().equals(outcome.name())) return false;
            if (!saved.status().equals("PENDING"))
                throw new IllegalStateException("conflicting terminal outcome");
            apply(c, key, evidence.id(), saved, outcome);
            return true;
        });
    }

    private static void apply(Connection c, String key, String id, Attempt part, Result outcome)
            throws SQLException {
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
}
