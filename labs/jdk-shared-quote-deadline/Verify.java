import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

public class Verify {
    record Quote(String sku, long cents, long revision) {}
    static final Quote FRESH = new Quote("SKU-42", 1190, 28);

    static void expect(boolean ok, String info) {
        if (!ok) throw new AssertionError(info);
    }

    static void timedOut(CompletableFuture<?> f) throws Exception {
        try {
            f.get(3, TimeUnit.SECONDS);
            throw new AssertionError("expected completion with TimeoutException");
        } catch (ExecutionException failed) {
            if (!(failed.getCause() instanceof TimeoutException)) throw failed;
        }
    }

    public static void main(String[] args) throws Exception {
        var sharedBad = new CompletableFuture<Quote>();
        var patientBad = sharedBad.copy();
        var shortBad = sharedBad.orTimeout(40, TimeUnit.MILLISECONDS);
        expect(sharedBad == shortBad, "orTimeout should return the same future");
        timedOut(shortBad);
        timedOut(patientBad);
        expect(!sharedBad.complete(FRESH), "the timed-out shared result was already completed");

        var sharedGood = new CompletableFuture<Quote>();
        var patientGood = sharedGood.copy();
        var shortGood = sharedGood.copy().orTimeout(40, TimeUnit.MILLISECONDS);
        timedOut(shortGood);
        expect(!sharedGood.isDone() && !patientGood.isDone(), "short waiter affected shared completion");
        var callerDisconnected = sharedGood.copy();
        expect(callerDisconnected.cancel(false), "private cancellation failed");
        expect(!sharedGood.isDone(), "private cancellation stopped shared result");
        expect(sharedGood.complete(FRESH), "the upstream result should still be accepted");
        expect(FRESH.equals(patientGood.get(3, TimeUnit.SECONDS)), "patient caller lost latest quote");
        timedOut(shortGood);
        System.out.println("PASS: direct orTimeout failed both waiters; per-waiter copy isolated deadline/cancel, shared returned SKU-42 1190 rev=28");
    }
}
