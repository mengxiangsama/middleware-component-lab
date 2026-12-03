package io.github.middlewarelab.httpclientpool;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import org.apache.hc.client5.http.HttpRoute;
import org.apache.hc.client5.http.classic.methods.HttpGet;
import org.apache.hc.client5.http.config.RequestConfig;
import org.apache.hc.client5.http.impl.classic.CloseableHttpClient;
import org.apache.hc.client5.http.impl.classic.HttpClients;
import org.apache.hc.client5.http.impl.io.PoolingHttpClientConnectionManager;
import org.apache.hc.client5.http.impl.io.PoolingHttpClientConnectionManagerBuilder;
import org.apache.hc.core5.http.HttpHost;
import org.apache.hc.core5.http.io.entity.EntityUtils;
import org.apache.hc.core5.util.Timeout;
import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;

class CarrierRoutePoolTest {
    @Test
    void keepsAnotherCarrierAvailableWhileTheFirstRouteWaitsForAConnection() throws Exception {
        var firstEastArrived = new CountDownLatch(1);
        var releaseEast = new CountDownLatch(1);
        var eastRequests = new AtomicInteger();
        var westRequests = new AtomicInteger();
        InetSocketAddress loopback = new InetSocketAddress("127.0.0.1", 0);
        HttpServer east = HttpServer.create(loopback, 0);
        HttpServer west = HttpServer.create(loopback, 0);
        east.createContext("/quote", exchange -> {
            try (exchange) {
                int request = eastRequests.incrementAndGet();
                firstEastArrived.countDown();
                if (!awaitRelease(releaseEast)) {
                    reply(exchange, 504, "east fixture timed out");
                    return;
                }
                reply(exchange, 200, "east-" + request);
            }
        });
        west.createContext("/quote", exchange -> {
            try (exchange) {
                westRequests.incrementAndGet();
                reply(exchange, 200, "west");
            }
        });
        east.start();
        west.start();

        var requestWorkers = Executors.newFixedThreadPool(2);
        var requestConfig = RequestConfig.custom()
                .setConnectionRequestTimeout(Timeout.ofSeconds(10))
                .setResponseTimeout(Timeout.ofSeconds(10))
                .build();
        try (var pool = PoolingHttpClientConnectionManagerBuilder.create()
                .setMaxConnTotal(2).setMaxConnPerRoute(1).build();
             var client = HttpClients.custom().setConnectionManager(pool)
                     .setDefaultRequestConfig(requestConfig).disableAutomaticRetries().build()) {
            try {
                var eastRoute = new HttpRoute(new HttpHost("http", "127.0.0.1", east.getAddress().getPort()));
                var first = requestWorkers.submit(() -> getQuote(client, east));
                assertTrue(firstEastArrived.await(5, TimeUnit.SECONDS));
                var second = requestWorkers.submit(() -> getQuote(client, east));
                awaitConnectionWait(pool, eastRoute);
                assertEquals(1, eastRequests.get());
                assertFalse(second.isDone());

                assertEquals("west", getQuote(client, west));
                assertEquals(1, westRequests.get());
                assertEquals(1, pool.getStats(eastRoute).getPending());
                assertFalse(first.isDone());
                assertEquals(1, eastRequests.get());

                releaseEast.countDown();
                assertEquals("east-1", first.get(5, TimeUnit.SECONDS));
                assertEquals("east-2", second.get(5, TimeUnit.SECONDS));
                assertEquals(2, eastRequests.get());
                assertEquals(0, pool.getStats(eastRoute).getPending());
                System.out.println("east waited with one leased connection; west returned before east resumed");
            } finally {
                releaseEast.countDown();
            }
        } finally {
            requestWorkers.shutdownNow();
            east.stop(0);
            west.stop(0);
        }
    }

    private static void awaitConnectionWait(PoolingHttpClientConnectionManager pool, HttpRoute route)
            throws InterruptedException {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(4);
        while (System.nanoTime() < deadline) {
            var stats = pool.getStats(route);
            if (stats.getLeased() == 1 && stats.getPending() == 1) {
                return;
            }
            Thread.sleep(10);
        }
        fail("expected one leased and one pending connection, got " + pool.getStats(route));
    }

    private static boolean awaitRelease(CountDownLatch release) throws IOException {
        try {
            return release.await(10, TimeUnit.SECONDS);
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            throw new IOException("carrier fixture interrupted", interrupted);
        }
    }

    private static String getQuote(CloseableHttpClient client, HttpServer server) throws IOException {
        return client.execute(new HttpGet("http://127.0.0.1:" + server.getAddress().getPort() + "/quote"),
                response -> {
                    assertEquals(200, response.getCode());
                    return EntityUtils.toString(response.getEntity());
                });
    }

    private static void reply(HttpExchange exchange, int status, String text) throws IOException {
        byte[] body = text.getBytes(StandardCharsets.UTF_8);
        exchange.sendResponseHeaders(status, body.length);
        exchange.getResponseBody().write(body);
    }
}
