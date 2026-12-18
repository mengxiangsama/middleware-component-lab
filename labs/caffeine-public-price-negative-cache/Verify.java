import com.github.benmanes.caffeine.cache.*;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.*;
import java.net.http.*;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.OptionalInt;
import java.util.concurrent.atomic.*;

class Verify {
    static final long ABSENT_TTL = Duration.ofSeconds(30).toNanos();
    static final long PRICE_TTL = Duration.ofSeconds(60).toNanos();
    static final String SKU = "sku-42";

    record Reply(int status, String body) {}

    static void check(boolean ok, String why) {
        if (!ok) throw new AssertionError(why);
    }

    static LoadingCache<String,OptionalInt> cache(AtomicLong ticker, HttpClient client,
                                                   URI base, boolean broken) {
        return Caffeine.newBuilder().maximumSize(32).ticker(ticker::get)
                .expireAfter(new Expiry<String,OptionalInt>() {
                    long ttl(OptionalInt quote) { return quote.isPresent() ? PRICE_TTL : ABSENT_TTL; }
                    public long expireAfterCreate(String key, OptionalInt v, long now) { return ttl(v); }
                    public long expireAfterUpdate(String key, OptionalInt v, long now, long old) { return ttl(v); }
                    public long expireAfterRead(String key, OptionalInt v, long now, long remaining) {
                        return remaining;
                    }
                }).build(key -> {
                    var request = HttpRequest.newBuilder(base.resolve(key)).timeout(Duration.ofSeconds(2)).build();
                    var reply = client.send(request, HttpResponse.BodyHandlers.ofString());
                    if (reply.statusCode() == 404 || (broken && reply.statusCode() != 200)) {
                        return OptionalInt.empty();
                    }
                    if (reply.statusCode() != 200) throw new IOException("quote source status " + reply.statusCode());
                    int cents = Integer.parseInt(reply.body());
                    if (cents < 0) throw new IOException("invalid negative amount");
                    return OptionalInt.of(cents);
                });
    }

    public static void main(String[] args) throws Exception {
        var source = new AtomicReference<>(new Reply(503, "unavailable"));
        var requests = new AtomicInteger();
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/quote/" + SKU, exchange -> {
            try (exchange) {
                requests.incrementAndGet();
                var reply = source.get();
                byte[] body = reply.body().getBytes(StandardCharsets.UTF_8);
                exchange.sendResponseHeaders(reply.status(), body.length);
                exchange.getResponseBody().write(body);
            }
        });
        server.start();
        try (var client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build()) {
            URI endpoint = URI.create("http://127.0.0.1:" + server.getAddress().getPort() + "/quote/");
            var wrong = cache(new AtomicLong(), client, endpoint, true);
            check(wrong.get(SKU).isEmpty(), "503 incorrectly accepted as a missing price in the control");
            source.set(new Reply(200, "0"));
            check(wrong.get(SKU).isEmpty() && requests.get() == 1, "control should suppress free quote");
            System.out.println("control: cached outage hides the restored zero-price quote");

            source.set(new Reply(503, "unavailable"));
            var ticker = new AtomicLong();
            var fixed = cache(ticker, client, endpoint, false);
            try {
                fixed.get(SKU);
                throw new AssertionError("503 must propagate to application as unavailable");
            } catch (java.util.concurrent.CompletionException failure) {
                check(failure.getCause() instanceof IOException &&
                        failure.getCause().getMessage().endsWith("503"), "wrong failure: " + failure);
            }
            check(fixed.getIfPresent(SKU) == null, "503 installed a cache entry");
            source.set(new Reply(200, "0"));
            check(fixed.get(SKU).orElseThrow() == 0 && requests.get() == 3, "recovered free quote");
            System.out.println("503 not cached; next real HTTP request returns valid 0 cents");

            fixed.invalidate(SKU);
            source.set(new Reply(404, "unpriced"));
            check(fixed.get(SKU).isEmpty() && requests.get() == 4, "explicit negative cache");
            source.set(new Reply(200, "1749"));
            ticker.set(ABSENT_TTL - 1);
            check(fixed.get(SKU).isEmpty() && requests.get() == 4, "short negative cache hit");
            // The preceding read must not extend the negative entry's life.
            ticker.set(ABSENT_TTL);
            check(fixed.get(SKU).orElseThrow() == 1749 && requests.get() == 5, "negative expiry");
            ticker.addAndGet(ABSENT_TTL);
            check(fixed.get(SKU).orElseThrow() == 1749 && requests.get() == 5, "longer price lifetime");
            System.out.println("authorized 404 cached for 30s without read extension; 1749 cents reloads at expiry");
        } finally {
            server.stop(0);
        }
    }
}
