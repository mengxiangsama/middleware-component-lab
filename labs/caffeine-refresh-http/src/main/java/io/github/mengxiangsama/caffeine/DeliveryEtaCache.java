package io.github.mengxiangsama.caffeine;

import com.github.benmanes.caffeine.cache.Caffeine;
import com.github.benmanes.caffeine.cache.LoadingCache;
import com.github.benmanes.caffeine.cache.Ticker;
import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.concurrent.Executor;
import java.util.regex.Pattern;

public final class DeliveryEtaCache {
    private static final Pattern SKU = Pattern.compile("[A-Za-z0-9_-]+");

    private DeliveryEtaCache() {
    }

    public static LoadingCache<String, Integer> create(URI backend, Ticker ticker, Executor refreshExecutor) {
        HttpClient client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();
        return Caffeine.newBuilder()
                .maximumSize(10_000)
                .refreshAfterWrite(Duration.ofSeconds(5))
                .expireAfterWrite(Duration.ofSeconds(20))
                .ticker(ticker)
                .executor(refreshExecutor)
                .recordStats()
                .build(sku -> fetchHours(client, backend, sku));
    }

    private static int fetchHours(HttpClient client, URI backend, String sku) throws IOException, InterruptedException {
        if (!SKU.matcher(sku).matches()) {
            throw new IllegalArgumentException("Invalid SKU: " + sku);
        }
        HttpRequest request = HttpRequest.newBuilder(backend.resolve("/delivery-eta/" + sku))
                .timeout(Duration.ofSeconds(8))
                .GET()
                .build();
        HttpResponse<String> response = client.send(request, HttpResponse.BodyHandlers.ofString());
        if (response.statusCode() != 200) {
            throw new IOException("Delivery ETA backend returned HTTP " + response.statusCode());
        }
        try {
            int hours = Integer.parseInt(response.body().strip());
            if (hours > 0) {
                return hours;
            }
        } catch (NumberFormatException malformed) {
            throw new IOException("Delivery ETA must be a positive integer", malformed);
        }
        throw new IOException("Delivery ETA must be a positive integer");
    }
}
