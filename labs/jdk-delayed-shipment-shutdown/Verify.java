import java.util.concurrent.CountDownLatch;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;

class Verify {
    static void check(boolean cond, String why) {
        if (!cond) throw new AssertionError(why);
    }

    static void scenario(boolean discardDelayed) throws Exception {
        var executor = new ScheduledThreadPoolExecutor(1);
        if (discardDelayed) executor.setExecuteExistingDelayedTasksAfterShutdownPolicy(false);
        var started = new CountDownLatch(1);
        var allowFinish = new CountDownLatch(1);
        var runningCompleted = new AtomicBoolean();
        var retries = new AtomicInteger();
        try {
            var inFlight = executor.submit(() -> {
                started.countDown();
                try {
                    check(allowFinish.await(3, TimeUnit.SECONDS), "running work not released");
                    runningCompleted.set(true);
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                    throw new AssertionError("orderly shutdown unexpectedly interrupted a running task", e);
                }
            });
            check(started.await(2, TimeUnit.SECONDS), "worker not running");
            var pending = executor.schedule(retries::incrementAndGet, 600, TimeUnit.MILLISECONDS);
            check(!pending.isDone() && pending.getDelay(TimeUnit.NANOSECONDS) > 0,
                "retry must not yet be due at shutdown");
            executor.shutdown();
            try {
                executor.schedule(() -> {}, 1, TimeUnit.SECONDS);
                throw new AssertionError("new schedule unexpectedly accepted");
            } catch (RejectedExecutionException allowed) {
                // Both policies reject new submissions.
            }
            allowFinish.countDown();
            inFlight.get(2, TimeUnit.SECONDS);
            check(executor.awaitTermination(3, TimeUnit.SECONDS), "shutdown did not terminate");
            check(runningCompleted.get(), "running task did not drain");
            check(pending.isCancelled() == discardDelayed, "unexpected future state");
            check(retries.get() == (discardDelayed ? 0 : 1), "unexpected retry count");
            System.out.printf("discard=%s, running task finished, delayed publishes=%d, futureCancelled=%s%n",
                discardDelayed, retries.get(), pending.isCancelled());
        } finally {
            allowFinish.countDown();
            executor.shutdownNow();
            check(executor.awaitTermination(2, TimeUnit.SECONDS), "worker leaked");
        }
    }

    public static void main(String[] args) throws Exception {
        scenario(false);
        scenario(true);
    }
}
