package io.github.middlewarelab.openapishipment;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import io.github.middlewarelab.openapishipment.client.ApiClient;
import io.github.middlewarelab.openapishipment.client.ApiException;
import io.github.middlewarelab.openapishipment.client.api.ShipmentsApi;
import io.github.middlewarelab.openapishipment.client.model.ShipmentError;
import io.github.middlewarelab.openapishipment.client.model.ShipmentStatus;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.time.Duration;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;

import static java.nio.charset.StandardCharsets.UTF_8;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

@Timeout(15)
class GeneratedShipmentClientTest {
    @Test
    void sendsTheContractPathAndReadsSuccessAndNotFoundResponses() throws Exception {
        var calls = new CopyOnWriteArrayList<String>();
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/shipments/", exchange -> respond(exchange, calls));
        server.start();
        try {
            var client = new ApiClient();
            client.updateBaseUri("http://127.0.0.1:" + server.getAddress().getPort());
            client.setReadTimeout(Duration.ofSeconds(3));
            var api = new ShipmentsApi(client);

            var success = api.getShipmentStatusWithHttpInfo("SHIP-42");
            assertEquals(200, success.getStatusCode());
            var status = success.getData();
            assertEquals("SHIP-42", status.getShipmentId());
            assertEquals(ShipmentStatus.StateEnum.READY, status.getState());
            assertEquals(2, status.getPackageCount());

            var notFound = assertThrows(ApiException.class, () -> api.getShipmentStatus("SHIP-404"));
            assertEquals(404, notFound.getCode());
            var error = client.getObjectMapper().readValue(notFound.getResponseBody(), ShipmentError.class);
            assertEquals(ShipmentError.CodeEnum.SHIPMENT_NOT_FOUND, error.getCode());
            assertEquals("Shipment not found", error.getMessage());
            assertEquals(List.of("GET /shipments/SHIP-42/status", "GET /shipments/SHIP-404/status"), calls);

            System.out.printf("Generated client: HTTP %d %s %s packages=%d; HTTP %d code=%s%n",
                    success.getStatusCode(), status.getShipmentId(), status.getState(), status.getPackageCount(),
                    notFound.getCode(), error.getCode());
        } finally {
            server.stop(0);
        }
    }

    private static void respond(HttpExchange exchange, List<String> calls) throws IOException {
        try (exchange) {
            var path = exchange.getRequestURI().getRawPath();
            calls.add(exchange.getRequestMethod() + " " + path);
            boolean known = path.equals("/shipments/SHIP-42/status");
            var body = (known
                    ? """
                      {"shipmentId":"SHIP-42","state":"READY","packageCount":2}
                      """
                    : """
                      {"code":"SHIPMENT_NOT_FOUND","message":"Shipment not found"}
                      """).getBytes(UTF_8);
            exchange.getResponseHeaders().set("Content-Type", "application/json; charset=utf-8");
            exchange.sendResponseHeaders(known ? 200 : 404, body.length);
            exchange.getResponseBody().write(body);
        }
    }
}
