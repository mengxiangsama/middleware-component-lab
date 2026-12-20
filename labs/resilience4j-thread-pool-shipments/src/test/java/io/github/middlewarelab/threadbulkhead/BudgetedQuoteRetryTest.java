package io.github.middlewarelab.threadbulkhead;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import io.github.bucket4j.Bucket;
import io.github.middlewarelab.threadbulkhead.CarrierQuoteClient.Deadline;
import io.github.middlewarelab.threadbulkhead.CarrierQuoteClient.Quote;
import io.github.resilience4j.bulkhead.BulkheadFullException;
import io.github.resilience4j.bulkhead.ThreadPoolBulkhead;
import io.github.resilience4j.bulkhead.ThreadPoolBulkheadConfig;
import org.apache.hc.client5.http.impl.io.PoolingHttpClientConnectionManager;
import org.apache.hc.client5.http.impl.io.PoolingHttpClientConnectionManagerBuilder;
import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.time.Duration;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.TimeoutException;
import java.util.function.BooleanSupplier;

import static java.nio.charset.StandardCharsets.UTF_8;
import static java.util.concurrent.TimeUnit.MILLISECONDS;
import static java.util.concurrent.TimeUnit.SECONDS;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

@org.junit.jupiter.api.Timeout(20)
class BudgetedQuoteRetryTest {
    private static Deadline fresh() {
        return new Deadline(Duration.ofSeconds(12));
    }

    private static Throwable failure(CompletableFuture<?> result) {
        return assertThrows(ExecutionException.class, () -> result.get(5, SECONDS)).getCause();
    }

    private static void await(BooleanSupplier condition) throws InterruptedException {
        long end = System.nanoTime() + SECONDS.toNanos(5);
        while (!condition.getAsBoolean() && end - System.nanoTime() > 0) {
            Thread.sleep(5);
        }
        assertTrue(condition.getAsBoolean(), "expected state was not observed");
    }

    @Test
    void backoffReleasesBothWorkerAndConnectionAndPaysForEachGet() throws Exception {
        try (var shop = new Shop(3)) {
            var first = shop.client.quote("retry", fresh());
            shop.waiting();
            assertEquals(2, shop.account.getAvailableTokens());
            assertEquals(new Quote("next", 1750), shop.client.quote("next", fresh()).get(3, SECONDS));
            assertEquals(new Quote("retry", 1850), first.get(4, SECONDS));
            assertEquals(List.of("retry", "next", "retry"), shop.hits);
            assertTrue(shop.received.get(2) - shop.received.get(0) >= SECONDS.toNanos(1));
            assertEquals(0, shop.account.getAvailableTokens());
            System.out.println("RETRY recovered=1850 next=1750 hits=[retry, next, retry] wait>=1s permits=0");
        }
    }

    @Test
    void anEmptyBucketMayRefillWhileWaitingForTheSupplier() throws Exception {
        try (var shop = new Shop(1, Duration.ofSeconds(1))) {
            var retry = shop.client.quote("retry", fresh());
            shop.waiting();
            assertEquals(0, shop.account.getAvailableTokens());
            assertEquals(new Quote("retry", 1850), retry.get(4, SECONDS));
            assertEquals(List.of("retry", "retry"), shop.hits);
            assertEquals(0, shop.account.getAvailableTokens());
            System.out.println("RETRY refill=1/s during-wait=0 recovered=1850 hits=[retry, retry] permits=0");
        }
    }

    @Test
    void anotherCheckoutCanSpendTheLastPermitDuringBackoff() throws Exception {
        try (var shop = new Shop(2)) {
            var first = shop.client.quote("retry", fresh());
            shop.waiting();
            assertEquals(1750, shop.client.quote("next", fresh()).get(3, SECONDS).cents());
            assertEquals("No local quote permit", failure(first).getMessage());
            assertEquals(List.of("retry", "next"), shop.hits);
            assertEquals(0, shop.account.getAvailableTokens());
            System.out.println("RETRY lost-race hits=[retry, next] permits=0 second-get=denied");
        }
    }

    @Test
    void reserveTheMinimumAttemptTimeAndDoNotGuessRetryAfter() throws Exception {
        try (var shop = new Shop(9)) {
            // 3 seconds would fit, 3 seconds plus the 1.5 second minimum would not.
            var budget = new Deadline(Duration.ofSeconds(4));
            assertEquals("Quote HTTP 503", failure(shop.client.quote("long", budget)).getMessage());
            assertTrue(budget.remaining() > SECONDS.toNanos(1));
            var ids = List.of("long", "missing", "zero", "date", "bad", "huge", "twice", "rate");
            for (String id : ids.subList(1, ids.size())) {
                assertEquals("Quote HTTP " + (id.equals("rate") ? 429 : 503),
                        failure(shop.client.quote(id, fresh())).getMessage());
            }
            assertEquals(ids, shop.hits);
            assertEquals(1, shop.account.getAvailableTokens());
            assertTrue(shop.timer.getQueue().isEmpty());
            System.out.println("RETRY insufficient=skipped unsupported=7 hits=8 permits=1");
        }
    }

