package io.github.middlewarelab.bulkhead;

import io.github.resilience4j.bulkhead.BulkheadConfig;
import io.github.resilience4j.bulkhead.BulkheadRegistry;
import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;

public final class ShippingQuotes {
    private final BulkheadRegistry carriers;
    private final HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();

    public ShippingQuotes(BulkheadRegistry carriers) {
        this.carriers = carriers;
    }

    public static BulkheadRegistry newCarrierRegistry() {
        return BulkheadRegistry.of(BulkheadConfig.custom()
                .maxConcurrentCalls(1)
                .maxWaitDuration(Duration.ZERO)
                .build());
    }

    public String quote(Carrier carrier) throws Exception {
        return carriers.bulkhead(carrier.name()).executeCallable(() -> requestQuote(carrier));
    }

    private String requestQuote(Carrier carrier) throws IOException, InterruptedException {
        HttpRequest request = HttpRequest.newBuilder(carrier.endpoint())
                .timeout(Duration.ofSeconds(8)).GET().build();
        HttpResponse<String> response = http.send(request, HttpResponse.BodyHandlers.ofString());
        if (response.statusCode() != 200) {
            throw new IOException(carrier.name() + " returned HTTP " + response.statusCode());
        }
        return response.body();
    }

    public record Carrier(String name, URI endpoint) { }
}
