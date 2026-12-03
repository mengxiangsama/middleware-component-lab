package io.github.middlewarelab.warehousereadiness;

import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.Test;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.boot.web.server.context.WebServerApplicationContext;
import tools.jackson.databind.json.JsonMapper;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;

class WarehouseReadinessTest {
    private final HttpClient client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(3)).build();
    private final JsonMapper json = JsonMapper.builder().build();

    @Test
    void onlyReadinessTracksTheWarehouseHttpDependencyAndItRecovers() throws IOException, InterruptedException {
        var downstreamStatus = new AtomicInteger(200);
        var availabilityCalls = new AtomicInteger();
        var warehouse = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        warehouse.createContext("/availability", exchange -> {
            try (exchange) {
                availabilityCalls.incrementAndGet();
                exchange.sendResponseHeaders(downstreamStatus.get(), -1);
            }
        });

        warehouse.start();
        String availabilityUri = "http://127.0.0.1:" + warehouse.getAddress().getPort() + "/availability";
        try (var context = new SpringApplicationBuilder(WarehouseReadinessApplication.class)
                .properties("server.port=0", "spring.main.banner-mode=off",
                        "warehouse.gateway.availability-uri=" + availabilityUri)
                .run()) {
            int port = ((WebServerApplicationContext) context).getWebServer().getPort();
            verifyPhase(port, availabilityCalls, 200, 200, "UP");

            downstreamStatus.set(503);
            verifyPhase(port, availabilityCalls, 503, 503, "DOWN");

            downstreamStatus.set(200);
            verifyPhase(port, availabilityCalls, 200, 200, "UP");
            assertEquals(3, availabilityCalls.get());
        } finally {
            warehouse.stop(0);
        }
    }

    private void verifyPhase(int port, AtomicInteger calls, int downstreamCode, int readinessCode, String status)
            throws IOException, InterruptedException {
        int initialCalls = calls.get();

        var liveness = probe(port, "liveness");
        assertEquals(200, liveness.statusCode(), liveness.body());
        var livenessBody = json.readTree(liveness.body());
        assertEquals("UP", livenessBody.path("status").stringValue(""), liveness.body());
        assertEquals("UP", livenessBody.path("components").path("livenessState").path("status").stringValue(""));
        assertFalse(livenessBody.path("components").has("warehouse"));
        assertEquals(initialCalls, calls.get(), "Liveness must make no request to the warehouse");

        var readiness = probe(port, "readiness");
        assertEquals(readinessCode, readiness.statusCode(), readiness.body());
        var readinessBody = json.readTree(readiness.body());
        assertEquals(status, readinessBody.path("status").stringValue(""), readiness.body());
        assertEquals("UP", readinessBody.path("components").path("readinessState").path("status").stringValue(""));
        assertEquals(status, readinessBody.path("components").path("warehouse").path("status").stringValue(""));
        assertEquals(initialCalls + 1, calls.get(), "Readiness must check the warehouse");

        System.out.printf("Warehouse HTTP %d, readiness HTTP %d/%s, liveness HTTP 200/UP%n",
                downstreamCode, readinessCode, status);
    }

    private HttpResponse<String> probe(int port, String group) throws IOException, InterruptedException {
        var uri = URI.create("http://127.0.0.1:" + port + "/actuator/health/" + group);
        var request = HttpRequest.newBuilder(uri).timeout(Duration.ofSeconds(5)).GET().build();
        return client.send(request, HttpResponse.BodyHandlers.ofString());
    }
}
