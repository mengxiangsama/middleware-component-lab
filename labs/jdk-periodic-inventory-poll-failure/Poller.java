import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.atomic.AtomicInteger;

import static java.util.concurrent.TimeUnit.MILLISECONDS;
import static java.util.concurrent.TimeUnit.SECONDS;

class Poller {
    static final class TemporarilyUnavailable extends RuntimeException {}

    static int query(int attempt) {
        if (attempt == 1) throw new TemporarilyUnavailable();
        if (attempt == 2) return 8; // Stand-in for a recovered inventory source.
        throw new IllegalStateException("unexpected result schema");
    }

    static void check(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    static void await(CountDownLatch latch) {
        try {
            check(latch.await(3, SECONDS), "timeout awaiting test stage");
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new AssertionError("interrupted", e);
        }
    }

    static void assertStopsWith(ScheduledFuture<?> future, Class<?> cause) throws Exception {
        try {
            future.get(3, SECONDS);
            throw new AssertionError("expected periodic future to fail");
        } catch (ExecutionException e) {
            check(cause.isInstance(e.getCause()), "unexpected cause: " + e.getCause());
        }
    }

    static void raw(ScheduledThreadPoolExecutor timer) throws Exception {
        var tries = new AtomicInteger();
        var units = new AtomicInteger(4);
        var task = timer.scheduleWithFixedDelay(
            () -> units.set(query(tries.incrementAndGet())), 0, 10, MILLISECONDS
        );
        assertStopsWith(task, TemporarilyUnavailable.class);
        // A separate job executes well after the original job's next expected delay.
        var independent = timer.schedule(() -> 17, 35, MILLISECONDS);
        check(independent.get(3, SECONDS) == 17, "executor no longer usable");
        check(task.isDone() && tries.get() == 1 && units.get() == 4, "raw task unexpectedly recovered");
        System.out.println("uncaught transient: 1 attempt, cached 4 units, independent task still runs");
    }

    static void guarded(ScheduledThreadPoolExecutor timer) throws Exception {
        var tries = new AtomicInteger();
        var units = new AtomicInteger(4);
        var errors = new AtomicInteger();
        var failed = new CountDownLatch(1);
        var retryAllowed = new CountDownLatch(1);
        var recovered = new CountDownLatch(1);
        var nextAllowed = new CountDownLatch(1);
        var task = timer.scheduleWithFixedDelay(() -> {
            int attempt = tries.incrementAndGet();
            if (attempt == 2) await(retryAllowed);
            if (attempt == 3) await(nextAllowed);
            try {
                units.set(query(attempt));
                recovered.countDown();
            } catch (TemporarilyUnavailable outage) {
                errors.incrementAndGet();
                failed.countDown();
            }
        }, 0, 10, MILLISECONDS);
        try {
            await(failed);
            check(units.get() == 4 && errors.get() == 1 && !task.isDone(), "lost last good reading");
            retryAllowed.countDown();
            await(recovered);
            check(units.get() == 8 && errors.get() == 1 && !task.isDone(), "poller did not recover");
            System.out.println("caught known transient: records failure, retains 4, then refreshes to 8");
            nextAllowed.countDown();
            assertStopsWith(task, IllegalStateException.class);
            check(tries.get() == 3 && units.get() == 8, "unexpected error was swallowed");
            System.out.println("unexpected failure: future ends exceptionally, last good result unchanged");
        } finally {
            retryAllowed.countDown();
            nextAllowed.countDown();
        }
    }

    public static void main(String[] args) throws Exception {
        System.out.println("OpenJDK " + Runtime.version());
        var timer = new ScheduledThreadPoolExecutor(1);
        try {
            raw(timer);
            guarded(timer);
        } finally {
            timer.shutdownNow();
            check(timer.awaitTermination(3, SECONDS), "worker was not stopped");
        }
        System.out.println("PASS");
    }
}
