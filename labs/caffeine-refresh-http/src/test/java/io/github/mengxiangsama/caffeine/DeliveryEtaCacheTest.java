package io.github.mengxiangsama.caffeine;

import com.github.benmanes.caffeine.cache.LoadingCache;
import com.github.benmanes.caffeine.cache.Ticker;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CompletionException;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicLong;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class DeliveryEtaCacheTest {
    private static final String SKU = "hot-sku";
    private static final int READER_COUNT = 24;

    @Test
    @Timeout(35)
    void servesOldEtaDuringRefreshButStopsAtHardExpiry() throws Exception {
        AtomicLong nanos = new AtomicLong(Duration.ofSeconds(1).toNanos());
        Ticker ticker = nanos::get;
        ExecutorService refresh = Executors.newSingleThreadExecutor();
        try (EtaBackend backend = new EtaBackend()) {
            LoadingCache<String, Integer> cache = DeliveryEtaCache.create(backend.origin(), ticker, refresh);
            assertEquals(48, cache.get(SKU));
            assertEquals(1, backend.calls.get());

            // Six seconds after the first write, an ordinary read starts an asynchronous refresh.
            nanos.addAndGet(Duration.ofSeconds(6).toNanos());
            try (Reply pending = backend.respondWith(200, "72", 1)) {
                assertEquals(48, cache.get(SKU));
                await(pending.started);
                readConcurrently(List.of(cache), READER_COUNT, 48);
                assertEquals(2, backend.calls.get());
                System.out.println("One refresh HTTP call in flight; 24 parallel readers received the old 48h ETA.");
            }
            drain(refresh);
            assertEquals(2, backend.calls.get());
            assertEquals(72, cache.get(SKU));
            System.out.println("The successful refresh installed 72h.");

            nanos.addAndGet(Duration.ofSeconds(6).toNanos());
            try (Reply failing = backend.respondWith(503, "temporarily unavailable", 1)) {
                assertEquals(72, cache.get(SKU));
                await(failing.started);
            }
            drain(refresh);
            assertEquals(3, backend.calls.get());
            assertEquals(1L, cache.stats().loadFailureCount());
            // Read without starting another refresh, after the prior failure has been recorded.
            assertEquals(72, cache.policy().getIfPresentQuietly(SKU));
            System.out.println("HTTP 503 during refresh preserved the last successful value (72h).");

            // Age is 21s since the last successful write, but only 15s since the failed refresh.
            nanos.addAndGet(Duration.ofSeconds(15).toNanos());
            assertNull(cache.policy().getIfPresentQuietly(SKU));
            CompletionException expiredLoad = assertThrows(CompletionException.class, () -> cache.get(SKU));
            IOException upstreamError = assertInstanceOf(IOException.class, expiredLoad.getCause());
            assertEquals("Delivery ETA backend returned HTTP 503", upstreamError.getMessage());
            assertEquals(4, backend.calls.get());
            assertEquals(2L, cache.stats().loadFailureCount());
            System.out.println("Hard expiry forced a fresh HTTP call; 503 reached the caller without a stale ETA.");

            try (Reply recovered = backend.respondWith(200, "96", 0)) {
                assertEquals(96, cache.get(SKU));
                assertEquals(96, cache.get(SKU));
                assertEquals(5, backend.calls.get());
            }
            System.out.println("The next independent request reloaded 96h; another read reused it.");
        } finally {
            refresh.shutdownNow();
        }
    }

    @Test
    @Timeout(35)
    void coalescesRefreshesWithinEachCacheInstance() throws Exception {
        AtomicLong nanos = new AtomicLong(Duration.ofSeconds(1).toNanos());
        Ticker ticker = nanos::get;
        ExecutorService refreshA = Executors.newSingleThreadExecutor();
        ExecutorService refreshB = Executors.newSingleThreadExecutor();
        try (EtaBackend backend = new EtaBackend()) {
            LoadingCache<String, Integer> cacheA = DeliveryEtaCache.create(backend.origin(), ticker, refreshA);
            LoadingCache<String, Integer> cacheB = DeliveryEtaCache.create(backend.origin(), ticker, refreshB);
            assertEquals(48, cacheA.get(SKU));
            assertEquals(48, cacheB.get(SKU));
            assertEquals(2, backend.calls.get());

            nanos.addAndGet(Duration.ofSeconds(6).toNanos());
            try (Reply pending = backend.respondWith(200, "72", 2)) {
                readConcurrently(List.of(cacheA, cacheB), READER_COUNT / 2, 48);
                await(pending.started);
                assertEquals(4, backend.calls.get());
                System.out.println("Two independent caches served 48h to 12 readers each; shared backend saw two in-flight refreshes.");
            }

            drain(refreshA);
            drain(refreshB);
            assertEquals(72, cacheA.get(SKU));
            assertEquals(72, cacheB.get(SKU));
            assertEquals(2L, cacheA.stats().loadSuccessCount());
            assertEquals(2L, cacheB.stats().loadSuccessCount());
            assertEquals(4, backend.calls.get());
            System.out.println("Both caches installed 72h after one successful refresh per instance.");
        } finally {
            refreshA.shutdownNow();
            refreshB.shutdownNow();
        }
    }

    private static void readConcurrently(List<LoadingCache<String, Integer>> caches,
                                         int readersPerCache, int expected) throws Exception {
        int count = caches.size() * readersPerCache;
        ExecutorService readers = Executors.newFixedThreadPool(count);
        CountDownLatch ready = new CountDownLatch(count);
        CountDownLatch start = new CountDownLatch(1);
        try {
            List<Future<Integer>> results = new ArrayList<>();
            for (LoadingCache<String, Integer> cache : caches) {
                for (int i = 0; i < readersPerCache; i++) {
                    results.add(readers.submit(() -> {
                        ready.countDown();
                        await(start);
                        return cache.get(SKU);
                    }));
                }
            }
            await(ready);
            start.countDown();
            for (Future<Integer> result : results) {
                assertEquals(expected, result.get(5, TimeUnit.SECONDS));
            }
        } finally {
            readers.shutdownNow();
        }
    }

    private static void await(CountDownLatch latch) throws InterruptedException {
        assertTrue(latch.await(5, TimeUnit.SECONDS), "Timed out waiting for a lab step");
    }

    private static void drain(ExecutorService executor) throws Exception {
        // The loader and its completion callbacks finish on this single-thread executor first.
        executor.submit(() -> { }).get(5, TimeUnit.SECONDS);
    }

    private static final class EtaBackend implements AutoCloseable {
        private final HttpServer server;
        private final ExecutorService serverExecutor = Executors.newCachedThreadPool();
        private final AtomicReference<Reply> reply = new AtomicReference<>(new Reply(200, "48", 0));
        private final AtomicInteger calls = new AtomicInteger();

        EtaBackend() throws IOException {
            server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
            server.createContext("/delivery-eta/" + SKU, this::handle);
            server.setExecutor(serverExecutor);
            server.start();
        }

        URI origin() {
            return URI.create("http://127.0.0.1:" + server.getAddress().getPort());
        }

        Reply respondWith(int status, String body, int expectedPending) {
            Reply next = new Reply(status, body, expectedPending);
            reply.set(next);
            return next;
        }

        private void handle(HttpExchange exchange) throws IOException {
            try (exchange) {
                Reply current = reply.get();
                calls.incrementAndGet();
                current.started.countDown();
                try {
                    if (!current.release.await(8, TimeUnit.SECONDS)) {
                        throw new IOException("The lab did not release the held response");
                    }
                } catch (InterruptedException interrupted) {
                    Thread.currentThread().interrupt();
                    throw new IOException("HTTP handler interrupted", interrupted);
                }
                exchange.sendResponseHeaders(current.status, current.body.length);
                exchange.getResponseBody().write(current.body);
            }
        }

        @Override
        public void close() {
            server.stop(0);
            serverExecutor.shutdownNow();
        }
    }

    private static final class Reply implements AutoCloseable {
        private final int status;
        private final byte[] body;
        private final CountDownLatch started;
        private final CountDownLatch release;

        Reply(int status, String body, int expectedPending) {
            this.status = status;
            this.body = body.getBytes(StandardCharsets.UTF_8);
            this.started = new CountDownLatch(expectedPending);
            this.release = new CountDownLatch(expectedPending > 0 ? 1 : 0);
        }

        @Override
        public void close() {
            release.countDown();
        }
    }
}
