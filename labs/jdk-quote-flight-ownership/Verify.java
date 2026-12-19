import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeoutException;

import static java.util.concurrent.TimeUnit.SECONDS;

class Verify {
    record Quote(long cents, int revision) {}
    record Join(CompletableFuture<Quote> owner, boolean dispatch) {
        CompletableFuture<Quote> callerView() { return owner.copy(); }
    }

    static final class Flights {
        final ConcurrentHashMap<String, CompletableFuture<Quote>> active =
                new ConcurrentHashMap<>();

        Join join(String key) {
            var candidate = new CompletableFuture<Quote>();
            var existing = active.putIfAbsent(key, candidate);
            return existing == null ? new Join(candidate, true) : new Join(existing, false);
        }

        boolean retire(String key, CompletableFuture<Quote> owner) {
            if (!active.remove(key, owner)) return false;
            owner.completeExceptionally(new TimeoutException("upstream budget ended"));
            return true;
        }

        boolean finish(String key, CompletableFuture<Quote> owner, Quote quote) {
            // The removal also elects which callback may complete this flight.
            if (!active.remove(key, owner)) return false;
            return owner.complete(quote);
        }

        void legacyFinish(String key, CompletableFuture<Quote> owner, Quote quote) {
            active.remove(key);
            owner.complete(quote);
        }
    }

    static void require(boolean pass, String label) {
        if (!pass) throw new AssertionError(label);
    }

    static void expired(CompletableFuture<Quote> view) throws Exception {
        try {
            view.get(5, SECONDS);
        } catch (ExecutionException e) {
            require(e.getCause() instanceof TimeoutException, "retired upstream must time out");
            return;
        }
        throw new AssertionError("retired flight unexpectedly returned a quote");
    }

    static void exercise(boolean safe) throws Exception {
        String key = "tenant1/east/carrier1/basket7/address3";
        var oldPrice = new Quote(900, 1);
        var newPrice = new Quote(1200, 2);
        var flights = new Flights();
        int dispatches = 0;
        var a = flights.join(key);
        if (a.dispatch()) dispatches++;
        var expiredView = a.callerView();
        require(flights.retire(key, a.owner()), "first flight must retire");
        expired(expiredView);
        var b = flights.join(key);
        if (b.dispatch()) dispatches++;
        var current = b.callerView();
        require(a.owner() != b.owner() && b.dispatch(), "retry must own a new flight");

        try (var callbacks = Executors.newSingleThreadExecutor()) {
            callbacks.submit(() -> {
                if (safe) require(!flights.finish(key, a.owner(), oldPrice), "stale callback won");
                else flights.legacyFinish(key, a.owner(), oldPrice);
            }).get(5, SECONDS);

            var c = flights.join(key);
            if (c.dispatch()) dispatches++;
            var later = c.callerView();
            require(!current.isDone(), "old response must not feed the new client");
            if (safe) {
                require(!c.dispatch() && c.owner() == b.owner(), "new retry is still shareable");
                require(!flights.retire(key, a.owner()), "stale timer must not retire retry");
                require(flights.finish(key, b.owner(), newPrice), "retry must finish");
                require(newPrice.equals(later.get(5, SECONDS)), "later caller sees 1200c");
                require(dispatches == 2 && flights.active.isEmpty(), "exact count and cleanup");
            } else {
                require(c.dispatch() && c.owner() != b.owner(), "legacy loses new in-flight entry");
                require(dispatches == 3, "legacy causes third launch");
                flights.legacyFinish(key, b.owner(), newPrice);
                flights.legacyFinish(key, c.owner(), newPrice);
            }
            require(newPrice.equals(current.get(5, SECONDS)), "retry caller sees 1200c");
            expired(expiredView);
        }
        System.out.printf("%s launches=%d; retry got %dc revision %d%n",
                safe ? "ownership checked" : "remove(key)", dispatches,
                newPrice.cents(), newPrice.revision());
    }

    public static void main(String[] args) throws Exception {
        exercise(false);
        exercise(true);
    }
}
