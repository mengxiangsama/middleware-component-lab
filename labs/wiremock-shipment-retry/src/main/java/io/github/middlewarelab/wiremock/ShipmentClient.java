package io.github.middlewarelab.wiremock;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;

public final class ShipmentClient {
    private static final int SERVICE_UNAVAILABLE = 503;
    private static final Duration HTTP_TIMEOUT = Duration.ofSeconds(5);

    private final HttpClient httpClient;
    private final URI waybillsEndpoint;

    public ShipmentClient(URI baseUri) {
        httpClient = HttpClient.newBuilder().connectTimeout(HTTP_TIMEOUT).build();
        waybillsEndpoint = baseUri.resolve("/waybills");
    }

    public HttpResponse<String> allocateWaybill(String idempotencyKey, String body)
            throws IOException, InterruptedException {
        HttpRequest request = HttpRequest.newBuilder(waybillsEndpoint)
                .timeout(HTTP_TIMEOUT)
                .header("Content-Type", "application/json")
                .header("Idempotency-Key", idempotencyKey)
                .POST(HttpRequest.BodyPublishers.ofString(body))
                .build();

        HttpResponse<String> response = httpClient.send(request, HttpResponse.BodyHandlers.ofString());
        if (response.statusCode() == SERVICE_UNAVAILABLE) {
            return httpClient.send(request, HttpResponse.BodyHandlers.ofString());
        }
        return response;
    }
}
