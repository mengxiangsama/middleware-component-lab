package io.github.middlewarelab.threadbulkhead;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import io.github.middlewarelab.threadbulkhead.CarrierQuoteClient.Deadline;
import io.github.middlewarelab.threadbulkhead.CarrierQuoteClient.Quote;
import io.github.resilience4j.bulkhead.BulkheadFullException;
import io.github.resilience4j.bulkhead.ThreadPoolBulkhead;
import io.github.resilience4j.bulkhead.ThreadPoolBulkheadConfig;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.net.http.HttpTimeoutException;
import java.time.Duration;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeoutException;

import static java.nio.charset.StandardCharsets.UTF_8;
import static java.util.concurrent.TimeUnit.MILLISECONDS;
import static java.util.concurrent.TimeUnit.SECONDS;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

@Timeout(25)
class CarrierQuoteClientTest {
    private final HttpClient http = HttpClient.newBuilder()
            .connectTimeout(Duration.ofSeconds(2)).build();

    private static ThreadPoolBulkhead workers(String name) {
        return ThreadPoolBulkhead.of(name, ThreadPoolBulkheadConfig.custom()
                .coreThreadPoolSize(1).maxThreadPoolSize(1).queueCapacity(1).build());
    }

    private static Deadline fresh() {
        return new Deadline(Duration.ofSeconds(12));
    }

    private static Throwable failure(CompletableFuture<?> reply) {
        return assertThrows(ExecutionException.class, () -> reply.get(6, SECONDS)).getCause();
    }

    @Test
    void timingOutOnlyTheFutureStillSendsTheQueuedGet() throws Exception {
        try (var pool = workers("control"); var a = new Carrier(1850)) {
            var done = finishedTwice(pool);
            var first = pool.executeCallable(() -> direct(a, "S101")).toCompletableFuture();
            a.awaitFirst();
            var queued = pool.executeCallable(() -> direct(a, "S102")).toCompletableFuture();
            assertInstanceOf(TimeoutException.class, failure(queued.orTimeout(150, MILLISECONDS)));
            assertEquals(List.of("S101"), a.hits);
            assertEquals(1, pool.getMetrics().getQueueDepth());
            a.release.countDown();
            assertEquals(200, first.get(5, SECONDS));
            assertTrue(done.await(5, SECONDS));
            assertEquals(List.of("S101", "S102"), a.hits);
            System.out.println("CONTROL expired=S102 received=" + a.hits);
        }
    }

    private int direct(Carrier carrier, String shipment) throws Exception {
        var uri = URI.create(carrier.endpoint() + "?shipment=" + shipment);
        var request = HttpRequest.newBuilder(uri).timeout(Duration.ofSeconds(12)).build();
        return http.send(request, HttpResponse.BodyHandlers.discarding()).statusCode();
    }

    @Test
    void skipsExpiredWorkWhileTheOtherCarrierRespondsThenRecovers() throws Exception {
        try (var poolA = workers("carrier-a"); var poolB = workers("carrier-b");
             var a = new Carrier(1850); var b = new Carrier(2200)) {
            var done = finishedTwice(poolA);
            var slow = new CarrierQuoteClient(poolA, http, a.endpoint());
            var fast = new CarrierQuoteClient(poolB, http, b.endpoint());
            var first = slow.quote("S101", fresh());
            a.awaitFirst();

            var checkout = new Deadline(Duration.ofSeconds(2));
            var carriers = new LinkedHashMap<String, CarrierQuoteClient>();
            carriers.put("A", slow);
            carriers.put("B", fast);
            var replies = CarrierQuoteClient.requestAll(carriers, "S102", checkout);
            var waiting = replies.get("A");
            var available = replies.get("B");
            assertThrows(BulkheadFullException.class, () -> slow.quote("S103", fresh()));
            assertEquals(new Quote("S102", 2200), available.get(4, SECONDS));
            assertInstanceOf(TimeoutException.class, failure(waiting));
            assertEquals(1, poolA.getMetrics().getQueueDepth());
            assertInstanceOf(TimeoutException.class, failure(slow.quote("stale", checkout)));
            assertEquals(List.of("S101"), a.hits);

            a.release.countDown();
            assertEquals(new Quote("S101", 1850), first.get(5, SECONDS));
            assertTrue(done.await(5, SECONDS)); // The expired worker has actually run.
            assertEquals(0, poolA.getMetrics().getQueueDepth());
            assertEquals(new Quote("S104", 1850), slow.quote("S104", fresh()).get(5, SECONDS));
            assertEquals(List.of("S101", "S104"), a.hits);
            assertEquals(List.of("S102"), b.hits);
            System.out.println("QUOTE expired=S102 rejected=S103 A=" + a.hits + " B=" + b.hits
                    + " availableCents=2200 queue=0");
        }
    }

