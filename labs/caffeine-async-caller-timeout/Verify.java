import com.github.benmanes.caffeine.cache.AsyncCache;
import com.github.benmanes.caffeine.cache.Caffeine;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;

class Verify {
    record Scenario(AsyncCache<String,Integer> cache, CompletableFuture<Integer> upstream,
                    AtomicInteger loads) {
        static Scenario start() {
            return new Scenario(Caffeine.newBuilder().maximumSize(100).buildAsync(),
                                new CompletableFuture<>(), new AtomicInteger());
        }

        CompletableFuture<Integer> request() {
            return cache.get("sku-42", (key, executor) -> {
                loads.incrementAndGet();
                return upstream;
            });
        }
    }

    static void timedOut(CompletableFuture<?> value) throws Exception {
        try {
            value.get(3, TimeUnit.SECONDS);
        } catch (ExecutionException e) {
            if (e.getCause() instanceof TimeoutException) return;
            throw e;
        }
        throw new AssertionError("expected timeout on the caller's view");
    }

    static void check(boolean flag, String reason) {
        if (!flag) throw new AssertionError(reason);
    }

    public static void main(String[] args) throws Exception {
        var bad = Scenario.start();
        var a = bad.request();
        var b = bad.request();
        check(a == b && bad.loads().get() == 1, "cache did not coalesce the load");
        a.orTimeout(20, TimeUnit.MILLISECONDS);
        timedOut(a);
        timedOut(b);
        check(!bad.upstream().complete(219), "shared result survived the bad caller");

        var good = Scenario.start();
        var impatient = good.request().copy().orTimeout(20, TimeUnit.MILLISECONDS);
        var patient = good.request().copy().orTimeout(2, TimeUnit.SECONDS);
        timedOut(impatient);
        check(!good.upstream().isDone(), "caller timeout altered the shared load");
        check(good.upstream().complete(219), "origin response discarded");
        check(patient.get(3, TimeUnit.SECONDS) == 219, "the patient caller did not receive the quote");
        check(good.request().get(3, TimeUnit.SECONDS) == 219 && good.loads().get() == 1,
              "resolved quote not reused");
        System.out.println("shared future: both callers timed out; copied views: first timed out, second read 219; one load");
    }
}
