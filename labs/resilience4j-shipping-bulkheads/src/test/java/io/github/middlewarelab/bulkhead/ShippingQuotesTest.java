package io.github.middlewarelab.bulkhead;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import io.github.resilience4j.bulkhead.Bulkhead;
import io.github.resilience4j.bulkhead.BulkheadFullException;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;

import static java.nio.charset.StandardCharsets.UTF_8;
import static java.util.concurrent.TimeUnit.SECONDS;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShippingQuotesTest {
    @Test
    @Timeout(35)
    void limitsEachCarrierWithinAnApplicationAndReleasesPermitsAfterEveryCall() throws Exception {
        ExecutorService callers = Executors.newSingleThreadExecutor();
        try (CarrierHttp providerA = new CarrierHttp("CNY 18.50", true);
             CarrierHttp providerB = new CarrierHttp("CNY 22.00", false)) {
            var registry = ShippingQuotes.newCarrierRegistry();
            var quotes = new ShippingQuotes(registry);
            var carrierA = new ShippingQuotes.Carrier("carrier-a", providerA.endpoint());
            var carrierB = new ShippingQuotes.Carrier("carrier-b", providerB.endpoint());
            Bulkhead limitA = registry.bulkhead(carrierA.name());
            Bulkhead limitB = registry.bulkhead(carrierB.name());

            var blockedA = callers.submit(() -> quotes.quote(carrierA));
            assertTrue(providerA.firstArrived.await(5, SECONDS), "the first request must reach carrier A");
            assertEquals(0, limitA.getMetrics().getAvailableConcurrentCalls());
            assertEquals(1, limitB.getMetrics().getAvailableConcurrentCalls());
            BulkheadFullException refused = assertThrows(BulkheadFullException.class, () -> quotes.quote(carrierA));
            assertEquals("carrier-a", refused.getBulkheadName());
            assertEquals(1, providerA.requests.get());
            System.out.println("Second local call to carrier A rejected by carrier-a; A received just one HTTP request.");

            assertEquals("CNY 22.00", quotes.quote(carrierB));
            assertEquals(1, providerB.requests.get());
            assertFalse(blockedA.isDone());
            assertEquals(0, limitA.getMetrics().getAvailableConcurrentCalls());
            System.out.println("Carrier B succeeded while the original call to A still held its permit.");

            var otherRegistry = ShippingQuotes.newCarrierRegistry();
            var otherApplication = new ShippingQuotes(otherRegistry);
            assertEquals("CNY 18.50", otherApplication.quote(carrierA));
            assertEquals(2, providerA.requests.get());
            assertFalse(blockedA.isDone());
            assertEquals(0, limitA.getMetrics().getAvailableConcurrentCalls());
            System.out.println("A separate application registry reached carrier A with its own permit.");

            providerA.releaseFirst.countDown();
            assertEquals("CNY 18.50", blockedA.get(6, SECONDS));
            assertEquals(1, limitA.getMetrics().getAvailableConcurrentCalls());
            System.out.println("The original successful request restored carrier A's local permit.");

            providerA.status.set(503);
            IOException unavailable = assertThrows(IOException.class, () -> quotes.quote(carrierA));
            assertEquals("carrier-a returned HTTP 503", unavailable.getMessage());
            assertEquals(3, providerA.requests.get());
            assertEquals(1, limitA.getMetrics().getAvailableConcurrentCalls());

            providerA.status.set(200);
            assertEquals("CNY 18.50", quotes.quote(carrierA));
            assertEquals(4, providerA.requests.get());
            assertEquals(1, limitA.getMetrics().getAvailableConcurrentCalls());
            System.out.println("HTTP 503 also restored the permit; a later HTTP call to A succeeded.");
        } finally {
            callers.shutdownNow();
        }
    }

    private static final class CarrierHttp implements AutoCloseable {
        private final HttpServer server;
        private final ExecutorService executor = Executors.newCachedThreadPool();
        private final String price;
        private final AtomicInteger requests = new AtomicInteger();
        private final AtomicInteger status = new AtomicInteger(200);
        private final CountDownLatch firstArrived = new CountDownLatch(1);
        private final CountDownLatch releaseFirst;

        CarrierHttp(String price, boolean holdFirst) throws IOException {
            this.price = price;
            releaseFirst = new CountDownLatch(holdFirst ? 1 : 0);
            server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
            server.setExecutor(executor);
            server.createContext("/quote/SHIP-1042", this::respond);
            server.start();
        }

        URI endpoint() {
            return URI.create("http://127.0.0.1:" + server.getAddress().getPort() + "/quote/SHIP-1042");
        }

        private void respond(HttpExchange exchange) throws IOException {
            try (exchange) {
                if (requests.incrementAndGet() == 1) {
                    firstArrived.countDown();
                    try {
                        if (!releaseFirst.await(9, SECONDS)) {
                            throw new IOException("first HTTP response was not released");
                        }
                    } catch (InterruptedException interrupted) {
                        Thread.currentThread().interrupt();
                        throw new IOException("HTTP response interrupted", interrupted);
                    }
                }
                int responseCode = status.get();
                byte[] body = (responseCode == 200 ? price : "carrier unavailable").getBytes(UTF_8);
                exchange.sendResponseHeaders(responseCode, body.length);
                exchange.getResponseBody().write(body);
            }
        }

        @Override
        public void close() {
            releaseFirst.countDown();
            server.stop(0);
            executor.shutdownNow();
        }
    }
}
