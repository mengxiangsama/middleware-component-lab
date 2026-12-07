import com.github.benmanes.caffeine.cache.Cache;
import com.github.benmanes.caffeine.cache.Caffeine;
import com.github.benmanes.caffeine.cache.Expiry;
import java.time.Duration;
import java.util.concurrent.atomic.AtomicLong;

class Verify {
    record Quote(int cents, long deadline) {}

    static long sec(long seconds) { return Duration.ofSeconds(seconds).toNanos(); }
    static long remaining(Quote value, long now) {
        return Math.max(0, value.deadline() - now);
    }

    static Cache<String, Quote> cache(AtomicLong ticker, boolean refreshExpiryOnUpdate) {
        return Caffeine.newBuilder().ticker(ticker::get)
            .expireAfter(new Expiry<String, Quote>() {
                @Override public long expireAfterCreate(String key, Quote value, long now) {
                    return remaining(value, now);
                }

                @Override public long expireAfterUpdate(String key, Quote value, long now, long currentDuration) {
                    return refreshExpiryOnUpdate ? remaining(value, now) : currentDuration;
                }

                @Override public long expireAfterRead(String key, Quote value, long now, long currentDuration) {
                    return currentDuration;
                }
            }).build();
    }

    static void expect(Cache<String, Quote> cache, String key, Integer cents) {
        Quote value = cache.getIfPresent(key);
        if (cents == null ? value != null : value == null || value.cents() != cents) {
            throw new AssertionError(key + " expected " + cents + " got " + value);
        }
    }

    public static void main(String[] args) {
        var ticker = new AtomicLong();
        var bad = cache(ticker, false);
        var good = cache(ticker, true);
        for (var cache : java.util.List.of(bad, good)) {
            cache.put("000021", new Quote(1190, sec(10)));
            cache.put("000022", new Quote(1690, sec(12)));
            expect(cache, "000021", 1190);
        }
        ticker.set(sec(3));
        for (var cache : java.util.List.of(bad, good)) {
            cache.put("000021", new Quote(1290, sec(5)));
            expect(cache, "000021", 1290);
        }
        ticker.set(sec(4));
        expect(good, "000021", 1290);
        ticker.set(sec(5));
        expect(bad, "000021", 1290);
        expect(good, "000021", null);
        expect(good, "000022", 1690);
        good.put("expired", new Quote(1, sec(4)));
        expect(good, "expired", null);
        ticker.set(sec(12));
        expect(good, "000022", null);
        System.out.println("At t=5s stale-update policy still serves 1290 cents; corrected cache misses.");
        System.out.println("Read at t=4s did not renew it; other SKU lives to t=12s; expired source rejected.");
    }
}
