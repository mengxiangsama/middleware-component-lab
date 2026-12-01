package io.github.middlewarelab.quota;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import io.github.bucket4j.Bucket;
import io.github.bucket4j.TimeMeter;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class ShopQuotaServer implements AutoCloseable {
    private static final long NANOS_PER_SECOND = Duration.ofSeconds(1).toNanos();

    private final HttpServer server;
    private final ExecutorService workers;

    public static ShopQuotaServer start(TimeMeter clock) throws IOException {
        var buckets = Map.of(
                "/shops/shop-a/quotes", newShopBucket(clock),
                "/shops/shop-b/quotes", newShopBucket(clock));
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/shops/", exchange -> handle(exchange, buckets));
        var workers = Executors.newFixedThreadPool(4);
        server.setExecutor(workers);
        server.start();
        return new ShopQuotaServer(server, workers);
    }

    private ShopQuotaServer(HttpServer server, ExecutorService workers) {
        this.server = server;
        this.workers = workers;
    }

    public URI baseUri() {
        return URI.create("http://127.0.0.1:" + server.getAddress().getPort());
    }

    private static Bucket newShopBucket(TimeMeter clock) {
        return Bucket.builder()
                .addLimit(limit -> limit.capacity(3).refillGreedy(3, Duration.ofSeconds(6)))
                .withCustomTimePrecision(clock)
                .build();
    }

    private static void handle(HttpExchange exchange, Map<String, Bucket> buckets) throws IOException {
        try (exchange) {
            if (!exchange.getRequestMethod().equals("GET")) {
                exchange.getResponseHeaders().set("Allow", "GET");
                respond(exchange, 405, "method not allowed");
                return;
            }

            var bucket = buckets.get(exchange.getRequestURI().getPath());
            if (bucket == null) {
                respond(exchange, 404, "unknown shop route");
                return;
            }

            var probe = bucket.tryConsumeAndReturnRemaining(1);
            if (probe.isConsumed()) {
                respond(exchange, 200, "quote accepted");
                return;
            }

            long waitNanos = probe.getNanosToWaitForRefill();
            long retryAfterSeconds = 1 + (Math.max(1, waitNanos) - 1) / NANOS_PER_SECOND;
            exchange.getResponseHeaders().set("Retry-After", Long.toString(retryAfterSeconds));
            respond(exchange, 429, "quota exhausted");
        }
    }

    private static void respond(HttpExchange exchange, int status, String message) throws IOException {
        byte[] body = message.getBytes(StandardCharsets.UTF_8);
        exchange.getResponseHeaders().set("Content-Type", "text/plain; charset=utf-8");
        exchange.getResponseHeaders().set("Cache-Control", "no-store");
        exchange.sendResponseHeaders(status, body.length);
        exchange.getResponseBody().write(body);
    }

    @Override
    public void close() {
        server.stop(0);
        workers.shutdownNow();
    }
}
