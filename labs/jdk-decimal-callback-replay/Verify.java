import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.HashMap;
import java.util.Map;

public class Verify {
    enum Verdict { ACCEPTED, REPLAY, CONFLICT, INVALID }
    record Key(String provider, String eventId) {}
    record Entry(String orderId, BigDecimal amount) {}
    private final Map<Key, Entry> ledger = new HashMap<>();

    Verdict accept(String provider, String eventId, String orderId, String currency, String rawAmount) {
        // This interface contract accepts only positive, plain decimal CNY amounts.
        if (!"CNY".equals(currency) || !rawAmount.matches("[0-9]{1,9}(\\.[0-9]{1,6})?"))
            return Verdict.INVALID;
        BigDecimal normalized;
        try {
            normalized = new BigDecimal(rawAmount).setScale(2, RoundingMode.UNNECESSARY);
        } catch (ArithmeticException nonCentAmount) {
            return Verdict.INVALID;
        }
        if (normalized.signum() <= 0) return Verdict.INVALID;
        Key key = new Key(provider, eventId);
        Entry proposed = new Entry(orderId, normalized);
        Entry previous = ledger.putIfAbsent(key, proposed);
        return previous == null ? Verdict.ACCEPTED : previous.equals(proposed) ? Verdict.REPLAY : Verdict.CONFLICT;
    }

    static void check(Object actual, Object wanted) {
        if (!wanted.equals(actual)) throw new AssertionError("expected " + wanted + " but got " + actual);
    }

    public static void main(String[] args) {
        var first = new BigDecimal("19.9");
        var replay = new BigDecimal("19.9000");
        check(first.compareTo(replay), 0);
        check(first.equals(replay), false);

        Verify v = new Verify();
        check(v.accept("psp-a", "evt-1", "order-101", "CNY", "19.9"), Verdict.ACCEPTED);
        check(v.accept("psp-a", "evt-1", "order-101", "CNY", "19.9000"), Verdict.REPLAY);
        check(v.accept("psp-a", "evt-1", "order-101", "CNY", "19.91"), Verdict.CONFLICT);
        check(v.accept("psp-a", "evt-1", "order-102", "CNY", "19.90"), Verdict.CONFLICT);
        check(v.accept("psp-a", "evt-2", "order-102", "CNY", "19.90"), Verdict.ACCEPTED);
        check(v.accept("psp-b", "evt-1", "order-103", "CNY", "19.90"), Verdict.ACCEPTED);
        check(v.accept("psp-a", "evt-3", "order-104", "CNY", "19.901"), Verdict.INVALID);
        check(v.accept("psp-a", "evt-3", "order-104", "JPY", "19.90"), Verdict.INVALID);
        check(v.accept("psp-a", "evt-3", "order-104", "CNY", "1.99e1"), Verdict.INVALID);
        check(v.ledger.size(), 3);
        check(v.ledger.get(new Key("psp-a", "evt-1")), new Entry("order-101", new BigDecimal("19.90")));
        BigDecimal total = v.ledger.values().stream().map(Entry::amount)
                .reduce(new BigDecimal("0.00"), BigDecimal::add);
        check(total, new BigDecimal("59.70"));
        System.out.println("PASS BigDecimal: equal value with different scale is a replay; conflict/not-exact-cent rejected; 3 entries total 59.70");
    }
}