    @Test
    void aQueuedQuoteStillWithinBudgetReachesTheCarrierExactlyOnce() throws Exception {
        try (var pool = workers("within-budget"); var a = new Carrier(1850)) {
            var client = new CarrierQuoteClient(pool, http, a.endpoint());
            var first = client.quote("S101", fresh());
            a.awaitFirst();
            var queued = client.quote("S102", fresh());
            assertEquals(1, pool.getMetrics().getQueueDepth());
            assertEquals(List.of("S101"), a.hits);
            a.release.countDown();
            assertEquals(new Quote("S101", 1850), first.get(5, SECONDS));
            assertEquals(new Quote("S102", 1850), queued.get(5, SECONDS));
            assertEquals(List.of("S101", "S102"), a.hits);
            System.out.println("QUOTE withinBudget=S102 received=" + a.hits);
        }
    }

    @Test
    void rejectionByTheFirstCarrierDoesNotStopTheSecondSubmission() throws Exception {
        try (var poolA = workers("full"); var poolB = workers("free");
             var a = new Carrier(1850); var b = new Carrier(2200)) {
            var slow = new CarrierQuoteClient(poolA, http, a.endpoint());
            var first = slow.quote("S101", fresh());
            a.awaitFirst();
            var queued = slow.quote("S102", fresh());
            var carriers = new LinkedHashMap<String, CarrierQuoteClient>();
            carriers.put("A", slow);
            carriers.put("B", new CarrierQuoteClient(poolB, http, b.endpoint()));

            var replies = CarrierQuoteClient.requestAll(carriers, "S103", fresh());
            assertInstanceOf(BulkheadFullException.class, failure(replies.get("A")));
            assertEquals(new Quote("S103", 2200), replies.get("B").get(5, SECONDS));
            assertEquals(List.of("S103"), b.hits);
            a.release.countDown();
            first.get(5, SECONDS);
            queued.get(5, SECONDS);
            assertEquals(List.of("S101", "S102"), a.hits);
            System.out.println("QUOTE full=A available=B A=" + a.hits + " B=" + b.hits);
        }
    }

    @Test
    void cancellationSkipsQueuedWorkButCannotUnsendAnAcceptedGet() throws Exception {
        try (var pool = workers("cancel"); var a = new Carrier(1850)) {
            var done = finishedTwice(pool);
            var client = new CarrierQuoteClient(pool, http, a.endpoint());
            var running = client.quote("S101", fresh());
            a.awaitFirst();
            var queued = client.quote("S102", fresh());
            assertTrue(queued.cancel(false));
            assertTrue(running.cancel(false));
            assertEquals(1, pool.getMetrics().getQueueDepth());
            a.release.countDown();
            assertTrue(done.await(5, SECONDS));
            assertTrue(running.isCancelled());
            assertTrue(queued.isCancelled());
            assertEquals(List.of("S101"), a.hits);
            System.out.println("QUOTE cancelled=[S101, S102] received=" + a.hits);
        }
    }

