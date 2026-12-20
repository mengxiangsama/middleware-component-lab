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
import java.util.function.BooleanSupplier;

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

        long remaining() {
            return endNanos - System.nanoTime();
        }
    }

    private final ThreadPoolBulkhead workers;
    private final Transport transport;
    private final URI endpoint;

    @FunctionalInterface
    interface Transport {
        String get(URI uri, Deadline deadline, BooleanSupplier done) throws Exception;

        default boolean reschedule(Throwable failure, Deadline deadline, CompletableFuture<Quote> reply,
                                   Runnable retry) {
            return false;
        }
    }

    public CarrierQuoteClient(ThreadPoolBulkhead workers, HttpClient http, URI endpoint) {
        this(workers, (uri, deadline, done) -> jdkGet(http, uri, deadline, done), endpoint);
    }

    CarrierQuoteClient(ThreadPoolBulkhead workers, Transport transport, URI endpoint) {
        if (endpoint.getRawQuery() != null || endpoint.getRawFragment() != null) {
            throw new IllegalArgumentException("Expected a fixed quote endpoint without query or fragment");
        }
        this.workers = workers;
        this.transport = transport;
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
        submit(shipment, deadline, reply, true);
        return reply.orTimeout(Math.max(0L, deadline.remaining()), NANOSECONDS);
    }

    private void submit(String shipment, Deadline deadline, CompletableFuture<Quote> reply, boolean first) {
        workers.executeCallable(() -> {
            URI uri = URI.create(endpoint + "?shipment=" + URLEncoder.encode(shipment, UTF_8));
            long cents = Long.parseLong(transport.get(uri, deadline, reply::isDone));
            if (cents < 0) {
                throw new IOException("Negative freight price");
            }
            return new Quote(shipment, cents);
        }).whenComplete((price, error) -> {
            if (reply.isDone()) {
                return;
            }
            if (error != null) {
                Throwable cause = error instanceof CompletionException ? error.getCause() : error;
                try {
                    if (first && transport.reschedule(cause, deadline, reply,
                            () -> retry(shipment, deadline, reply))) {
                        return;
                    }
                } catch (RuntimeException rejected) {
                    reply.completeExceptionally(rejected);
                    return;
                }
                reply.completeExceptionally(error);
            } else if (deadline.remaining() <= 0) {
                reply.completeExceptionally(new TimeoutException("Late quote"));
            } else {
                reply.complete(price);
            }
        });
    }

    private void retry(String shipment, Deadline deadline, CompletableFuture<Quote> reply) {
        try {
            submit(shipment, deadline, reply, false);
        } catch (RuntimeException rejected) {
            reply.completeExceptionally(rejected);
        }
    }

    private static String jdkGet(HttpClient http, URI uri, Deadline deadline, BooleanSupplier done)
            throws IOException, InterruptedException, TimeoutException {
        var request = HttpRequest.newBuilder(uri).GET();
        long left = deadline.remaining();
        if (left <= 0) {
            throw new TimeoutException("Expired while queued");
        }
        if (done.getAsBoolean()) {
            throw new CancellationException("Checkout no longer waiting");
        }
        var exchange = http.sendAsync(request.timeout(Duration.ofNanos(left)).build(),
                HttpResponse.BodyHandlers.ofString(UTF_8));
        HttpResponse<String> response = awaitBody(exchange, deadline);
        if (response.statusCode() != 200) {
            throw new IOException("Quote HTTP " + response.statusCode());
        }
        return response.body();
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
