import io.github.resilience4j.bulkhead.Bulkhead;
import io.github.resilience4j.bulkhead.BulkheadConfig;
import io.github.resilience4j.bulkhead.BulkheadFullException;
import io.github.resilience4j.circuitbreaker.CallNotPermittedException;
import io.github.resilience4j.circuitbreaker.CircuitBreaker;
import io.github.resilience4j.circuitbreaker.CircuitBreakerConfig;
import io.github.resilience4j.retry.Retry;
import io.github.resilience4j.retry.RetryConfig;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Clock;
import java.time.Duration;
import java.util.concurrent.CancellationException;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.function.Supplier;

/** Reuse one instance per trusted inventory endpoint. This example only issues read-only GETs. */
public final class InventoryReader {
    public enum Status { QUANTITY, NOT_FOUND, BUSY, CIRCUIT_OPEN, UNAVAILABLE }

    public record Result(Status status, Integer quantity) {
        public Result {
            if (status == null || (status == Status.QUANTITY) != (quantity != null)
                    || (quantity != null && quantity < 0)) {
                throw new IllegalArgumentException("Only a successful stock read has a quantity");
            }
        }
    }

    private static final class MissingSku extends RuntimeException {}
    private static final class Retryable503 extends RuntimeException {}
    private static final class Unavailable extends RuntimeException {}

    private static final Duration TIMEOUT = Duration.ofSeconds(2);
    private final HttpClient client = HttpClient.newBuilder().connectTimeout(TIMEOUT).build();
    private final URI base;
    private final Duration readBudget;
    final Bulkhead bulkhead;
    final CircuitBreaker breaker;
    final Retry retry;

    public InventoryReader(URI base, int concurrency) {
        this(base, concurrency, Clock.systemUTC());
    }

    /** For a read route where the proxy alone is allowed to retry on another origin. */
    public static InventoryReader viaFailoverProxy(URI base, int concurrency) {
        return new InventoryReader(base, concurrency, Clock.systemUTC(), 1, null);
    }

    /** One proxy request with a shared deadline through consumption of its short response body. */
    public static InventoryReader viaFailoverProxy(URI base, int concurrency, Duration readBudget) {
        if (readBudget == null || readBudget.isZero() || readBudget.isNegative()
                || readBudget.compareTo(TIMEOUT) > 0) {
            throw new IllegalArgumentException("Read budget must be positive and at most two seconds");
        }
        return new InventoryReader(base, concurrency, Clock.systemUTC(), 1, readBudget);
    }

    InventoryReader(URI base, int concurrency, Clock clock) {
        this(base, concurrency, clock, 3, null);
    }

    private InventoryReader(URI base, int concurrency, Clock clock, int maxAttempts, Duration readBudget) {
        if (base.getHost() == null || base.getRawUserInfo() != null
                || !("http".equals(base.getScheme()) || "https".equals(base.getScheme()))
                || base.getRawQuery() != null || base.getRawFragment() != null
                || !base.getRawPath().endsWith("/") || concurrency < 1) {
            throw new IllegalArgumentException("Expected a trusted HTTP(S) base ending in / and a positive limit");
        }
        this.base = base;
        this.readBudget = readBudget;
        bulkhead = Bulkhead.of("inventory", BulkheadConfig.custom()
                .maxConcurrentCalls(concurrency).maxWaitDuration(Duration.ZERO).build());
        breaker = CircuitBreaker.of("inventory", CircuitBreakerConfig.custom()
                .slidingWindowSize(2).minimumNumberOfCalls(2).failureRateThreshold(100)
                .waitDurationInOpenState(Duration.ofSeconds(5))
                .permittedNumberOfCallsInHalfOpenState(2)
                .ignoreExceptions(MissingSku.class, CancellationException.class)
                .clock(clock).build());
        retry = Retry.of("inventory", RetryConfig.custom()
                .maxAttempts(maxAttempts).waitDuration(Duration.ofMillis(10))
                .retryExceptions(Retryable503.class).build());
    }

    public Result read(String sku) {
        if (!sku.matches("[A-Za-z0-9_-]{1,64}")) throw new IllegalArgumentException("Invalid SKU");
        HttpRequest request = HttpRequest.newBuilder(base.resolve(sku)).timeout(TIMEOUT).GET().build();
        long deadline = readBudget == null ? 0 : System.nanoTime() + readBudget.toNanos();
        Supplier<Integer> measured = CircuitBreaker.decorateSupplier(breaker, () -> fetch(request, deadline));
        Supplier<Integer> admitted = Bulkhead.decorateSupplier(bulkhead, measured);
        try {
            return new Result(Status.QUANTITY, Retry.decorateSupplier(retry, admitted).get());
        } catch (MissingSku missing) {
            return new Result(Status.NOT_FOUND, null);
        } catch (BulkheadFullException full) {
            return new Result(Status.BUSY, null);
        } catch (CallNotPermittedException open) {
            return new Result(Status.CIRCUIT_OPEN, null);
        } catch (Retryable503 | Unavailable error) {
            return new Result(Status.UNAVAILABLE, null);
        }
    }

    private HttpResponse<String> sendWithinBudget(HttpRequest request, long deadline)
            throws IOException, InterruptedException {
        var handler = HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8);
        if (readBudget == null) return client.send(request, handler);
        if (deadline - System.nanoTime() <= 0) throw new Unavailable();
        var pending = client.sendAsync(request, handler);
        try {
            var response = pending.get(Math.max(0, deadline - System.nanoTime()), TimeUnit.NANOSECONDS);
            if (deadline - System.nanoTime() <= 0) throw new TimeoutException();
            return response;
        } catch (TimeoutException expired) {
            pending.cancel(true);
            throw new Unavailable();
        } catch (InterruptedException interrupted) {
            pending.cancel(true);
            throw interrupted;
        } catch (ExecutionException failed) {
            throw new IOException("Inventory response failed", failed.getCause());
        }
    }

    private int fetch(HttpRequest request, long deadline) {
        HttpResponse<String> response;
        try {
            response = sendWithinBudget(request, deadline);
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            throw new CancellationException("Stock lookup interrupted");
        } catch (IOException error) {
            throw new Unavailable();
        }
        int code = response.statusCode();
        String body = response.body();
        if (code == 404 && "SKU_NOT_FOUND".equals(body)) throw new MissingSku();
        // Never turn a server-directed delay into our short, fixed retry interval.
        if (code == 503 && response.headers().firstValue("Retry-After").isEmpty()) {
            throw new Retryable503();
        }
        if (code != 200 || !body.matches("0|[1-9][0-9]{0,9}")) throw new Unavailable();
        try {
            return Integer.parseInt(body);
        } catch (NumberFormatException overflow) {
            throw new Unavailable();
        }
    }
}