    @Test
    void anInFlightTimeoutAndA503DoNotTriggerBlindRetriesOrBlockTheNextQuote() throws Exception {
        try (var pool = workers("recovery"); var a = new Carrier(1850)) {
            var client = new CarrierQuoteClient(pool, http, a.endpoint());
            var running = client.quote("S101", new Deadline(Duration.ofSeconds(2)));
            a.awaitFirst();
            Throwable error = failure(running);
            assertTrue(error instanceof TimeoutException || error instanceof HttpTimeoutException,
                    () -> "Unexpected failure: " + error);
            a.release.countDown();
            var unavailable = failure(client.quote("S503", fresh()));
            assertInstanceOf(IOException.class, unavailable);
            assertEquals("Quote HTTP 503", unavailable.getMessage());
            assertEquals(new Quote("S104", 1850), client.quote("S104", fresh()).get(5, SECONDS));
            assertEquals(List.of("S101", "S503", "S104"), a.hits);
            assertTrue(running.isCompletedExceptionally());
            System.out.println("QUOTE timeout=S101 unavailable=S503 recovered=S104 received=" + a.hits);
        }
    }

    @Test
    void releasesTheWorkerWhenTheCarrierStallsAfterSendingHeaders() throws Exception {
        try (var pool = workers("partial-body"); var a = new Carrier(1850)) {
            var client = new CarrierQuoteClient(pool, http, a.endpoint());
            var stalled = client.quote("partial", new Deadline(Duration.ofSeconds(2)));
            assertTrue(a.bodyStarted.await(5, SECONDS));
            Throwable error = failure(stalled);
            assertTrue(error instanceof TimeoutException || error instanceof HttpTimeoutException);

            // The first handler has sent just one byte. Do not unblock it to make the test pass.
            var next = client.quote("S104", fresh());
            assertEquals(new Quote("S104", 1850), next.get(5, SECONDS));
            assertEquals(1, a.release.getCount());
            assertEquals(List.of("partial", "S104"), a.hits);
            a.release.countDown();
            assertTrue(stalled.isCompletedExceptionally());
            System.out.println("QUOTE partialBody=timeout recoveredBeforeRelease=S104 received=" + a.hits);
        }
    }

    private static CountDownLatch finishedTwice(ThreadPoolBulkhead pool) {
        var done = new CountDownLatch(2);
        pool.getEventPublisher().onCallFinished(event -> done.countDown());
        return done;
    }

    private static final class Carrier implements AutoCloseable {
        private final HttpServer server;
        private final ExecutorService handlers = Executors.newFixedThreadPool(2);
        private final List<String> hits = new CopyOnWriteArrayList<>();
        private final CountDownLatch bodyStarted = new CountDownLatch(1);
        private final CountDownLatch arrived = new CountDownLatch(1);
        private final CountDownLatch release = new CountDownLatch(1);

        Carrier(int cents) throws IOException {
            server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
            server.setExecutor(handlers);
            server.createContext("/quote", exchange -> respond(exchange, cents));
            server.start();
        }

        URI endpoint() {
            return URI.create("http://127.0.0.1:" + server.getAddress().getPort() + "/quote");
        }

        private void respond(HttpExchange exchange, int cents) throws IOException {
            try (exchange) {
                String id = exchange.getRequestURI().getQuery().substring("shipment=".length());
                hits.add(id);
                if ("S101".equals(id)) {
                    arrived.countDown();
                    if (!release.await(15, SECONDS)) {
                        exchange.sendResponseHeaders(504, -1);
                        return;
                    }
                }
                byte[] bytes = Integer.toString(cents).getBytes(UTF_8);
                exchange.sendResponseHeaders("S503".equals(id) ? 503 : 200, bytes.length);
                if ("partial".equals(id)) {
                    var stream = exchange.getResponseBody();
                    stream.write(bytes, 0, 1);
                    stream.flush();
                    bodyStarted.countDown();
                    if (release.await(15, SECONDS)) {
                        stream.write(bytes, 1, bytes.length - 1);
                    }
                } else {
                    exchange.getResponseBody().write(bytes);
                }
            } catch (InterruptedException interrupted) {
                Thread.currentThread().interrupt();
            }
        }

        void awaitFirst() throws InterruptedException {
            assertTrue(arrived.await(5, SECONDS));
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