    @Test
    void aSecond503IsFinal() throws Exception {
        try (var shop = new Shop(3)) {
            assertEquals("Quote HTTP 503", failure(shop.client.quote("down", fresh())).getMessage());
            assertEquals(List.of("down", "down"), shop.hits);
            assertEquals(1, shop.account.getAvailableTokens());
            assertTrue(shop.timer.getQueue().isEmpty());
            System.out.println("RETRY repeated-503 hits=[down, down] permits=1");
        }
    }

    @Test
    void cancellingBackoffReleasesTheOnlySlot() throws Exception {
        try (var shop = new Shop(4)) {
            var first = shop.client.quote("long", fresh());
            shop.waiting();
            assertEquals("Quote HTTP 503", failure(shop.client.quote("down", fresh())).getMessage());
            assertTrue(first.cancel(false));
            assertTrue(shop.timer.getQueue().isEmpty());
            var again = shop.client.quote("long", fresh());
            shop.waiting();
            assertTrue(again.cancel(false));
            assertTrue(shop.timer.getQueue().isEmpty());
            assertEquals(List.of("long", "down", "long"), shop.hits);
            assertEquals(1, shop.account.getAvailableTokens());
            System.out.println("RETRY backoff-slot=1 overflow=refused cancel=reusable permits=1");
        }
    }

    @Test
    void theOriginalBudgetStillAppliesWhenTheRetryLeavesTheQueue() throws Exception {
        try (var shop = new Shop(4)) {
            var budget = new Deadline(Duration.ofSeconds(4));
            var retry = shop.client.quote("retry", budget);
            shop.waiting();
            var held = shop.client.quote("hold", fresh());
            assertTrue(shop.started.await(2, SECONDS));
            await(() -> shop.workers.getMetrics().getQueueDepth() == 1);
            await(() -> budget.remaining() < MILLISECONDS.toNanos(1300));
            shop.release.countDown();
            assertEquals(1750, held.get(2, SECONDS).cents());
            assertEquals("Insufficient time for a quote attempt",
                    assertInstanceOf(TimeoutException.class, failure(retry)).getMessage());
            assertTrue(budget.remaining() > 0);
            assertEquals(List.of("retry", "hold"), shop.hits);
            assertEquals(2, shop.account.getAvailableTokens());
            System.out.println("RETRY queued=1 time-left<minimum hits=[retry, hold] permits=2");
        }
    }

    @Test
    void fullQueueRejectsTheSecondAttemptInsteadOfHanging() throws Exception {
        try (var shop = new Shop(4)) {
            var retry = shop.client.quote("retry", fresh());
            shop.waiting();
            var held = shop.client.quote("hold", fresh());
            assertTrue(shop.started.await(2, SECONDS));
            var next = shop.client.quote("next", fresh());
            assertInstanceOf(BulkheadFullException.class, failure(retry));
            shop.release.countDown();
            assertEquals(1750, held.get(2, SECONDS).cents());
            assertEquals(1750, next.get(2, SECONDS).cents());
            assertEquals(List.of("retry", "hold", "next"), shop.hits);
            assertEquals(1, shop.account.getAvailableTokens());
            System.out.println("RETRY full-queue=refused hits=[retry, hold, next] permits=1");
        }
    }

    @Test
    void leasingCanUseUpTheReserveBeforeTheCheckoutTimesOut() throws Exception {
        try (var shop = new Shop(3); var other = Shop.pool("other")) {
            var budget = new Deadline(Duration.ofSeconds(4));
            var retry = shop.client.quote("retry", budget);
            shop.waiting();
            var held = shop.gate.carrier(other, shop.uri).quote("hold", fresh());
            assertTrue(shop.started.await(2, SECONDS));
            await(() -> shop.manager.getTotalStats().getPending() == 1);
            await(() -> budget.remaining() < MILLISECONDS.toNanos(1300));
            shop.release.countDown();
            assertEquals(1750, held.get(3, SECONDS).cents());
            assertEquals("Quote no longer eligible after lease", failure(retry).getMessage());
            assertTrue(budget.remaining() > 0);
            assertEquals(List.of("retry", "hold"), shop.hits);
            assertEquals(1, shop.account.getAvailableTokens());
            System.out.println("RETRY lease-wait=1 time-left<minimum hits=[retry, hold] permits=1");
        }
    }

