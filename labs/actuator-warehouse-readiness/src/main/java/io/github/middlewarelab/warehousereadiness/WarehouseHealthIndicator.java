package io.github.middlewarelab.warehousereadiness;

import org.springframework.boot.health.contributor.Health;
import org.springframework.boot.health.contributor.HealthIndicator;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;

final class WarehouseHealthIndicator implements HealthIndicator {
    private final HttpClient client;
    private final HttpRequest request;

    WarehouseHealthIndicator(URI availabilityUri, Duration timeout) {
        client = HttpClient.newBuilder().connectTimeout(timeout).build();
        request = HttpRequest.newBuilder(availabilityUri).timeout(timeout).GET().build();
    }

    @Override
    public Health health() {
        try {
            int status = client.send(request, HttpResponse.BodyHandlers.discarding()).statusCode();
            return status == 200 ? Health.up().build() : Health.down().build();
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            return Health.down().build();
        } catch (IOException unavailable) {
            return Health.down().build();
        }
    }
}
