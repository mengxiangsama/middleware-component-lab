import com.github.benmanes.caffeine.cache.AsyncCache;
import com.github.benmanes.caffeine.cache.Caffeine;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.*;
import java.time.Duration;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;
import static java.util.concurrent.TimeUnit.*;

class HttpQuote {
    record Key(String sku, int revision) {}
    final AsyncCache<Key, Integer> prices = Caffeine.newBuilder().maximumSize(100)
            .expireAfterWrite(Duration.ofMinutes(1)).buildAsync();
    final HttpClient client;
    final URI endpoint;

    HttpQuote(HttpClient client, URI endpoint) {
        this.client = client;
        this.endpoint = endpoint;
    }

    CompletableFuture<Integer> load(Key key, long millis) {
        return prices.get(key, (item, executor) -> {
            var uri = endpoint.resolve("/" + item.sku() + "/" + item.revision());
            var request = HttpRequest.newBuilder(uri).timeout(Duration.ofSeconds(5)).build();
            return client.sendAsync(request, HttpResponse.BodyHandlers.ofString()).thenApply(response -> {
                if (response.statusCode() != 200)
                    throw new IllegalStateException("HTTP " + response.statusCode());
                if (!response.body().matches("[0-9]+")) throw new IllegalArgumentException("bad quote");
                return Integer.valueOf(response.body());
            });
        }).copy().orTimeout(millis, MILLISECONDS);
    }

    static void check(boolean success) {
        if (!success) throw new AssertionError();
    }

    static void failure(CompletableFuture<Integer> view, boolean timeout) throws Exception {
        try {
            view.get(7, SECONDS);
            throw new AssertionError("expected failure");
        } catch (ExecutionException e) {
            check(timeout ? e.getCause() instanceof TimeoutException
                    : "HTTP 503".equals(e.getCause().getMessage()));
        }
    }

    public static void main(String[] args) throws Exception {
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        var calls = new AtomicInteger();
        var release = new CountDownLatch(1);
        server.createContext("/", exchange -> {
            try (exchange) {
                int n = calls.incrementAndGet();
                if (n == 1) {
                    try {
                        if (!release.await(4, SECONDS)) throw new IOException("gate timeout");
                    } catch (InterruptedException e) {
                        Thread.currentThread().interrupt();
                        throw new IOException(e);
                    }
                }
                String expected = n == 1 ? "/box42/1" : "/box42/2";
                int status = expected.equals(exchange.getRequestURI().getPath()) ? (n == 2 ? 503 : 200) : 400;
                byte[] body = (n == 1 ? "219" : n == 2 ? "0" : "259").getBytes(java.nio.charset.StandardCharsets.US_ASCII);
                exchange.sendResponseHeaders(status, body.length);
                exchange.getResponseBody().write(body);
            }
        });
        server.start();
        try (var client = HttpClient.newHttpClient()) {
            var loader = new HttpQuote(client, URI.create("http://127.0.0.1:" + server.getAddress().getPort()));
            var old = new Key("box42", 1);
            var next = new Key("box42", 2);
            var shortWait = loader.load(old, 30);
            var patient = loader.load(old, 6000);
            failure(shortWait, true);
            release.countDown();
            check(patient.get(7, SECONDS) == 219 && loader.load(old, 6000).get() == 219);
            check(calls.get() == 1);
            System.out.println("v1: timeout, 219, cached=219 HTTP=1");

            failure(loader.load(next, 6000), false);
            long start = System.nanoTime();
            while (loader.prices.getIfPresent(next) != null) {
                check(System.nanoTime() - start < SECONDS.toNanos(3));
                Thread.sleep(5);
            }
            check(loader.load(next, 6000).get() == 259);
            check(loader.load(next, 6000).get() == 259);
            check(loader.load(old, 6000).get() == 219 && calls.get() == 3);
            System.out.println("v2: HTTP 503 evicted, retry=259 cached=259 v1=219 totalHTTP=3");
        } finally {
            release.countDown();
            server.stop(0);
        }
    }
}
