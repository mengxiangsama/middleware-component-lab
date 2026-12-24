import java.util.List;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;

class VerifyForcedStop {
    static final class Job extends FutureTask<String> {
        final String id;
        Job(String id, Callable<String> action) {
            super(action);
            this.id = id;
        }
    }

    static ThreadPoolExecutor worker() {
        return new ThreadPoolExecutor(1, 1, 0, TimeUnit.SECONDS,
                new ArrayBlockingQueue<>(1), new ThreadPoolExecutor.AbortPolicy());
    }

    static void require(boolean ok, String reason) {
        if (!ok) throw new AssertionError(reason);
    }

    static void forced() throws Exception {
        var pool = worker();
        var started = new CountDownLatch(1);
        var waitForStop = new CountDownLatch(1);
        var secondRan = new AtomicBoolean();
        var running = new Job("export-A", () -> {
            started.countDown();
            waitForStop.await();
            throw new AssertionError("expected cooperative interrupt");
        });
        var queued = new Job("export-B", () -> {
            secondRan.set(true);
            return "B.csv";
        });
        try {
            pool.execute(running);
            require(started.await(4, TimeUnit.SECONDS), "first task did not start");
            pool.execute(queued);
            require(pool.getQueue().contains(queued), "second task not waiting");
            List<Runnable> neverStarted = pool.shutdownNow();
            require(neverStarted.equals(List.of(queued)), "wrong set of drained tasks");
            require(pool.awaitTermination(4, TimeUnit.SECONDS), "pool still active");

            require(!queued.isDone() && !secondRan.get(), "shutdownNow unexpectedly finished B");
            try {
                queued.get(30, TimeUnit.MILLISECONDS);
                throw new AssertionError("expected pending result");
            } catch (TimeoutException expected) {
                System.out.println("pool terminated; export-B never ran and its Future still times out");
            }

            for (Runnable drained : neverStarted) {
                if (!(drained instanceof Job job) || !job.cancel(false)) {
                    throw new AssertionError("unexpected drained job");
                }
                System.out.println("not started: " + job.id + "; Future explicitly cancelled");
            }
            require(queued.isCancelled(), "B did not transition to cancelled");
            try {
                queued.get(1, TimeUnit.SECONDS);
                throw new AssertionError("expected cancellation");
            } catch (CancellationException expected) {
                require(!secondRan.get(), "B was executed");
            }

            try {
                running.get(1, TimeUnit.SECONDS);
                throw new AssertionError("expected interrupted A");
            } catch (ExecutionException stopped) {
                require(stopped.getCause() instanceof InterruptedException, "not a cooperative interrupt");
                System.out.println("started export-A ended by interrupt, separate from drained export-B");
            }
        } finally {
            pool.shutdownNow();
            waitForStop.countDown();
            pool.awaitTermination(4, TimeUnit.SECONDS);
        }
    }

    static void graceful() throws Exception {
        var pool = worker();
        var started = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var first = new Job("export-A", () -> {
            started.countDown();
            require(release.await(4, TimeUnit.SECONDS), "graceful gate timed out");
            return "A.csv";
        });
        var second = new Job("export-B", () -> "B.csv");
        try {
            pool.execute(first);
            require(started.await(4, TimeUnit.SECONDS), "first task did not start");
            pool.execute(second);
            pool.shutdown();
            release.countDown();
            require(pool.awaitTermination(4, TimeUnit.SECONDS), "graceful drain did not terminate");
            require(first.get(1, TimeUnit.SECONDS).equals("A.csv"), "wrong first result");
            require(second.get(1, TimeUnit.SECONDS).equals("B.csv"), "wrong second result");
            System.out.println("graceful stop: both accepted jobs finished");
        } finally {
            pool.shutdownNow();
            release.countDown();
            pool.awaitTermination(4, TimeUnit.SECONDS);
        }
    }

    public static void main(String[] args) throws Exception {
        forced();
        graceful();
    }
}
