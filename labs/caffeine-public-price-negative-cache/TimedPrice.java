import com.github.benmanes.caffeine.cache.Caffeine;
import com.github.benmanes.caffeine.cache.Expiry;
import com.github.benmanes.caffeine.cache.LoadingCache;
import com.github.benmanes.caffeine.cache.Ticker;
import com.sun.net.httpserver.HttpServer;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.OptionalInt;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicLong;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.LongSupplier;

// A single public catalog with one currency. No user-specific offers.
class TimedPrice {
    static final class Unavailable extends RuntimeException {
        Unavailable(String reason) { super(reason); }
        Unavailable(Throwable failure) { super(failure); }
    }

    record Offer(OptionalInt cents, long untilMillis, long sampledNanos, long lifetimeNanos) {
        long remaining(long now) {
            long elapsed = now - sampledNanos;
            return elapsed < 0 ? 0 : Math.max(0, lifetimeNanos - elapsed);
        }
    }

    static final class Lifetime implements Expiry<String, Offer> {
        public long expireAfterCreate(String key, Offer value, long now) {
            return value.remaining(now);
        }
        public long expireAfterUpdate(String key, Offer value, long now, long old) {
            return value.remaining(now);
        }
        public long expireAfterRead(String key, Offer value, long now, long remaining) {
            return remaining;
        }
    }

    record Source(HttpClient client, URI base, LongSupplier epochMillis, Ticker ticker) {
        // Contract: status 200 SKU|cents|exclusiveEpochMillis or 404 SKU|UNPRICED|exclusiveEpochMillis.
        Offer request(String sku) {
            if (!sku.matches("[A-Za-z0-9_-]{1,40}")) throw new IllegalArgumentException("SKU");
            var req = HttpRequest.newBuilder(base.resolve(sku)).timeout(Duration.ofSeconds(2)).build();
            try {
                // Sample the ticker first so a pause between samples only shortens the budget.
                long started = ticker.read();
                long sentMillis = epochMillis.getAsLong();
                var reply = client.send(req, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
                var parts = reply.body().split("[|]", -1);
                if (parts.length != 3 || !sku.equals(parts[0]) || !parts[2].matches("[1-9][0-9]{0,18}")) {
                    throw new Unavailable("invalid envelope");
                }
                OptionalInt cents;
                if (reply.statusCode() == 200 && parts[1].matches("0|[1-9][0-9]{0,9}")) {
                    cents = OptionalInt.of(Integer.parseInt(parts[1]));
                } else if (reply.statusCode() == 404 && parts[1].equals("UNPRICED")) {
                    cents = OptionalInt.empty();
                } else {
                    throw new Unavailable("unconfirmed price");
                }
                long until = Long.parseLong(parts[2]);
                long sampled = ticker.read();
                long elapsed = sampled - started;
                long fromSend = TimeUnit.MILLISECONDS.toNanos(Math.subtractExact(until, sentMillis));
                long fromReply = TimeUnit.MILLISECONDS.toNanos(
                        Math.subtractExact(until, epochMillis.getAsLong()));
                long cap = TimeUnit.SECONDS.toNanos(cents.isPresent() ? 60 : 30);
                long remaining = elapsed < 0 || elapsed >= fromSend ? 0 : fromSend - elapsed;
                return new Offer(cents, until, sampled,
                        Math.clamp(Math.min(remaining, fromReply), 0L, cap));
            } catch (InterruptedException interrupted) {
                Thread.currentThread().interrupt();
                throw new Unavailable(interrupted);
            } catch (IOException | NumberFormatException | ArithmeticException failure) {
                throw new Unavailable(failure);
            }
        }

        boolean expired(Offer value) {
            return epochMillis.getAsLong() >= value.untilMillis() || value.remaining(ticker.read()) == 0;
        }
    }

    static final class Prices {
        private final Source source;
        private final LoadingCache<String, Offer> cache;

        Prices(Source source) {
            this.source = source;
            cache = Caffeine.newBuilder().maximumSize(32).ticker(source.ticker())
                    .expireAfter(new Lifetime()).build(sku -> {
                        Offer value = source.request(sku);
                        if (source.expired(value)) throw new Unavailable("late response");
                        return value;
                    });
        }

        // Call at the last step of building the list item, including on a cache hit.
        OptionalInt display(String sku) {
            return deliver(sku, cache.get(sku));
        }

