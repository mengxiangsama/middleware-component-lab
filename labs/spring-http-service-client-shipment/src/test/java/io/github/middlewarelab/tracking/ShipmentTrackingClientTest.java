package io.github.middlewarelab.tracking;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.web.client.HttpServerErrorException;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

class ShipmentTrackingClientTest {
    private final AtomicReference<ReceivedRequest> received = new AtomicReference<>();
    private HttpServer server;
    private URI baseUrl;
    private ShipmentTrackingClient tracking;

    @BeforeEach
    void startCarrier() throws IOException {
        server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/api/tracking/", this::respond);
        server.start();
        baseUrl = URI.create("http://127.0.0.1:" + server.getAddress().getPort());
        tracking = ShipmentTrackingClients.create(baseUrl);
    }

    @AfterEach
    void stopCarrier() {
        if (server != null) {
            server.stop(0);
        }
    }

    @Test
    void mapsTheActualRequestAndDeserializesTheTrackingJson() {
        ShipmentTrackingClient.TrackingStatus status = tracking.lookup("SHIP-101", "east", "REQ-101");

        ReceivedRequest expectedRequest = new ReceivedRequest(
                "GET", "/api/tracking/SHIP-101", "warehouse=east", "REQ-101", "application/json"
        );
        assertEquals(expectedRequest, received.get());
        assertEquals(new ShipmentTrackingClient.TrackingStatus("SHIP-101", "east", "IN_TRANSIT"), status);
        System.out.printf("200 %s => %s%n", received.get(), status);
    }

    @Test
    void mapsOnlyNotFoundToTheShipmentLookupException() {
        TrackingNotFoundException exception = assertThrows(
                TrackingNotFoundException.class, () -> tracking.lookup("SHIP-404", "east", "REQ-404")
        );

        assertEquals(baseUrl.resolve("/api/tracking/SHIP-404?warehouse=east"), exception.requestUri());
        System.out.printf("404 => %s (%s)%n", exception.getClass().getSimpleName(), exception.requestUri().getPath());
    }

    @Test
    void retainsServiceUnavailableStatusAndBody() {
        HttpServerErrorException.ServiceUnavailable exception = assertThrows(
                HttpServerErrorException.ServiceUnavailable.class,
                () -> tracking.lookup("SHIP-503", "east", "REQ-503")
        );

        assertEquals(HttpStatus.SERVICE_UNAVAILABLE, exception.getStatusCode());
        assertEquals("carrier unavailable", exception.getResponseBodyAsString());
        System.out.printf("503 => %s (%s)%n", exception.getClass().getSimpleName(), exception.getResponseBodyAsString());
    }

    private void respond(HttpExchange exchange) throws IOException {
        try (exchange) {
            URI uri = exchange.getRequestURI();
            received.set(new ReceivedRequest(
                    exchange.getRequestMethod(),
                    uri.getRawPath(),
                    uri.getRawQuery(),
                    exchange.getRequestHeaders().getFirst("X-Request-Id"),
                    exchange.getRequestHeaders().getFirst("Accept")
            ));

            switch (uri.getRawPath()) {
                case "/api/tracking/SHIP-101" -> reply(exchange, 200, "application/json",
                        """
                        {"shipmentId":"SHIP-101","warehouse":"east","state":"IN_TRANSIT"}
                        """);
                case "/api/tracking/SHIP-503" -> reply(exchange, 503, "text/plain", "carrier unavailable");
                default -> reply(exchange, 404, "text/plain", "tracking not found");
            }
        }
    }

    private void reply(HttpExchange exchange, int status, String contentType, String body) throws IOException {
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        exchange.getResponseHeaders().set("Content-Type", contentType + "; charset=utf-8");
        exchange.sendResponseHeaders(status, bytes.length);
        exchange.getResponseBody().write(bytes);
    }

    private record ReceivedRequest(String method, String path, String query, String requestId, String accept) {
    }
}
