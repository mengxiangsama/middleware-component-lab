package io.github.middlewarelab.helidonshipment;

import io.helidon.http.Status;
import io.helidon.webserver.WebServer;
import io.helidon.webserver.http.ServerResponse;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.concurrent.CountDownLatch;

import static java.util.concurrent.TimeUnit.SECONDS;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentRequestsTest {
    private static final String LOOPBACK = "127.0.0.1";
    private static final String THREAD_HEADER = "X-Lab-Virtual-Thread";

    @Test
    @Timeout(30)
    void answersStatusOnAnotherVirtualThreadBeforeCarrierLookupCanFinish() throws Exception {
        var lookupEntered = new CountDownLatch(1);
        var carrierReady = new CountDownLatch(1);
        var server = WebServer.builder().host(LOOPBACK).port(0)
                .routing(routes -> routes
                        .get("/shipments/42/carrier", (request, response) ->
                                carrierLookup(response, lookupEntered, carrierReady))
                        .get("/shipments/42/status", (request, response) -> send(response, "READY")))
                .build()
                .start();

        try (var carrierClient = httpClient(); var statusClient = httpClient()) {
            try {
                var carrier = carrierClient.sendAsync(
                        request(server.port(), "/shipments/42/carrier", Duration.ofSeconds(18)),
                        HttpResponse.BodyHandlers.ofString());
                assertTrue(lookupEntered.await(5, SECONDS), "carrier handler did not start");

                var status = statusClient.send(
                        request(server.port(), "/shipments/42/status", Duration.ofSeconds(5)),
                        HttpResponse.BodyHandlers.ofString());

                assertResponse(status, "READY");
                assertFalse(carrier.isDone(), "carrier request finished while its gate was still closed");
                System.out.printf("Status answered first: HTTP %d, virtual=%s, body=%s, carrier still waiting%n",
                        status.statusCode(), status.headers().firstValue(THREAD_HEADER).orElseThrow(), status.body());

                carrierReady.countDown();
                var carrierResult = carrier.get(5, SECONDS);
                assertResponse(carrierResult, "carrier-confirmed");
                System.out.printf("Carrier answered after release: HTTP %d, virtual=%s, body=%s%n",
                        carrierResult.statusCode(), carrierResult.headers().firstValue(THREAD_HEADER).orElseThrow(),
                        carrierResult.body());
            } finally {
                carrierReady.countDown();
            }
        } finally {
            server.stop();
        }
    }

    private static void carrierLookup(ServerResponse response, CountDownLatch entered, CountDownLatch ready) {
        entered.countDown();
        try {
            if (ready.await(12, SECONDS)) {
                send(response, "carrier-confirmed");
            } else {
                response.status(Status.SERVICE_UNAVAILABLE_503).send("carrier wait timed out");
            }
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            response.status(Status.SERVICE_UNAVAILABLE_503).send("carrier wait interrupted");
        }
    }

    private static void send(ServerResponse response, String payload) {
        response.header(THREAD_HEADER, Boolean.toString(Thread.currentThread().isVirtual()));
        response.send(payload);
    }

    private static HttpClient httpClient() {
        return HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)
                .connectTimeout(Duration.ofSeconds(4))
                .build();
    }

    private static HttpRequest request(int port, String path, Duration timeout) {
        return HttpRequest.newBuilder(URI.create("http://" + LOOPBACK + ":" + port + path))
                .timeout(timeout)
                .GET()
                .build();
    }

    private static void assertResponse(HttpResponse<String> response, String payload) {
        assertEquals(200, response.statusCode());
        assertEquals(payload, response.body());
        assertEquals("true", response.headers().firstValue(THREAD_HEADER).orElseThrow());
    }
}
