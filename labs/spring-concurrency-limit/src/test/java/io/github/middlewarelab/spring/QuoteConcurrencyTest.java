package io.github.middlewarelab.spring;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.Test;
import org.springframework.context.annotation.AnnotationConfigApplicationContext;
import org.springframework.context.annotation.Configuration;
import org.springframework.resilience.InvocationRejectedException;
import org.springframework.resilience.annotation.ConcurrencyLimit;
import org.springframework.resilience.annotation.EnableResilientMethods;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;

import static java.nio.charset.StandardCharsets.UTF_8;
import static java.util.concurrent.TimeUnit.SECONDS;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.springframework.resilience.annotation.ConcurrencyLimit.ThrottlePolicy.REJECT;

class QuoteConcurrencyTest {
    @Test
    void rejectExcessQuoteWhileTwoHttpRequestsAreInFlight() throws Exception {
        var arrived = new CountDownLatch(2);
        var release = new CountDownLatch(1);
        var requests = new AtomicInteger();
        var callers = Executors.newFixedThreadPool(2);
        var supplierWorkers = Executors.newFixedThreadPool(3);
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        try {
            server.setExecutor(supplierWorkers);
            server.createContext("/quote/", request -> reply(request, requests, arrived, release));
            server.start();
            var endpoint = URI.create("http://127.0.0.1:" + server.getAddress().getPort() + "/quote/");
            try (var context = new AnnotationConfigApplicationContext()) {
                context.register(ResilienceConfig.class);
                context.registerBean(QuoteService.class, () -> new QuoteService(endpoint));
                context.refresh();
                var quotes = context.getBean(QuoteService.class);
                var first = callers.submit(() -> quotes.quote("order-101"));
                var second = callers.submit(() -> quotes.quote("order-102"));

                assertTrue(arrived.await(5, SECONDS), "supplier should see two genuine HTTP requests");
                assertFalse(first.isDone());
                assertFalse(second.isDone());
                assertThrows(InvocationRejectedException.class, () -> quotes.quote("order-103"));
                assertEquals(2, requests.get(), "rejected invocation must not reach the supplier");

                release.countDown();
                assertEquals("quote:order-101", first.get(5, SECONDS));
                assertEquals("quote:order-102", second.get(5, SECONDS));
                assertEquals("quote:order-104", quotes.quote("order-104"));
                assertEquals(3, requests.get(), "a completed invocation frees a slot");

                System.out.println("Two in-flight supplier HTTP requests, third invocation rejected before HTTP.");
                System.out.println("After release, order-104 succeeded. Supplier request count: 3.");
            }
        } finally {
            release.countDown();
            server.stop(0);
            callers.shutdownNow();
            supplierWorkers.shutdownNow();
        }
    }

    private static void reply(HttpExchange request, AtomicInteger requests,
                              CountDownLatch arrived, CountDownLatch release) throws IOException {
        try (request) {
            requests.incrementAndGet();
            arrived.countDown();
            try {
                if (!release.await(10, SECONDS)) {
                    request.sendResponseHeaders(504, -1);
                    return;
                }
            } catch (InterruptedException interrupted) {
                Thread.currentThread().interrupt();
                return;
            }
            String order = request.getRequestURI().getPath().substring("/quote/".length());
            byte[] body = ("quote:" + order).getBytes(UTF_8);
            request.sendResponseHeaders(200, body.length);
            request.getResponseBody().write(body);
        }
    }

    @Configuration(proxyBeanMethods = false)
    @EnableResilientMethods
    static class ResilienceConfig {
    }

    static class QuoteService {
        private final URI endpoint;
        private final HttpClient client = HttpClient.newBuilder()
                .connectTimeout(Duration.ofSeconds(3))
                .build();

        QuoteService(URI endpoint) {
            this.endpoint = endpoint;
        }

        @ConcurrencyLimit(value = 2, policy = REJECT)
        public String quote(String order) throws IOException, InterruptedException {
            var request = HttpRequest.newBuilder(endpoint.resolve(order))
                    .timeout(Duration.ofSeconds(12))
                    .GET()
                    .build();
            var response = client.send(request, HttpResponse.BodyHandlers.ofString());
            if (response.statusCode() != 200) {
                throw new IOException("Supplier returned HTTP " + response.statusCode());
            }
            return response.body();
        }
    }
}
