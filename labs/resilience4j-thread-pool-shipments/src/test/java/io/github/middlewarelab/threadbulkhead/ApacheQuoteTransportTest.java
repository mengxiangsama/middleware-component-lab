package io.github.middlewarelab.threadbulkhead;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import io.github.middlewarelab.threadbulkhead.CarrierQuoteClient.Deadline;
import io.github.middlewarelab.threadbulkhead.CarrierQuoteClient.Quote;
import io.github.resilience4j.bulkhead.ThreadPoolBulkhead;
import io.github.resilience4j.bulkhead.ThreadPoolBulkheadConfig;
import org.apache.hc.client5.http.HttpRoute;
import org.apache.hc.client5.http.classic.methods.HttpGet;
import org.apache.hc.client5.http.config.RequestConfig;
import org.apache.hc.client5.http.impl.classic.HttpClients;
import org.apache.hc.client5.http.impl.io.PoolingHttpClientConnectionManager;
import org.apache.hc.client5.http.impl.io.PoolingHttpClientConnectionManagerBuilder;
import org.apache.hc.core5.http.HttpHost;
import org.apache.hc.core5.util.Timeout;
import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.time.Duration;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.BooleanSupplier;

import static java.nio.charset.StandardCharsets.UTF_8;
import static java.util.concurrent.TimeUnit.MILLISECONDS;
import static java.util.concurrent.TimeUnit.SECONDS;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

@org.junit.jupiter.api.Timeout(25)
class ApacheQuoteTransportTest {
    private static final byte[] SLOW_BODY = "000000000000000000001850".getBytes(UTF_8);

    private static ThreadPoolBulkhead workers(String name, int count) {
        return ThreadPoolBulkhead.of(name, ThreadPoolBulkheadConfig.custom()
                .coreThreadPoolSize(count).maxThreadPoolSize(count).queueCapacity(1).build());
    }

    private static PoolingHttpClientConnectionManager connections() {
        return PoolingHttpClientConnectionManagerBuilder.create()
                .setMaxConnTotal(2).setMaxConnPerRoute(1).build();
    }

    private static Deadline fresh() {
        return new Deadline(Duration.ofSeconds(12));
    }

    private static Throwable failure(CompletableFuture<?> reply) {
        return assertThrows(ExecutionException.class, () -> reply.get(6, SECONDS)).getCause();
    }

    private static void await(BooleanSupplier condition) throws InterruptedException {
        long until = System.nanoTime() + SECONDS.toNanos(4);
        while (!condition.getAsBoolean() && until - System.nanoTime() > 0) {
            Thread.sleep(10);
        }
        assertTrue(condition.getAsBoolean(), "Expected connection pool state not observed");
    }

    @Test
    void aSingleSubmissionCanRetryAfterThePageHasStoppedWaiting() throws Exception {
        // Deliberately keep the default retry strategy and only time out the caller.
        var config = RequestConfig.custom().setResponseTimeout(Timeout.ofSeconds(5)).build();
        try (var http = HttpClients.custom().setDefaultRequestConfig(config).build();
             var pool = workers("default", 1); var carrier = new Carrier(1850)) {
            carrier.failFirst = true;
            var background = pool.executeCallable(() -> http.execute(
                    new HttpGet(carrier.uri() + "?shipment=retry"), response -> response.getCode()))
                    .toCompletableFuture();
            assertTrue(carrier.first.await(4, SECONDS));
            var page = background.copy().orTimeout(200, MILLISECONDS);
            carrier.release.countDown();
            assertInstanceOf(TimeoutException.class, failure(page));
            assertEquals(List.of("retry"), carrier.hits);
            assertEquals(200, background.get(5, SECONDS));
            assertEquals(List.of("retry", "retry"), carrier.hits);
            assertTrue(page.isCompletedExceptionally());
            System.out.println("CONTROL page=timeout A=[retry, retry] status=503,200 submissions=1");
        }
    }

    @Test
    void anUnavailableOfferIsNotReplayedOrReplacedWithFreeShipping() throws Exception {
        try (var manager = connections(); var transport = new ApacheQuoteTransport(manager);
             var poolA = workers("A", 1); var poolB = workers("B", 1);
             var a = new Carrier(1850); var b = new Carrier(2200)) {
            a.failFirst = true;
            a.release.countDown();
            var east = transport.carrier(poolA, a.uri());
            var west = transport.carrier(poolB, b.uri());
            var replies = CarrierQuoteClient.requestAll(Map.of("A", east, "B", west), "retry", fresh());
            var error = assertInstanceOf(IOException.class, failure(replies.get("A")));
            assertEquals("Quote HTTP 503", error.getMessage());
            assertEquals(new Quote("retry", 2200), replies.get("B").get(4, SECONDS));
            assertEquals("Quote HTTP 302", failure(east.quote("redirect", fresh())).getMessage());
            assertEquals(new Quote("next", 1850), east.quote("next", fresh()).get(4, SECONDS));
            assertEquals(List.of("retry", "redirect", "next"), a.hits);
            assertEquals(List.of("retry"), b.hits);
            idle(manager);
            System.out.println("APACHE 503=unavailable hits=1 B=2200 redirect=not-followed next=1850");
        }
    }

