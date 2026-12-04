import java.math.BigInteger;
import java.util.Random;

public class Verify {
    static long delta(long lineNetCents, int soldQuantity, int alreadyRefunded, int requested) {
        if (lineNetCents < 0 || soldQuantity <= 0 || alreadyRefunded < 0
                || alreadyRefunded > soldQuantity || requested <= 0
                || requested > soldQuantity - alreadyRefunded) {
            throw new IllegalArgumentException("invalid line refund quantity or net amount");
        }
        var cents = BigInteger.valueOf(lineNetCents);
        var quantity = BigInteger.valueOf(soldQuantity);
        var settled = cents.multiply(BigInteger.valueOf(alreadyRefunded)).divide(quantity);
        var after = cents.multiply(BigInteger.valueOf(alreadyRefunded + requested)).divide(quantity);
        return after.subtract(settled).longValueExact();
    }

    static void equal(long actual, long expected) {
        if (actual != expected) throw new AssertionError(actual + " != " + expected);
    }

    static void reject(Runnable action) {
        try {
            action.run();
        } catch (IllegalArgumentException expected) {
            return;
        }
        throw new AssertionError("expected invalid input rejection");
    }

    public static void main(String[] args) {
        equal(delta(1000, 3, 0, 1), 333);
        equal(delta(1000, 3, 1, 1), 333);
        equal(delta(1000, 3, 2, 1), 334);
        equal(delta(1000, 3, 0, 2), 666);
        equal(delta(1000, 3, 0, 3), 1000);
        equal(delta(0, 3, 0, 1), 0);
        equal(delta(1, 3, 0, 2), 0);
        equal(delta(1, 3, 2, 1), 1);
        long a = delta(Long.MAX_VALUE, 3, 0, 2);
        long b = delta(Long.MAX_VALUE, 3, 2, 1);
        equal(Math.addExact(a, b), Long.MAX_VALUE);
        System.out.println("1000 cents: [333,333,334] or [666,334]; Long.MAX_VALUE conserved");

        reject(() -> delta(-1, 3, 0, 1));
        reject(() -> delta(1000, 0, 0, 1));
        reject(() -> delta(1000, 3, 2, 2));
        reject(() -> delta(1000, 3, 0, Integer.MAX_VALUE));
        reject(() -> delta(1000, 3, 0, 0));

        var random = new Random(20261204L);
        for (int caseNumber = 0; caseNumber < 1000; caseNumber++) {
            int quantity = random.nextInt(1, 51);
            long amount = random.nextLong(1_000_000L);
            int refunded = 0;
            long sum = 0;
            while (refunded < quantity) {
                int batch = random.nextInt(1, quantity - refunded + 1);
                long next = delta(amount, quantity, refunded, batch);
                if (next < 0 || next > amount - sum) throw new AssertionError("cap exceeded");
                sum = Math.addExact(sum, next);
                refunded += batch;
                equal(sum, delta(amount, quantity, 0, refunded));
            }
            equal(sum, amount);
        }
        System.out.println("1000 seeded refund partitions passed");
    }
}
