import java.util.concurrent.*;
import java.util.function.BiFunction;

public class Verify {
    static void require(boolean ok, String label) {
        if (!ok) throw new AssertionError(label);
    }

    // The watchdog distinguishes a timed get from the future itself timing out.
    static void wasQuoteTimeout(CompletableFuture<?> quote) throws Exception {
        try {
            quote.get(5, TimeUnit.SECONDS);
            throw new AssertionError("quote unexpectedly completed normally");
        } catch (ExecutionException ex) {
            require(ex.getCause() instanceof TimeoutException, "quote did not expire");
        }
    }

    static void run(boolean isolated) throws Exception {
        try (var audit = Executors.newSingleThreadExecutor(
                runnable -> new Thread(runnable, "quote-audit-fixture"))) {
            var entered = new CountDownLatch(1);
            var release = new CountDownLatch(1);
            var slow = new CompletableFuture<Integer>();
            BiFunction<Integer, Throwable, String> failure = (cents, err) -> {
                require(err instanceof TimeoutException, "warehouse A should time out");
                System.out.println("warehouse A audit thread: " + Thread.currentThread().getName());
                entered.countDown();
                try {
                    require(release.await(8, TimeUnit.SECONDS), "audit fixture exceeded guard");
                } catch (InterruptedException ex) {
                    Thread.currentThread().interrupt();
                    throw new CompletionException(ex);
                }
                return "warehouse A: quote unavailable";
            };
            var notified = isolated ? slow.handleAsync(failure, audit) : slow.handle(failure);
            try {
                slow.orTimeout(25, TimeUnit.MILLISECONDS);
                require(entered.await(5, TimeUnit.SECONDS), "audit callback never entered");

                // A different customer and independent source Future.
                var unrelated = new CompletableFuture<Integer>().orTimeout(25, TimeUnit.MILLISECONDS);
                if (isolated) {
                    wasQuoteTimeout(unrelated);
                    require(!notified.isDone(), "audit should still be blocked");
                    System.out.println("fixed: warehouse B report timed out while A audit still blocked");
                } else {
                    try {
                        unrelated.get(350, TimeUnit.MILLISECONDS);
                        throw new AssertionError("unrelated quote unexpectedly succeeded");
                    } catch (TimeoutException watcherExpired) {
                        require(!unrelated.isDone(), "this is the watcher deadline, not B's timeout");
                        System.out.println("negative: after 350 ms the 25 ms B timeout was still pending");
                    }
                }
                release.countDown();
                wasQuoteTimeout(unrelated);
                require("warehouse A: quote unavailable".equals(notified.get(5, TimeUnit.SECONDS)),
                        "audit returned an unexpected result");
            } finally {
                release.countDown();
            }
        }
    }

    public static void main(String[] args) throws Exception {
        run(false);
        run(true);
    }
}
