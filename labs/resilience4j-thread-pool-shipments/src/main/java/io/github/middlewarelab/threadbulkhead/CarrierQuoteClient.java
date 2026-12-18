package io.github.middlewarelab.threadbulkhead;

import io.github.resilience4j.bulkhead.BulkheadFullException;
import io.github.resilience4j.bulkhead.ThreadPoolBulkhead;

import java.io.IOException;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.CancellationException;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeoutException;

import static java.nio.charset.StandardCharsets.UTF_8;
import static java.util.concurrent.TimeUnit.NANOSECONDS;

/** Reuse one instance per carrier. The application owns and closes the worker pools. */
public final class CarrierQuoteClient {
    public record Quote(String shipment, long cents) {}

    /** Share the same monotonic deadline across the calls for one checkout. */
    public static final class Deadline {
        private final long endNanos;

        public Deadline(Duration budget) {
            if (budget.isNegative() || budget.isZero()) {
                throw new IllegalArgumentException("A positive lookup budget is required");
            }
            endNanos = System.nanoTime() + budget.toNanos();
        }

        private long remaining() {
            return endNanos - System.nanoTime();
        }
    }

    private final ThreadPoolBulkhead workers;
    private final HttpClient http;
    private final URI endpoint;

    public CarrierQuoteClient(ThreadPoolBulkhead workers, HttpClient http, URI endpoint) {
        if (endpoint.getRawQuery() != null || endpoint.getRawFragment() != null) {
            throw new IllegalArgumentException("Expected a fixed quote endpoint without query or fragment");
        }
        this.workers = workers;
        this.http = http;
        this.endpoint = endpoint;
    }

    /** Start all lookups before waiting. One full pool must not suppress the other offers. */
    public static Map<String, CompletableFuture<Quote>> requestAll(
            Map<String, CarrierQuoteClient> carriers, String shipment, Deadline deadline) {
        var replies = new LinkedHashMap<String, CompletableFuture<Quote>>();
        carriers.forEach((name, client) -> {
            try {
                replies.put(name, client.quote(shipment, deadline));
            } catch (BulkheadFullException full) {
                replies.put(name, CompletableFuture.failedFuture(full));
            }
        });
        return Map.copyOf(replies);
    }

    /** Full queues reject synchronously. Cancel this individual future if the caller leaves. */
    public CompletableFuture<Quote> quote(String shipment, Deadline deadline) {
        if (deadline.remaining() <= 0) {
            return CompletableFuture.failedFuture(new TimeoutException("Expired before admission"));
        }
        var reply = new CompletableFuture<Quote>();
        workers.executeCallable(() -> {
            URI uri = URI.create(endpoint + "?shipment=" + URLEncoder.encode(shipment, UTF_8));
            var request = HttpRequest.newBuilder(uri).GET();
            // Recheck on the worker. The timeout timer might not have fired yet.
            long left = deadline.remaining();
            if (left <= 0) {
                throw new TimeoutException("Expired while queued");
            }
            if (reply.isDone()) {
                throw new CancellationException("Checkout no longer waiting");
            }
            var exchange = http.sendAsync(request.timeout(Duration.ofNanos(left)).build(),
                    HttpResponse.BodyHandlers.ofString(UTF_8));
            HttpResponse<String> response = awaitBody(exchange, deadline);
            if (response.statusCode() != 200) {
                throw new IOException("Quote HTTP " + response.statusCode());
            }
            long cents = Long.parseLong(response.body());
            if (cents < 0) {
                throw new IOException("Negative freight price");
            }
            return new Quote(shipment, cents);
        }).whenComplete((price, error) -> {
            if (error != null) {
                reply.completeExceptionally(error);
            } else if (deadline.remaining() <= 0) {
                reply.completeExceptionally(new TimeoutException("Late quote"));
            } else {
                reply.complete(price);
            }
        });
        return reply.orTimeout(Math.max(0L, deadline.remaining()), NANOSECONDS);
    }

    // Bound the worker's wait for the entire body, including a stall after headers.
    private static HttpResponse<String> awaitBody(CompletableFuture<HttpResponse<String>> exchange,
                                                  Deadline deadline)
            throws InterruptedException, TimeoutException {
        try {
            return exchange.get(Math.max(0L, deadline.remaining()), NANOSECONDS);
        } catch (TimeoutException timeout) {
            exchange.cancel(true); // Best effort. The carrier may have received the GET.
            throw timeout;
        } catch (InterruptedException interrupted) {
            exchange.cancel(true);
            Thread.currentThread().interrupt();
            throw interrupted;
        } catch (ExecutionException failed) {
            throw new CompletionException(failed.getCause());
        }
    }
}
