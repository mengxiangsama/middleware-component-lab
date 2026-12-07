import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Future;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.RejectedExecutionHandler;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

public class Verify {
    private static final int WAIT = 3;

    private static void expect(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    private static ThreadPoolExecutor exportPool(RejectedExecutionHandler policy) {
        return new ThreadPoolExecutor(
                1, 1, 0, TimeUnit.SECONDS, new ArrayBlockingQueue<>(1),
                job -> new Thread(job, "order-export-worker"), policy);
    }

    private static void exercise(String label, RejectedExecutionHandler policy, boolean callerRuns)
            throws Exception {
        CountDownLatch active = new CountDownLatch(1);
        CountDownLatch releaseExport = new CountDownLatch(1);
        AtomicBoolean overflowRan = new AtomicBoolean();
        try (var pool = exportPool(policy)) {
            try {
                Future<String> first = pool.submit(() -> {
                    active.countDown();
                    if (!releaseExport.await(WAIT, TimeUnit.SECONDS))
                        throw new AssertionError("test did not release first export");
                    return Thread.currentThread().getName();
                });
                expect(active.await(WAIT, TimeUnit.SECONDS), "first export never started");
                Future<String> second = pool.submit(() -> Thread.currentThread().getName());
                expect(pool.getQueue().size() == 1, "queue is not saturated");

                String requestThread = Thread.currentThread().getName();
                String outcome;
                if (callerRuns) {
                    Future<String> third = pool.submit(() -> {
                        overflowRan.set(true);
                        return Thread.currentThread().getName();
                    });
                    expect(third.isDone() && overflowRan.get(), "third task did not run before submit returned");
                    expect(requestThread.equals(third.get(WAIT, TimeUnit.SECONDS)),
                            "third export did not run on the request thread");
                    outcome = "third export ran on request thread";
                } else {
                    try {
                        pool.submit(() -> overflowRan.set(true));
                        throw new AssertionError("saturated submission was not rejected");
                    } catch (RejectedExecutionException expected) {
                        expect(!overflowRan.get(), "rejected work ran");
                    }
                    outcome = "third export rejected before doing work";
                }

                expect(!second.isDone(), "queued task should still be behind the first");
                releaseExport.countDown();
                expect(first.get(WAIT, TimeUnit.SECONDS).equals("order-export-worker"), "wrong first thread");
                expect(second.get(WAIT, TimeUnit.SECONDS).equals("order-export-worker"), "wrong second thread");
                pool.shutdown();
                expect(pool.awaitTermination(WAIT, TimeUnit.SECONDS), "pool did not terminate");

                AtomicBoolean afterCloseRan = new AtomicBoolean();
                if (callerRuns) {
                    Future<?> afterClose = pool.submit(() -> afterCloseRan.set(true));
                    expect(!afterClose.isDone() && !afterCloseRan.get(),
                            "post-shutdown future unexpectedly completed or ran");
                    expect(afterClose.cancel(false), "could not cancel the abandoned Future");
                    System.out.println(label + ": " + outcome
                            + "; after shutdown zero execution, Future left pending until cancelled");
                } else {
                    try {
                        pool.submit(() -> afterCloseRan.set(true));
                        throw new AssertionError("post-shutdown submission was not rejected");
                    } catch (RejectedExecutionException expected) {
                        expect(!afterCloseRan.get(), "post-shutdown export ran");
                    }
                    System.out.println(label + ": " + outcome + "; after shutdown explicit rejection");
                }
            } finally {
                releaseExport.countDown();
            }
        }
    }

    public static void main(String[] args) throws Exception {
        exercise("CallerRunsPolicy", new ThreadPoolExecutor.CallerRunsPolicy(), true);
        exercise("AbortPolicy", new ThreadPoolExecutor.AbortPolicy(), false);
        System.out.println("PASS: bounded order export overload and shutdown");
    }
}
