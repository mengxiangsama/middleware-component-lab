import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorCompletionService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

class CompletionExport {
    record Part(String warehouse, int units) {}

    static void check(boolean condition, String detail) {
        if (!condition) throw new AssertionError(detail);
    }

    static Part east(CountDownLatch gate) throws InterruptedException {
        if (!gate.await(4, TimeUnit.SECONDS)) throw new IllegalStateException("test gate not released");
        return new Part("east", 2);
    }

    static void submissionOrder() throws Exception {
        var gate = new CountDownLatch(1);
        try (var workers = Executors.newFixedThreadPool(2)) {
            try {
                var first = workers.submit(() -> east(gate));
                var second = workers.submit(() -> new Part("west", 5));
                // Prove west is available, while the naive collector waits at its first slot.
                check(second.get(2, TimeUnit.SECONDS).equals(new Part("west", 5)), "west not ready");
                try {
                    first.get(20, TimeUnit.MILLISECONDS);
                    throw new AssertionError("the first submitted task should be pending");
                } catch (TimeoutException expected) {
                    System.out.println("submission order: first slot blocked; west already has 5");
                }
            } finally {
                gate.countDown();
            }
        }
    }

    static void completionOrder(boolean failWest) throws Exception {
        var gate = new CountDownLatch(1);
        int published = 1; // Last verified export, not a partial result.
        try (var workers = Executors.newFixedThreadPool(2)) {
            try {
                var completed = new ExecutorCompletionService<Part>(workers);
                var slow = completed.submit(() -> east(gate));
                var fast = completed.submit(() -> {
                    if (failWest) throw new IllegalStateException("west unavailable");
                    return new Part("west", 5);
                });
                Future<Part> first = completed.poll(2, TimeUnit.SECONDS);
                check(first == fast && !slow.isDone(), "first completed should be west");
                try {
                    Part ready = first.get();
                    check(!failWest && ready.equals(new Part("west", 5)), "unexpected fast result");
                    check(published == 1, "published partial total");
                    System.out.println("completion order: west progress 5; published still 1");
                    gate.countDown();
                    Future<Part> second = completed.poll(2, TimeUnit.SECONDS);
                    check(second == slow, "east not returned");
                    Part other = second.get();
                    check(other.equals(new Part("east", 2)), "wrong result");
                    published = List.of(ready, other).stream().mapToInt(Part::units).sum();
                    check(published == 7, "new total must be 7");
                    System.out.println("both verified: published 7");
                } catch (ExecutionException error) {
                    check(failWest && error.getCause() instanceof IllegalStateException, "wrong error");
                    check(slow.cancel(true), "remaining work not cancelled");
                    check(published == 1, "failed export replaced old result");
                    System.out.println("west failed first; cancelled slow part; old published 1");
                }
            } finally {
                gate.countDown();
            }
        }
    }

    public static void main(String[] args) throws Exception {
        submissionOrder();
        completionOrder(false);
        completionOrder(true);
    }
}
