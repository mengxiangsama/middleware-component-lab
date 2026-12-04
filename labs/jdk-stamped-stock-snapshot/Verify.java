import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.locks.StampedLock;

public class Verify {
    record Snapshot(int available, int held) {}
    static final Runnable NOOP = () -> {};

    static final class StockPanel {
        private final StampedLock lock = new StampedLock();
        private int available = 10;
        private int held;

        void reserve(int count, Runnable midpoint) {
            long stamp = lock.writeLock();
            try {
                if (count <= 0 || count > available) throw new IllegalArgumentException();
                available -= count;
                midpoint.run(); // Test-only scheduling hook.
                held += count;
            } finally {
                lock.unlockWrite(stamp);
            }
        }

        Snapshot read(Runnable afterCopy, Runnable onFallback) {
            long stamp = lock.tryOptimisticRead();
            if (stamp != 0) {
                Snapshot candidate = new Snapshot(available, held);
                afterCopy.run(); // Test-only scheduling hook.
                if (lock.validate(stamp)) return candidate;
            }
            onFallback.run();
            stamp = lock.readLock();
            try {
                return new Snapshot(available, held);
            } finally {
                lock.unlockRead(stamp);
            }
        }

        Snapshot unsafeRead() {
            return new Snapshot(available, held);
        }
    }

    static void await(CountDownLatch latch) {
        try {
            if (!latch.await(4, TimeUnit.SECONDS)) throw new AssertionError("barrier timeout");
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw new AssertionError(ex);
        }
    }

    static void require(Snapshot actual, int available, int held) {
        if (!actual.equals(new Snapshot(available, held))) throw new AssertionError(actual);
    }

    public static void main(String[] args) throws Exception {
        var stock = new StockPanel();
        require(stock.read(NOOP, () -> { throw new AssertionError("unexpected fallback"); }), 10, 0);
        try (var pool = Executors.newFixedThreadPool(2)) {
            var halfway = new CountDownLatch(1);
            var writeRest = new CountDownLatch(1);
            var fallback = new CountDownLatch(1);
            var writer = pool.submit(() -> stock.reserve(4, () -> {
                halfway.countDown();
                await(writeRest);
            }));
            try {
                await(halfway);
                require(stock.unsafeRead(), 6, 0);
                var reader = pool.submit(() -> stock.read(NOOP, fallback::countDown));
                await(fallback);
                writeRest.countDown();
                writer.get(4, TimeUnit.SECONDS);
                require(reader.get(4, TimeUnit.SECONDS), 6, 4);
            } finally {
                writeRest.countDown();
            }
            System.out.println("during write: unsafe=(6,0); locked retry=(6,4)");

            var copied = new CountDownLatch(1);
            var canValidate = new CountDownLatch(1);
            var invalidated = new CountDownLatch(1);
            var reader = pool.submit(() -> stock.read(() -> {
                copied.countDown();
                await(canValidate);
            }, invalidated::countDown));
            try {
                await(copied);
                stock.reserve(3, NOOP);
                canValidate.countDown();
                await(invalidated);
                require(reader.get(4, TimeUnit.SECONDS), 3, 7);
            } finally {
                canValidate.countDown();
            }
            System.out.println("write after optimistic copy: stale=(6,4); validated retry=(3,7)");
        }
    }
}