    @Test
    void queuedAndLeasingCallsExpireWithoutReachingTheBusyRoute() throws Exception {
        try (var manager = connections(); var transport = new ApacheQuoteTransport(manager);
             var poolA = workers("east", 2); var poolB = workers("west", 1);
             var a = new Carrier(1850); var b = new Carrier(2200)) {
            var finished = new CountDownLatch(2);
            poolA.getEventPublisher().onCallFinished(event -> finished.countDown());
            var east = transport.carrier(poolA, a.uri());
            var west = transport.carrier(poolB, b.uri());
            var held = east.quote("hold", fresh());
            assertTrue(a.first.await(4, SECONDS));
            var route = a.route();
            var firstBudget = new Deadline(Duration.ofMillis(1400));
            var ahead = east.quote("ahead", firstBudget);
            await(() -> manager.getStats(route).getPending() == 1);
            var checkout = new Deadline(Duration.ofSeconds(3));
            var replies = CarrierQuoteClient.requestAll(Map.of("A", east, "B", west), "queued", checkout);
            assertEquals(1, poolA.getMetrics().getQueueDepth());
            assertEquals(new Quote("queued", 2200), replies.get("B").get(4, SECONDS));
            assertEquals(1, manager.getStats(route).getLeased());
            assertFalse(ahead.isDone());
            failure(ahead);
            assertTrue(firstBudget.remaining() <= 0);
            // The queued request now waits on a lease, not on the executor.
            await(() -> poolA.getMetrics().getQueueDepth() == 0 && manager.getStats(route).getPending() == 1);
            assertFalse(replies.get("A").isDone());
            failure(replies.get("A"));
            assertTrue(checkout.remaining() <= 0);
            assertTrue(finished.await(1, SECONDS));
            assertEquals(0, manager.getStats(route).getPending());
            assertEquals(1, manager.getStats(route).getLeased());
            assertFalse(held.isDone());
            assertEquals(List.of("hold"), a.hits);
            a.release.countDown();
            assertEquals(new Quote("hold", 1850), held.get(4, SECONDS));
            assertEquals(new Quote("next", 1850), east.quote("next", fresh()).get(4, SECONDS));
            assertEquals(List.of("hold", "next"), a.hits);
            assertEquals(List.of("queued"), b.hits);
            idle(manager);
            System.out.println("APACHE queued=1 leaseWait=1 expired=[ahead, queued] A=[hold, next] B=2200 idle=true");
        }
    }

    @Test
    void aTricklingBodyDoesNotKeepTheOnlyWorkerAndLease() throws Exception {
        try (var manager = connections(); var transport = new ApacheQuoteTransport(manager);
             var pool = workers("trickle", 1); var a = new Carrier(1850)) {
            var east = transport.carrier(pool, a.uri());
            var budget = new Deadline(Duration.ofMillis(1600));
            var slow = east.quote("trickle", budget);
            assertTrue(a.first.await(4, SECONDS));
            assertEquals(1, manager.getStats(a.route()).getLeased());
            failure(slow);
            assertTrue(budget.remaining() <= 0);
            assertTrue(a.chunks.get() >= 3);
            assertEquals(new Quote("next", 1850), east.quote("next", fresh()).get(2, SECONDS));
            assertTrue(a.chunks.get() < SLOW_BODY.length);
            assertEquals(List.of("trickle", "next"), a.hits);
            idle(manager);
            System.out.println("APACHE trickle=timeout partial=true next=1850 leased=0 pending=0");
        }
    }

    private static void idle(PoolingHttpClientConnectionManager manager) {
        assertEquals(0, manager.getTotalStats().getLeased());
        assertEquals(0, manager.getTotalStats().getPending());
    }

    private static final class Carrier implements AutoCloseable {
        private final HttpServer server;
        private final ExecutorService handlers = Executors.newFixedThreadPool(2);
        private final CountDownLatch first = new CountDownLatch(1);
        private final CountDownLatch release = new CountDownLatch(1);
        private final List<String> hits = new CopyOnWriteArrayList<>();
        private final AtomicInteger chunks = new AtomicInteger();
        private volatile boolean failFirst;

        Carrier(int cents) throws IOException {
            server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
            server.setExecutor(handlers);
            server.createContext("/quote", exchange -> serve(exchange, cents));
            server.start();
        }

        URI uri() {
            return URI.create("http://127.0.0.1:" + server.getAddress().getPort() + "/quote");
        }

        HttpRoute route() {
            return new HttpRoute(new HttpHost("http", "127.0.0.1", uri().getPort()));
        }

        private void serve(HttpExchange exchange, int cents) throws IOException {
            try (exchange) {
                String id = exchange.getRequestURI().getQuery().substring("shipment=".length());
                hits.add(id);
                boolean retry = failFirst && id.equals("retry") && hits.size() == 1;
                if (id.equals("hold") || retry) {
                    first.countDown();
                    if (!release.await(15, SECONDS)) {
                        exchange.sendResponseHeaders(504, -1);
                        return;
                    }
                }
                if (id.equals("redirect")) {
                    exchange.getResponseHeaders().set("Location", "/quote?shipment=extra");
                    exchange.sendResponseHeaders(302, -1);
                    return;
                }
                if (id.equals("trickle")) {
                    exchange.sendResponseHeaders(200, SLOW_BODY.length);
                    for (byte value : SLOW_BODY) {
                        exchange.getResponseBody().write(value);
                        exchange.getResponseBody().flush();
                        chunks.incrementAndGet();
                        first.countDown();
                        Thread.sleep(250);
                    }
                    return;
                }
                byte[] bytes = Integer.toString(cents).getBytes(UTF_8);
                exchange.sendResponseHeaders(retry ? 503 : 200, bytes.length);
                exchange.getResponseBody().write(bytes);
            } catch (InterruptedException interrupted) {
                Thread.currentThread().interrupt();
            }
        }

        @Override
        public void close() throws InterruptedException {
            release.countDown();
            server.stop(0);
            handlers.shutdownNow();
            assertTrue(handlers.awaitTermination(5, SECONDS));
        }
    }
}
