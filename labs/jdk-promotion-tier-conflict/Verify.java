import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.*;
import java.util.concurrent.atomic.AtomicReference;

public class Verify {
    record Row(String threshold, String reduction) {}
    record Quote(long version, BigDecimal reduction, BigDecimal due) {}
    record Snapshot(long version, NavigableMap<BigDecimal, BigDecimal> tiers) {}

    static BigDecimal cents(String value) {
        return new BigDecimal(value).setScale(2, RoundingMode.UNNECESSARY);
    }

    static final class Promotion {
        private final AtomicReference<Snapshot> active =
            new AtomicReference<>(new Snapshot(0, Collections.emptyNavigableMap()));

        synchronized void publish(long version, List<Row> rows) {
            if (version <= active.get().version() || rows.isEmpty()) {
                throw new IllegalArgumentException("old version or empty tier list");
            }
            var next = new TreeMap<BigDecimal, BigDecimal>();
            for (var row : rows) {
                var minimum = cents(row.threshold());
                var off = cents(row.reduction());
                if (minimum.signum() <= 0 || off.signum() <= 0 || off.compareTo(minimum) > 0) {
                    throw new IllegalArgumentException("invalid tier");
                }
                if (next.putIfAbsent(minimum, off) != null) {
                    throw new IllegalArgumentException("duplicate threshold " + minimum);
                }
            }
            active.set(new Snapshot(version, Collections.unmodifiableNavigableMap(next)));
        }

        Quote quote(String eligibleAmount) {
            var amount = cents(eligibleAmount);
            if (amount.signum() < 0) throw new IllegalArgumentException("negative amount");
            var snapshot = active.get();
            var tier = snapshot.tiers().floorEntry(amount);
            var off = tier == null ? cents("0") : tier.getValue();
            return new Quote(snapshot.version(), off, amount.subtract(off));
        }
    }

    static void check(Object actual, Object expected) {
        if (!Objects.equals(actual, expected)) {
            throw new AssertionError("expected " + expected + ", got " + actual);
        }
    }

    static void reject(Runnable operation, Class<? extends RuntimeException> type) {
        try {
            operation.run();
        } catch (RuntimeException e) {
            if (type.isInstance(e)) return;
            throw e;
        }
        throw new AssertionError("bad configuration accepted");
    }

    static void expect(Promotion p, String amount, long version, String off, String due) {
        check(p.quote(amount), new Quote(version, cents(off), cents(due)));
    }

    public static void main(String[] args) {
        var a = new BigDecimal("100.0");
        var b = new BigDecimal("100.00");
        check(new HashSet<>(List.of(a, b)).size(), 2);
        var left = new TreeMap<BigDecimal, BigDecimal>();
        left.put(a, cents("12"));
        left.put(b, cents("18"));
        var right = new TreeMap<BigDecimal, BigDecimal>();
        right.put(b, cents("18"));
        right.put(a, cents("12"));
        check(cents("100").subtract(left.floorEntry(a).getValue()), cents("82"));
        check(cents("100").subtract(right.floorEntry(a).getValue()), cents("88"));
        System.out.println("raw keys=2; reversed tier input changes cart due: 82.00 / 88.00");

        var p = new Promotion();
        p.publish(1, List.of(new Row("100", "10"), new Row("200", "25")));
        var first = new Row("100.0", "12");
        var second = new Row("100.00", "18");
        var staged = new Row("80", "8");
        reject(() -> p.publish(2, List.of(staged, first, second)), IllegalArgumentException.class);
        reject(() -> p.publish(2, List.of(staged, second, first)), IllegalArgumentException.class);
        reject(() -> p.publish(2, List.of(first, new Row("100.000", "12"))), IllegalArgumentException.class);
        reject(() -> p.publish(2, List.of(new Row("100.001", "15"))), ArithmeticException.class);
        expect(p, "90", 1, "0", "90");
        expect(p, "99.99", 1, "0", "99.99");
        expect(p, "100", 1, "10", "90");
        expect(p, "200", 1, "25", "175");
        System.out.println("duplicate (both orders), exact repeat and sub-cent rejected; v1 due at 100 = 90.00");

        p.publish(2, List.of(new Row("100.000", "15.000"), new Row("200", "30")));
        reject(() -> p.publish(1, List.of(new Row("100", "1"))), IllegalArgumentException.class);
        reject(() -> p.publish(3, List.of()), IllegalArgumentException.class);
        reject(() -> p.publish(3, List.of(new Row("100", "101"))), IllegalArgumentException.class);
        expect(p, "99.99", 2, "0", "99.99");
        expect(p, "100.00", 2, "15", "85");
        expect(p, "199.99", 2, "15", "184.99");
        expect(p, "200", 2, "30", "170");
        System.out.println("v2 due at 99.99 / 100.00 / 199.99 / 200.00 = 99.99 / 85.00 / 184.99 / 170.00");
    }
}