    @Test
    void cancellationWhileWaitingForAConnectionPreventsTheSecondDebitAndGet() throws Exception {
        try (var shop = new Shop(3); var other = Shop.pool("other")) {
            var retry = shop.client.quote("retry", fresh());
            shop.waiting();
            var held = shop.gate.carrier(other, shop.uri).quote("hold", fresh());
            assertTrue(shop.started.await(2, SECONDS));
            await(() -> shop.manager.getTotalStats().getPending() == 1);
            assertEquals(1, shop.account.getAvailableTokens());
            assertTrue(retry.cancel(false));
            shop.release.countDown();
            assertEquals(1750, held.get(3, SECONDS).cents());
            // Same single worker. The cancelled attempt must finish before this one starts.
            assertEquals(1750, shop.client.quote("next", fresh()).get(3, SECONDS).cents());
            assertEquals(List.of("retry", "hold", "next"), shop.hits);
            assertEquals(0, shop.account.getAvailableTokens());
            assertTrue(retry.isCancelled());
            System.out.println("RETRY lease-wait=1 cancelled hits=[retry, hold, next] final-permit=next");
        }
    }

    private static final class Shop implements AutoCloseable {
        final List<String> hits = new CopyOnWriteArrayList<>();
        final List<Long> received = new CopyOnWriteArrayList<>();
        final CountDownLatch started = new CountDownLatch(1);
        final CountDownLatch release = new CountDownLatch(1);
        final ScheduledThreadPoolExecutor timer = new ScheduledThreadPoolExecutor(1);
        final ThreadPoolBulkhead workers = pool("account");
        final PoolingHttpClientConnectionManager manager =
                PoolingHttpClientConnectionManagerBuilder.create().setMaxConnTotal(1).setMaxConnPerRoute(1).build();
        final ApacheQuoteTransport transport = new ApacheQuoteTransport(manager);
        final Bucket account;
        final BudgetedQuoteRetry gate;
        final HttpServer server;
        final URI uri;
        final CarrierQuoteClient client;

        Shop(int capacity) throws IOException {
            this(capacity, Duration.ofHours(1));
        }

        Shop(int capacity, Duration refill) throws IOException {
            timer.setRemoveOnCancelPolicy(true);
            account = Bucket.builder().addLimit(limit ->
                    limit.capacity(capacity).refillGreedy(capacity, refill)).build();
            gate = new BudgetedQuoteRetry(transport, account, timer, 1, Duration.ofMillis(1500));
            server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
            server.createContext("/quote", this::serve);
            server.start();
            uri = URI.create("http://127.0.0.1:" + server.getAddress().getPort() + "/quote");
            client = gate.carrier(workers, uri);
        }

        static ThreadPoolBulkhead pool(String name) {
            return ThreadPoolBulkhead.of(name, ThreadPoolBulkheadConfig.custom()
                    .coreThreadPoolSize(1).maxThreadPoolSize(1).queueCapacity(1).build());
        }

        void waiting() throws InterruptedException {
            await(() -> timer.getQueue().size() == 1);
            assertEquals(0, manager.getTotalStats().getLeased());
            assertEquals(0, manager.getTotalStats().getPending());
        }

        void serve(HttpExchange exchange) throws IOException {
            try (exchange) {
                String id = exchange.getRequestURI().getQuery().substring("shipment=".length());
                boolean first = !hits.contains(id);
                received.add(System.nanoTime());
                hits.add(id);
                if (id.equals("hold")) {
                    started.countDown();
                    if (!release.await(10, SECONDS)) {
                        exchange.sendResponseHeaders(504, -1);
                        return;
                    }
                }
                if (id.equals("next") || id.equals("hold") || (id.equals("retry") && !first)) {
                    byte[] cents = (id.equals("retry") ? "1850" : "1750").getBytes(UTF_8);
                    exchange.sendResponseHeaders(200, cents.length);
                    exchange.getResponseBody().write(cents);
                    return;
                }
                var headers = exchange.getResponseHeaders();
                switch (id) {
                    case "long" -> headers.add("Retry-After", "3");
                    case "missing" -> { }
                    case "date" -> headers.add("Retry-After", "Fri, 31 Dec 2099 23:59:59 GMT");
                    case "bad" -> headers.add("Retry-After", "-1");
                    case "huge" -> headers.add("Retry-After", "999999999999999999999");
                    case "zero" -> headers.add("Retry-After", "0");
                    case "twice" -> {
                        headers.add("Retry-After", "1");
                        headers.add("Retry-After", "1");
                    }
                    default -> headers.add("Retry-After", "1");
                }
                exchange.sendResponseHeaders(id.equals("rate") ? 429 : 503, -1);
            } catch (InterruptedException interrupted) {
                Thread.currentThread().interrupt();
            }
        }

        @Override
        public void close() throws Exception {
            release.countDown();
            timer.shutdownNow();
            try (manager; transport; workers) {
                server.stop(0);
                assertTrue(timer.awaitTermination(3, SECONDS));
                assertEquals(0, manager.getTotalStats().getPending());
                assertEquals(0, manager.getTotalStats().getLeased());
            }
        }
    }
}
