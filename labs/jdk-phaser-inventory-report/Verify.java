import java.util.*;
import java.util.concurrent.*;

class Verify {
    static final class BadShard extends Exception {}

    static int collect(List<Integer> counts) throws Exception {
        var phase = new Phaser(1); // register the dispatcher while discovering work
        var ready = new CountDownLatch(counts.size());
        var finishWork = new CountDownLatch(1);
        var jobs = new ArrayList<Future<Integer>>();
        var result = new ArrayList<Integer>(); // stands for a single local publication
        try (var executor = Executors.newVirtualThreadPerTaskExecutor()) {
            try {
                for (int count : counts) {
                    phase.register();
                    try {
                        jobs.add(executor.submit(() -> {
                            try {
                                ready.countDown();
                                if (!finishWork.await(5, TimeUnit.SECONDS)) {
                                    throw new TimeoutException("test gate did not open");
                                }
                                if (count < 0) throw new BadShard();
                                return count;
                            } finally {
                                phase.arriveAndDeregister();
                            }
                        }));
                    } catch (RejectedExecutionException rejected) {
                        phase.arriveAndDeregister();
                        throw rejected;
                    }
                }
                int wave = phase.arriveAndDeregister();
                check(ready.await(5, TimeUnit.SECONDS), "workers did not enter the test gate");
                if (!counts.isEmpty()) {
                    check(phase.getPhase() == wave && phase.getUnarrivedParties() == counts.size(),
                          "phase advanced while shards were still gated");
                }
                check(result.isEmpty(), "report already published");
                finishWork.countDown();
                // A single bounded wait. A negative return is normal for the last phase.
                phase.awaitAdvanceInterruptibly(wave, 5, TimeUnit.SECONDS);
                check(phase.isTerminated(), "a party leaked");
                int sum = 0;
                for (var job : jobs) {
                    // Arrival means no more work from this party, not successful work.
                    sum = Math.addExact(sum, job.get(5, TimeUnit.SECONDS));
                }
                result.add(sum);
            } catch (ExecutionException failure) {
                if (!(failure.getCause() instanceof BadShard)) throw failure;
                check(result.isEmpty(), "a failed batch published a partial report");
            } finally {
                finishWork.countDown(); // unblock test tasks on assertions/failures
            }
        }
        check(phase.getRegisteredParties() == 0, "registered workers remain");
        return result.isEmpty() ? -1 : result.getFirst();
    }

    static void check(boolean matches, String detail) {
        if (!matches) throw new AssertionError(detail);
    }

    public static void main(String[] args) throws Exception {
        check(collect(List.of(3, 2, 4)) == 9, "expected one complete report of 9");
        check(collect(List.of(3, -1, 4)) == -1, "failed shard must block publication");
        check(collect(List.of()) == 0, "explicit empty report policy");
        System.out.println("pending shards block advance; complete=9; failed=not published; empty=0");
    }
}
