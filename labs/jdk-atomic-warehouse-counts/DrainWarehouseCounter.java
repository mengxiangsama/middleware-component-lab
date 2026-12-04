import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;

class DrainWarehouseCounter {
    static void check(boolean ok, String reason) {
        if (!ok) throw new AssertionError(reason);
    }

    static void await(CountDownLatch latch) throws InterruptedException {
        check(latch.await(4, TimeUnit.SECONDS), "timed out waiting for fixture");
    }

    static long drain(AtomicLong count) {
        return count.getAndSet(0);
    }

    static long readThenResetLosesIncrement() throws Exception {
        var count = new AtomicLong(5);
        var read = new CountDownLatch(1);
        var updated = new CountDownLatch(1);
        try (var workers = Executors.newFixedThreadPool(2)) {
            var collector = workers.submit(() -> {
                long first = count.get();
                read.countDown();
                await(updated);
                count.set(0); // An increment after get() was overwritten.
                return first;
            });
            var writer = workers.submit(() -> {
                await(read);
                count.addAndGet(2);
                updated.countDown();
                return null;
            });
            writer.get(5, TimeUnit.SECONDS);
            return collector.get(5, TimeUnit.SECONDS) + drain(count);
        }
    }

    static void bothBoundaryOrders() {
        var count = new AtomicLong(5);
        count.addAndGet(2);
        check(drain(count) == 7 && drain(count) == 0, "before-drain case");
        count.set(5);
        long current = drain(count);
        count.addAndGet(2);
        check(current == 5 && drain(count) == 2 && drain(count) == 0, "after-drain case");
    }

    static long concurrentReconciliation() throws Exception {
        var count = new AtomicLong();
        var start = new CountDownLatch(1);
        var done = new CountDownLatch(4);
        try (var workers = Executors.newFixedThreadPool(5)) {
            for (int n = 0; n < 4; n++) {
                workers.submit(() -> {
                    try {
                        await(start);
                        for (int i = 0; i < 25_000; i++) count.incrementAndGet();
                    } finally {
                        done.countDown();
                    }
                    return null;
                });
            }
            var sampler = workers.submit(() -> {
                await(start);
                long reported = 0;
                while (!done.await(100, TimeUnit.MICROSECONDS)) {
                    reported += drain(count);
                }
                return reported + drain(count);
            });
            start.countDown();
            long reported = sampler.get(5, TimeUnit.SECONDS);
            check(reported == 100_000 && count.get() == 0, "window deltas do not reconcile");
            return reported;
        }
    }

    public static void main(String[] args) throws Exception {
        long broken = readThenResetLosesIncrement();
        check(broken == 5, "control should lose 2 of 7 shipments");
        bothBoundaryOrders();
        System.out.println("read then reset: " + broken + " of 7");
        System.out.println("atomic boundary: 7+0 or 5+2");
        System.out.println("four concurrent producers: " + concurrentReconciliation() + " of 100000");
    }
}