        private OptionalInt deliver(String sku, Offer value) {
            if (source.expired(value)) {
                cache.asMap().remove(sku, value); // A new offer may already be installed.
                throw new Unavailable("expired at delivery");
            }
            return value.cents();
        }
    }

    // Loopback fixture. A response can cross the boundary without a timing-dependent sleep.
    static final String SKU = "sku-42";
    static final long START = 1_800_000_000_000L;
    record Reply(int status, String body, long delayMillis) {}
    final AtomicLong wall = new AtomicLong(START);
    final AtomicLong rollbackMillis = new AtomicLong();
    final AtomicLong ticks = new AtomicLong();
    final AtomicInteger calls = new AtomicInteger();
    final AtomicReference<Reply> reply = new AtomicReference<>();

    void advance(long millis) {
        ticks.addAndGet(TimeUnit.MILLISECONDS.toNanos(millis));
        wall.addAndGet(millis);
    }

    void respond(int status, String amount, long life, long delay) {
        reply.set(new Reply(status, SKU + "|" + amount + "|" + (wall.get() + life), delay));
    }

    static void check(boolean ok, String message) {
        if (!ok) throw new AssertionError(message);
    }

    static void unavailable(Runnable read, String reason) {
        try {
            read.run();
            throw new AssertionError("accepted " + reason);
        } catch (Unavailable failure) {
            check(reason.equals(failure.getMessage()), "unexpected failure " + failure);
        }
    }

