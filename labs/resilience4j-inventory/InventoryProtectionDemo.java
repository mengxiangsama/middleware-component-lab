import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import io.github.resilience4j.bulkhead.Bulkhead;
import io.github.resilience4j.bulkhead.BulkheadFullException;
import io.github.resilience4j.circuitbreaker.CallNotPermittedException;
import io.github.resilience4j.circuitbreaker.CircuitBreaker;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.time.InstantSource;
import java.time.ZoneOffset;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.Supplier;

import static java.util.concurrent.TimeUnit.SECONDS;

public final class InventoryProtectionDemo {
    private static final InventoryReader.Status OK = InventoryReader.Status.QUANTITY;
    private static final InventoryReader.Status MISSING = InventoryReader.Status.NOT_FOUND;
    private static final InventoryReader.Status OPEN = InventoryReader.Status.CIRCUIT_OPEN;
    private static final InventoryReader.Status ERROR = InventoryReader.Status.UNAVAILABLE;

    private final ConcurrentHashMap<String, Integer> calls = new ConcurrentHashMap<>();
    private final CountDownLatch entered = new CountDownLatch(1);
    private final CountDownLatch release = new CountDownLatch(1);
    private final AtomicReference<Instant> now = new AtomicReference<>(Instant.EPOCH);
    private URI base;

    public static void main(String[] args) throws Exception {
        new InventoryProtectionDemo().run();
    }

    private void run() throws Exception {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        var workers = Executors.newFixedThreadPool(3);
        server.setExecutor(workers);
        server.createContext("/stock/", this::serve);
        server.start();
        try {
            base = URI.create("http://127.0.0.1:" + server.getAddress().getPort() + "/stock/");
            localOverload();
            missingAndZero();
            retryAndRecover();
            badResponses();
            mixedProbe();
        } finally {
            release.countDown();
            server.stop(0);
            workers.shutdownNow();
            require(workers.awaitTermination(3, SECONDS), "HTTP workers did not stop");
        }
    }

    private void serve(HttpExchange exchange) throws IOException {
        try (exchange) {
            String sku = exchange.getRequestURI().getPath().substring("/stock/".length());
            int attempt = calls.merge(sku, 1, Integer::sum);
            if (sku.equals("slow")) {
                entered.countDown();
                try {
                    if (!release.await(4, SECONDS)) throw new IOException("Test did not release request");
                } catch (InterruptedException interrupted) {
                    Thread.currentThread().interrupt();
                    return;
                }
            }
            switch (sku) {
                case "missing" -> respond(exchange, 404, "SKU_NOT_FOUND");
                case "wrong-route" -> respond(exchange, 404, "route not found");
                case "zero" -> respond(exchange, 200, "0");
                case "negative" -> respond(exchange, 200, "-1");
                case "overflow" -> respond(exchange, 200, "2147483648");
                case "down" -> respond(exchange, 503, "offline");
                case "busy" -> {
                    exchange.getResponseHeaders().set("Retry-After", "30");
                    respond(exchange, 503, "later");
                }
                case "flaky", "mixed" -> respond(exchange, attempt == 1 ? 503 : 200, "42");
                default -> respond(exchange, 200, "42");
            }
        }
    }

    private static void respond(HttpExchange exchange, int code, String text) throws IOException {
        byte[] bytes = text.getBytes(StandardCharsets.UTF_8);
        exchange.sendResponseHeaders(code, bytes.length);
        exchange.getResponseBody().write(bytes);
    }

    private InventoryReader reader(AtomicInteger retries) {
        InstantSource clock = now::get;
        InventoryReader reader = new InventoryReader(base, 1, clock.withZone(ZoneOffset.UTC));
        reader.retry.getEventPublisher().onRetry(event -> {
            require(reader.bulkhead.getMetrics().getAvailableConcurrentCalls() == 1,
                    "Permit held during retry backoff");
            retries.incrementAndGet();
        });
        return reader;
    }

    private int total() {
        return calls.values().stream().mapToInt(Integer::intValue).sum();
    }

    private static void expect(InventoryReader reader, String sku, InventoryReader.Status status, Integer count) {
        InventoryReader.Result result = reader.read(sku);
        require(result.equals(new InventoryReader.Result(status, count)), sku + " returned " + result);
    }

