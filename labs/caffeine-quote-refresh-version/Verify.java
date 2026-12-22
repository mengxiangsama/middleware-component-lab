import com.github.benmanes.caffeine.cache.CacheLoader;
import com.github.benmanes.caffeine.cache.Caffeine;
import com.github.benmanes.caffeine.cache.LoadingCache;
import java.time.Duration;
import java.util.Objects;
import java.util.concurrent.CompletionException;
import java.util.concurrent.atomic.AtomicLong;
import java.util.concurrent.atomic.AtomicReference;

class Verify {
    record Quote(long generation, int cents) {}
    static final String SKU = "000021";
    static final Quote V2 = new Quote(2, 21900);
    static final Quote V3 = new Quote(3, 23900);
    static final Quote V4 = new Quote(4, 24900);

    static LoadingCache<String, Quote> cache(AtomicLong nanos, AtomicReference<Quote> authority,
                                              AtomicReference<Quote> replica, boolean guard) {
        return Caffeine.newBuilder().ticker(nanos::get).executor(Runnable::run)
            .expireAfterWrite(Duration.ofSeconds(10))
            .build(new CacheLoader<String, Quote>() {
                public Quote load(String key) {
                    return authority.get();      // cold loads must not trust a lagging replica
                }
                public Quote reload(String key, Quote old) {
                    Quote next = replica.get();
                    if (guard && (next.generation() < old.generation()
                                  || next.generation() == old.generation() && !next.equals(old))) {
                        throw new IllegalStateException("inconsistent quote generation");
                    }
                    return next;
                }
            });
    }

    static void eq(Object actual, Object expected) {
        if (!Objects.equals(actual, expected))
            throw new AssertionError("expected " + expected + "; got " + actual);
    }

    static void rejected(LoadingCache<String, Quote> cache) {
        try {
            cache.refresh(SKU).join();
            throw new AssertionError("invalid refresh succeeded");
        } catch (CompletionException exc) {
            eq(exc.getCause().getMessage(), "inconsistent quote generation");
        }
        eq(cache.getIfPresent(SKU), V2);
    }

    public static void main(String[] args) {
        var clock = new AtomicLong();
        var authority = new AtomicReference<>(V2);
        var replica = new AtomicReference<>(new Quote(1, 14900));
        var naive = cache(clock, authority, replica, false);
        var guarded = cache(clock, authority, replica, true);
        eq(naive.get(SKU), V2);
        eq(guarded.get(SKU), V2);

        clock.set(Duration.ofSeconds(4).toNanos());
        eq(naive.refresh(SKU).join(), new Quote(1, 14900));
        eq(naive.getIfPresent(SKU), new Quote(1, 14900));
        rejected(guarded);
        clock.set(Duration.ofSeconds(7).toNanos());
        replica.set(new Quote(2, 19900));
        rejected(guarded);
        System.out.println("unchecked refresh 21900 -> 14900; rejected old version and same-version mismatch");

        authority.set(V3);
        clock.set(Duration.ofSeconds(10).toNanos());
        eq(naive.getIfPresent(SKU), new Quote(1, 14900));
        eq(guarded.getIfPresent(SKU), null);
        eq(guarded.get(SKU), V3);
        authority.set(V4);
        replica.set(V4);
        clock.set(Duration.ofSeconds(11).toNanos());
        eq(guarded.refresh(SKU).join(), V4);
        eq(guarded.getIfPresent(SKU), V4);
        System.out.println("rejected refresh did not extend TTL; cold authoritative load 23900; valid refresh 24900");
    }
}