    void exercise(Source source) throws Exception {
        LoadingCache<String, Offer> control = Caffeine.newBuilder().maximumSize(32)
                .ticker(source.ticker()).expireAfter(new Lifetime()).build(source::request);
        respond(200, "1290", 1_000, 1_000);
        var late = control.get(SKU);
        check(late.cents().orElseThrow() == 1290 && source.expired(late)
                && control.getIfPresent(SKU) == null && calls.get() == 1, "late first get");
        System.out.println("CONTROL deadline reached in HTTP: first get=1290, next lookup=miss, calls=1");

        var prices = new Prices(source);
        respond(200, "1290", 1_000, 1_000);
        unavailable(() -> prices.display(SKU), "late response");
        check(prices.cache.getIfPresent(SKU) == null && calls.get() == 2, "late cached or retried");
        respond(200, "0", 2_000, 500);
        check(prices.display(SKU).orElseThrow() == 0 && calls.get() == 3, "free recovery");
        advance(1_499);
        check(prices.display(SKU).orElseThrow() == 0 && calls.get() == 3, "last valid millisecond");
        System.out.println("PASS late=unavailable, next HTTP=0, hit 1 ms before cutoff, calls=3");

        // A reader has the old offer in hand. Another request reloads at the boundary.
        var held = new CountDownLatch(1);
        var resume = new CountDownLatch(1);
        try (var pool = Executors.newSingleThreadExecutor()) {
            var reader = pool.submit(() -> {
                Offer old = prices.cache.get(SKU);
                held.countDown();
                if (!resume.await(5, TimeUnit.SECONDS)) throw new AssertionError("reader stalled");
                return prices.deliver(SKU, old);
            });
            try {
                check(held.await(5, TimeUnit.SECONDS), "no cache hit");
                advance(1);
                check(prices.cache.getIfPresent(SKU) == null, "business deadline extended");
                respond(200, "1749", 90_000, 0);
                check(prices.display(SKU).orElseThrow() == 1749 && calls.get() == 4, "new price");
            } finally {
                resume.countDown();
            }
            try {
                reader.get(5, TimeUnit.SECONDS);
                throw new AssertionError("old hit displayed");
            } catch (ExecutionException error) {
                check(error.getCause() instanceof Unavailable u
                        && "expired at delivery".equals(u.getMessage()), "wrong reader failure");
            }
        }
        check(prices.display(SKU).orElseThrow() == 1749 && calls.get() == 4, "new offer evicted");
        advance(60_000);
        check(prices.cache.getIfPresent(SKU) == null, "price cap");
        System.out.println("PASS old hit withheld, replacement=1749 retained, calls=4, cap=60s");

        reply.set(new Reply(404, "route missing", 0));
        unavailable(() -> prices.display(SKU), "invalid envelope");
        respond(503, "UNPRICED", 10_000, 0);
        unavailable(() -> prices.display(SKU), "unconfirmed price");
        respond(404, "UNPRICED", 100, 101);
        unavailable(() -> prices.display(SKU), "late response");
        respond(404, "UNPRICED", 2_000, 0);
        check(prices.display(SKU).isEmpty() && calls.get() == 8, "confirmed absence");
        advance(1_999);
        check(prices.display(SKU).isEmpty() && calls.get() == 8, "absence lost early");
        advance(1);
        respond(200, "990", 5_000, 0);
        check(prices.display(SKU).orElseThrow() == 990 && calls.get() == 9, "negative deadline");
        System.out.println("PASS gateway 404 / 503 / late absence withheld, valid absence 2s then 990, calls=9");

        wall.addAndGet(5_000);
        unavailable(() -> prices.display(SKU), "expired at delivery");
        check(prices.cache.getIfPresent(SKU) == null, "stale wall-clock entry retained");
        respond(404, "UNPRICED", 90_000, 0);
        check(prices.display(SKU).isEmpty() && calls.get() == 10, "reload after clock jump");
        wall.addAndGet(-1_000);
        advance(30_000);
        check(prices.cache.getIfPresent(SKU) == null, "absence cap");
        System.out.println("PASS wall jump withheld stale hit, reload succeeded, absence cap=30s, calls=10");

        respond(200, "790", 3_000, 0);
        check(prices.display(SKU).orElseThrow() == 790, "short price");
        wall.addAndGet(-2_000);
        advance(3_000);
        check(prices.cache.getIfPresent(SKU) == null, "clock rollback extended short price");
        reply.set(new Reply(200, SKU + "|0", 0));
        unavailable(() -> prices.display(SKU), "invalid envelope");
        reply.set(new Reply(200, "other|0|" + (wall.get() + 5_000), 0));
        unavailable(() -> prices.display(SKU), "invalid envelope");
        respond(200, "-1", 5_000, 0);
        unavailable(() -> prices.display(SKU), "unconfirmed price");
        respond(200, "1590", 5_000, 0);
        check(prices.display(SKU).orElseThrow() == 1590 && calls.get() == 15, "bad response cached");
        System.out.println("PASS rollback did not extend 3s quote; missing cutoff / wrong SKU / negative withheld; 1590, calls=15");

        advance(5_000);
        respond(200, "790", 500, 500);
        rollbackMillis.set(400);
        unavailable(() -> prices.display(SKU), "late response");
        check(prices.cache.getIfPresent(SKU) == null && calls.get() == 16, "late price retained");

        // Restore the fixture clock before starting another trusted request.
        wall.addAndGet(400);
        respond(404, "UNPRICED", 500, 500);
        rollbackMillis.set(400);
        unavailable(() -> prices.display(SKU), "late response");
        check(prices.cache.getIfPresent(SKU) == null && calls.get() == 17, "late absence retained");

        wall.addAndGet(400);
        respond(200, "0", 500, 300);
        rollbackMillis.set(250);
        check(prices.display(SKU).orElseThrow() == 0, "valid zero withheld");
        advance(199);
        check(prices.display(SKU).orElseThrow() == 0 && calls.get() == 18, "early eviction");
        advance(1);
        check(prices.cache.getIfPresent(SKU) == null, "rollback renewed price");
        wall.addAndGet(250);
        respond(200, "1590", 1_000, 0);
        check(prices.display(SKU).orElseThrow() == 1590 && calls.get() == 19, "reload failed");
        System.out.println("PASS in-flight rollback: late 790 and UNPRICED withheld, neither cached");
        System.out.println("PASS 500ms offer, 300ms elapsed: zero at 499ms, miss at 500ms, reload=1590 calls=19");
    }

    public static void main(String[] args) throws Exception {
        var demo = new TimedPrice();
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/price/" + SKU, exchange -> {
            try (exchange) {
                demo.calls.incrementAndGet();
                var response = demo.reply.get();
                demo.advance(response.delayMillis());
                demo.wall.addAndGet(-demo.rollbackMillis.getAndSet(0));
                byte[] bytes = response.body().getBytes(StandardCharsets.UTF_8);
                exchange.sendResponseHeaders(response.status(), bytes.length);
                exchange.getResponseBody().write(bytes);
            }
        });
        server.start();
        try (var client = HttpClient.newBuilder().proxy(HttpClient.Builder.NO_PROXY)
                .connectTimeout(Duration.ofSeconds(2)).build()) {
            demo.exercise(new Source(client, URI.create("http://127.0.0.1:" + server.getAddress().getPort()
                    + "/price/"), demo.wall::get, demo.ticks::get));
        } finally {
            server.stop(0);
        }
    }
}