    private void localOverload() throws Exception {
        AtomicInteger retries = new AtomicInteger();
        InventoryReader reader = reader(retries);
        var caller = Executors.newSingleThreadExecutor();
        // Deliberately place local admission inside another breaker for the control.
        var wrong = CircuitBreaker.of("wrong-order", reader.breaker.getCircuitBreakerConfig());
        Supplier<Integer> misplaced = CircuitBreaker.decorateSupplier(wrong,
                Bulkhead.decorateSupplier(reader.bulkhead, () -> 42));
        try {
            var first = caller.submit(() -> reader.read("slow"));
            require(entered.await(3, SECONDS), "First GET did not arrive");
            for (int i = 0; i < 2; i++) {
                expect(reader, "healthy", InventoryReader.Status.BUSY, null);
                try {
                    misplaced.get();
                    throw new AssertionError("Control should be full");
                } catch (BulkheadFullException expected) {
                    // Neither rejection reached the origin.
                }
            }
            require(wrong.getState() == CircuitBreaker.State.OPEN, "Control did not falsely open");
            require(reader.breaker.getState() == CircuitBreaker.State.CLOSED
                    && reader.breaker.getMetrics().getNumberOfBufferedCalls() == 0
                    && retries.get() == 0 && total() == 1, "Local rejection reached the breaker or HTTP");
            release.countDown();
            require(first.get(3, SECONDS).equals(new InventoryReader.Result(OK, 42)), "Held GET failed");
            try {
                misplaced.get();
                throw new AssertionError("Control unexpectedly admitted a healthy call");
            } catch (CallNotPermittedException expected) {
                // The incorrect order still denies access after the local permit is free.
            }
            expect(reader, "healthy", OK, 42);
            require(total() == 2 && calls.get("healthy") == 1, "Unexpected origin traffic");
            System.out.println("local busy=2 HTTP_during_hold=1 wrong=OPEN measured=0 after_release=42");
        } finally {
            release.countDown();
            caller.shutdownNow();
            require(caller.awaitTermination(3, SECONDS), "Caller did not stop");
        }
    }

    private void missingAndZero() {
        AtomicInteger retries = new AtomicInteger();
        InventoryReader reader = reader(retries);
        int start = total();
        expect(reader, "missing", MISSING, null);
        expect(reader, "missing", MISSING, null);
        require(reader.breaker.getMetrics().getNumberOfBufferedCalls() == 0, "Missing SKU counted");
        expect(reader, "healthy", OK, 42);
        expect(reader, "zero", OK, 0);
        require(total() == start + 4 && retries.get() == 0, "Unexpected retry on missing SKU");
        System.out.println("missing=2 measured=0 healthy=42 zero=0 retries=0");
    }

    private void retryAndRecover() {
        AtomicInteger retries = new AtomicInteger();
        InventoryReader reader = reader(retries);
        int start = total();
        expect(reader, "flaky", OK, 42);
        require(retries.get() == 1 && calls.get("flaky") == 2, "Transient retry failed");
        expect(reader, "down", OPEN, null);
        require(total() == start + 4 && retries.get() == 3 && calls.get("down") == 2,
                "Two 503s should open the circuit before the third GET");
        expect(reader, "healthy", OPEN, null);
        require(total() == start + 4 && retries.get() == 3
                && reader.breaker.getMetrics().getNumberOfNotPermittedCalls() == 2,
                "Open circuit added traffic or retries");
        System.out.println("flaky HTTP=2 result=42 down HTTP=2 blocked=2");

        // Advance only the injected breaker clock. The HTTP calls and Retry waits are real.
        now.updateAndGet(t -> t.plusSeconds(6));
        expect(reader, "down", OPEN, null);
        require(reader.breaker.getState() == CircuitBreaker.State.OPEN
                && calls.get("down") == 4 && retries.get() == 5, "Half-open failure did not reopen");
        now.updateAndGet(t -> t.plusSeconds(6));
        expect(reader, "missing", MISSING, null);
        require(reader.breaker.getState() == CircuitBreaker.State.HALF_OPEN
                && reader.breaker.getMetrics().getNumberOfBufferedCalls() == 0, "Missing SKU settled probe");
        expect(reader, "healthy", OK, 42);
        require(reader.breaker.getState() == CircuitBreaker.State.HALF_OPEN, "Closed after one probe");
        expect(reader, "zero", OK, 0);
        require(reader.breaker.getState() == CircuitBreaker.State.CLOSED
                && total() == start + 9 && retries.get() == 5, "Two probes did not close");
        System.out.println("probe 503+503=OPEN missing=HALF_OPEN 42=HALF_OPEN 0=CLOSED");
    }

    private void mixedProbe() {
        AtomicInteger retries = new AtomicInteger();
        InventoryReader reader = reader(retries);
        expect(reader, "down", OPEN, null);
        require(reader.breaker.getState() == CircuitBreaker.State.OPEN, "Expected open circuit");
        int start = total();
        int previous = retries.get();
        now.updateAndGet(t -> t.plusSeconds(6));
        expect(reader, "mixed", OK, 42);
        require(total() == start + 2 && calls.get("mixed") == 2 && retries.get() == previous + 1
                && reader.breaker.getState() == CircuitBreaker.State.CLOSED, "Mixed probes did not close");
        System.out.println("mixed reads=1 HTTP=2 retries=1 503+200=CLOSED");
    }

    private void badResponses() {
        AtomicInteger retries = new AtomicInteger();
        InventoryReader reader = reader(retries);
        int start = total();
        expect(reader, "wrong-route", ERROR, null);
        expect(reader, "negative", ERROR, null);
        expect(reader, "healthy", OPEN, null);
        require(total() == start + 2 && retries.get() == 0, "Bad route or payload misclassified");
        reader = reader(retries);
        expect(reader, "overflow", ERROR, null);
        expect(reader, "busy", ERROR, null);
        require(total() == start + 4 && retries.get() == 0, "Retried invalid stock or Retry-After");
        System.out.println("unknown_route negative overflow retry_after=UNAVAILABLE HTTP=4 retries=0");
    }

    private static void require(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }
}
