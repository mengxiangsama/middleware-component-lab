import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.TimeUnit;

class ReplaceTimeoutCheck {
    static void check(boolean value, String message) {
        if (!value) throw new AssertionError(message);
    }

    static void await(CountDownLatch latch) {
        try {
            check(latch.await(3, TimeUnit.SECONDS), "latch timeout");
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new AssertionError(e);
        }
    }

    static int replaceChecks(boolean removeOnCancel) throws InterruptedException {
        var pool = new ScheduledThreadPoolExecutor(1);
        pool.setRemoveOnCancelPolicy(removeOnCancel);
        try {
            ScheduledFuture<?> latest = pool.schedule(() -> {}, 1, TimeUnit.HOURS);
            for (int i = 0; i < 100; i++) {
                check(latest.cancel(false), "previous timer was not cancelled");
                latest = pool.schedule(() -> {}, 1, TimeUnit.HOURS);
            }
            var queued = pool.getQueue().size();
            check(queued == (removeOnCancel ? 1 : 101), "unexpected queue size: " + queued);
            check(!latest.isCancelled(), "current deadline must still be scheduled");
            return queued;
        } finally {
            pool.shutdownNow();
            check(pool.awaitTermination(3, TimeUnit.SECONDS), "timer pool did not terminate");
        }
    }

    // The same lock stands in for the actual order store's atomic conditional transition.
    static class Order {
        String state = "OPEN";
        int timeoutEffects;

        synchronized void paid() {
            if (state.equals("OPEN")) state = "PAID";
        }

        synchronized void expireIfOpen() {
            if (state.equals("OPEN")) {
                state = "EXPIRED";
                timeoutEffects++;
            }
        }
    }

    static void cancelAfterStart() throws InterruptedException {
        var pool = new ScheduledThreadPoolExecutor(1);
        pool.setRemoveOnCancelPolicy(true);
        var entered = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var finished = new CountDownLatch(1);
        var order = new Order();
        try {
            var timeout = pool.schedule(() -> {
                entered.countDown();
                try {
                    await(release);
                    order.expireIfOpen();
                } finally {
                    finished.countDown();
                }
            }, 0, TimeUnit.MILLISECONDS);
            await(entered);
            order.paid();
            check(timeout.cancel(false), "running future did not enter cancelled state");
            release.countDown();
            await(finished);
            check(order.state.equals("PAID") && order.timeoutEffects == 0,
                    "started callback expired an already-paid order");
            var overdue = new Order();
            pool.schedule(overdue::expireIfOpen, 0, TimeUnit.MILLISECONDS).get(3, TimeUnit.SECONDS);
            check(overdue.state.equals("EXPIRED") && overdue.timeoutEffects == 1,
                    "unpaid positive control did not expire");
        } catch (java.util.concurrent.ExecutionException | java.util.concurrent.TimeoutException e) {
            throw new AssertionError(e);
        } finally {
            release.countDown();
            pool.shutdownNow();
            check(pool.awaitTermination(3, TimeUnit.SECONDS), "timer pool did not terminate");
        }
    }

    public static void main(String[] args) throws InterruptedException {
        System.out.println("queued after 100 replacements: default=" + replaceChecks(false) +
                ", removeOnCancel=" + replaceChecks(true));
        cancelAfterStart();
        System.out.println("running callback finished: paid order unchanged, unpaid control expired once");
    }
}
