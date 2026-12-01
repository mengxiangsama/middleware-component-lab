package io.github.middlewarelab.quota;

import io.github.bucket4j.TimeMeter;
import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.ArrayList;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShopQuotaServerTest {
    private static final Duration HTTP_TIMEOUT = Duration.ofSeconds(5);
    private final HttpClient client = HttpClient.newBuilder()
            .connectTimeout(HTTP_TIMEOUT)
            .build();

    @Test
    void admitsBurstsPerShopAndRefillsIncrementally() throws Exception {
        var clock = new ManualTimeMeter();
        try (var server = ShopQuotaServer.start(clock)) {
            var shopA = server.baseUri().resolve("/shops/shop-a/quotes");
            var shopB = server.baseUri().resolve("/shops/shop-b/quotes");
            assertAccepted(get(shopA));
            assertAccepted(get(shopA));
            assertAccepted(get(shopA));
            assertRejected(get(shopA), "2");
            assertAccepted(get(shopB));

            clock.advance(Duration.ofMillis(1_999));
            assertRejected(get(shopA), "1");

            clock.advance(Duration.ofMillis(1));
            assertAccepted(get(shopA));
            assertRejected(get(shopA), "2");
        }
    }

    @Test
    void concurrentRequestsShareOneShopBudget() throws Exception {
        try (var server = ShopQuotaServer.start(new ManualTimeMeter())) {
            var request = newGetRequest(server.baseUri().resolve("/shops/shop-a/quotes"));
            var requests = new ArrayList<CompletableFuture<HttpResponse<String>>>();
            for (int index = 0; index < 8; index++) {
                requests.add(client.sendAsync(request, HttpResponse.BodyHandlers.ofString()));
            }

            CompletableFuture.allOf(requests.toArray(CompletableFuture[]::new))
                    .get(HTTP_TIMEOUT.toMillis(), TimeUnit.MILLISECONDS);

            int accepted = 0;
            for (var future : requests) {
                var response = future.join();
                if (response.statusCode() == 200) {
                    assertAccepted(response);
                    accepted++;
                } else {
                    assertRejected(response, "2");
                }
            }
            assertEquals(3, accepted);
        }
    }

    @Test
    void rejectsUnknownShopRoute() throws Exception {
        try (var server = ShopQuotaServer.start(new ManualTimeMeter())) {
            var response = get(server.baseUri().resolve("/shops/missing/quotes"));
            assertEquals(404, response.statusCode());
            assertTrue(response.headers().firstValue("Retry-After").isEmpty());
        }
    }

    private HttpResponse<String> get(URI uri) throws IOException, InterruptedException {
        return client.send(newGetRequest(uri), HttpResponse.BodyHandlers.ofString());
    }

    private static HttpRequest newGetRequest(URI uri) {
        return HttpRequest.newBuilder(uri).timeout(HTTP_TIMEOUT).GET().build();
    }

    private static void assertAccepted(HttpResponse<String> response) {
        assertEquals(200, response.statusCode());
        assertEquals("quote accepted", response.body());
        assertTrue(response.headers().firstValue("Retry-After").isEmpty());
    }

    private static void assertRejected(HttpResponse<String> response, String seconds) {
        assertEquals(429, response.statusCode());
        assertEquals("quota exhausted", response.body());
        assertEquals(seconds, response.headers().firstValue("Retry-After").orElseThrow());
    }

    private static final class ManualTimeMeter implements TimeMeter {
        private final AtomicLong elapsedNanos = new AtomicLong();

        void advance(Duration duration) {
            elapsedNanos.addAndGet(duration.toNanos());
        }

        @Override
        public long currentTimeNanos() {
            return elapsedNanos.get();
        }

        @Override
        public boolean isWallClockBased() {
            return false;
        }
    }
}
