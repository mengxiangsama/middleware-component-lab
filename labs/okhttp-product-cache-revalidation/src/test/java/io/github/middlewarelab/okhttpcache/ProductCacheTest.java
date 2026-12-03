package io.github.middlewarelab.okhttpcache;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import okhttp3.Cache;
import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.Response;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.util.List;
import java.util.Objects;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.jupiter.api.Assertions.assertEquals;

class ProductCacheTest {
    @TempDir
    Path cacheDirectory;

    @Test
    void revalidatesCachedPriceAndReplacesItAfterTheProductChanges() throws IOException {
        AtomicReference<Price> currentPrice = new AtomicReference<>(new Price("\"v1\"", "price=4900"));
        List<OriginRequest> originRequests = new CopyOnWriteArrayList<>();
        HttpServer origin = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        origin.createContext("/price", exchange -> sendPrice(exchange, currentPrice.get(), originRequests));
        origin.start();

        try (Cache cache = new Cache(cacheDirectory.toFile(), 1024 * 1024)) {
            OkHttpClient client = new OkHttpClient.Builder()
                    .cache(cache)
                    .callTimeout(5, TimeUnit.SECONDS)
                    .build();
            Request request = new Request.Builder()
                    .url("http://127.0.0.1:" + origin.getAddress().getPort() + "/price")
                    .build();
            try {
                assertEquals(new Result(200, 200, null, "price=4900"), get(client, request));
                assertEquals(new Result(200, 304, 200, "price=4900"), get(client, request));

                currentPrice.set(new Price("\"v2\"", "price=5200"));
                assertEquals(new Result(200, 200, 200, "price=5200"), get(client, request));
                assertEquals(new Result(200, 304, 200, "price=5200"), get(client, request));

                assertEquals(List.of(
                        new OriginRequest(null, 200),
                        new OriginRequest("\"v1\"", 304),
                        new OriginRequest("\"v1\"", 200),
                        new OriginRequest("\"v2\"", 304)
                ), originRequests);
                assertEquals(4, cache.requestCount());
                assertEquals(4, cache.networkCount());
                assertEquals(2, cache.hitCount());
                System.out.println("Origin requests: " + originRequests);
            } finally {
                client.connectionPool().evictAll();
                client.dispatcher().executorService().shutdown();
            }
        } finally {
            origin.stop(0);
        }
    }

    private static void sendPrice(HttpExchange exchange, Price price,
                                  List<OriginRequest> originRequests) throws IOException {
        try (exchange) {
            String validator = exchange.getRequestHeaders().getFirst("If-None-Match");
            boolean unchanged = price.etag().equals(validator);
            int status = unchanged ? 304 : 200;
            exchange.getResponseHeaders().set("Cache-Control", "private, max-age=0");
            exchange.getResponseHeaders().set("ETag", price.etag());
            originRequests.add(new OriginRequest(validator, status));
            if (unchanged) {
                exchange.sendResponseHeaders(status, -1);
                return;
            }
            byte[] body = price.body().getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().set("Content-Type", "text/plain; charset=UTF-8");
            exchange.sendResponseHeaders(status, body.length);
            exchange.getResponseBody().write(body);
        }
    }

    private static Result get(OkHttpClient client, Request request) throws IOException {
        try (Response response = client.newCall(request).execute()) {
            Response network = response.networkResponse();
            Response cached = response.cacheResponse();
            return new Result(response.code(), network == null ? null : network.code(),
                    cached == null ? null : cached.code(), Objects.requireNonNull(response.body()).string());
        }
    }

    private record Price(String etag, String body) {}

    private record OriginRequest(String ifNoneMatch, int status) {}

    private record Result(int status, Integer networkStatus, Integer cacheStatus, String body) {}
}
