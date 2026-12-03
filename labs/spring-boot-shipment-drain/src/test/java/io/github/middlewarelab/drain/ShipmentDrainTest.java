package io.github.middlewarelab.drain;

import java.net.ConnectException;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.Test;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.SpringBootConfiguration;
import org.springframework.boot.SpringBootVersion;
import org.springframework.boot.autoconfigure.EnableAutoConfiguration;
import org.springframework.boot.availability.AvailabilityChangeEvent;
import org.springframework.boot.availability.ReadinessState;
import org.springframework.boot.web.server.context.WebServerApplicationContext;
import org.springframework.context.annotation.Bean;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentDrainTest {
    private static final Duration REQUEST_TIMEOUT = Duration.ofSeconds(15);

    @Test
    void rejectsReadinessBeforeDrainingTheInFlightShipmentRequest() throws Exception {
        var application = new SpringApplication(LabConfiguration.class);
        application.setRegisterShutdownHook(false);
        application.setDefaultProperties(Map.of(
                "server.address", "127.0.0.1",
                "server.port", 0,
                "server.shutdown", "graceful",
                "spring.lifecycle.timeout-per-shutdown-phase", "8s",
                "management.endpoint.health.probes.enabled", "true",
                "spring.main.banner-mode", "off",
                "logging.level.root", "WARN"
        ));

        try (var context = application.run()) {
            var gate = context.getBean(ShipmentGate.class);
            var closer = Executors.newSingleThreadExecutor();
            int port = ((WebServerApplicationContext) context).getWebServer().getPort();
            var client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();
            try {
                assertEquals(200, status(client, port, "/actuator/health/readiness"));
                var inFlight = client.sendAsync(request(port, "/shipments/101"), HttpResponse.BodyHandlers.ofString());
                assertTrue(gate.entered.await(3, TimeUnit.SECONDS), "shipment request must already be in the controller");

                AvailabilityChangeEvent.publish(context, ReadinessState.REFUSING_TRAFFIC);
                assertEquals(503, status(client, port, "/actuator/health/readiness"));
                assertEquals(200, status(client, port, "/actuator/health/liveness"));
                assertFalse(inFlight.isDone());
                System.out.println("Spring Boot " + SpringBootVersion.getVersion()
                        + ": readiness=503, liveness=200, shipment request still in flight.");

                var closing = closer.submit(context::close);
                awaitRefusedConnection(port);
                assertFalse(closing.isDone(), "graceful shutdown should still be draining the original request");

                gate.release.countDown();
                var result = inFlight.get(5, TimeUnit.SECONDS);
                assertEquals(200, result.statusCode());
                assertEquals("shipment-101:READY", result.body());
                closing.get(5, TimeUnit.SECONDS);
                assertFalse(context.isActive());
                System.out.println("New TCP connection refused while the original HTTP request still returned 200.");
            } finally {
                gate.release.countDown();
                closer.shutdown();
                assertTrue(closer.awaitTermination(10, TimeUnit.SECONDS));
            }
        }
    }

    private static HttpRequest request(int port, String endpoint) {
        return HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + endpoint))
                .timeout(REQUEST_TIMEOUT)
                .GET().build();
    }

    private static int status(HttpClient client, int port, String endpoint) throws Exception {
        return client.send(request(port, endpoint), HttpResponse.BodyHandlers.discarding()).statusCode();
    }

    private static void awaitRefusedConnection(int port) throws Exception {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(3);
        do {
            try (var probe = new Socket()) {
                probe.connect(new InetSocketAddress("127.0.0.1", port), 200);
            } catch (ConnectException expected) {
                return;
            }
            Thread.sleep(30);
        } while (System.nanoTime() < deadline);
        throw new AssertionError("Tomcat kept accepting connections while closing");
    }

    @SpringBootConfiguration
    @EnableAutoConfiguration
    static class LabConfiguration {
        @Bean
        ShipmentGate shipmentGate() {
            return new ShipmentGate();
        }

        @Bean
        ShipmentController shipmentController(ShipmentGate gate) {
            return new ShipmentController(gate);
        }
    }

    static class ShipmentGate {
        final CountDownLatch entered = new CountDownLatch(1);
        final CountDownLatch release = new CountDownLatch(1);
    }

    @RestController
    static class ShipmentController {
        private final ShipmentGate gate;

        ShipmentController(ShipmentGate gate) {
            this.gate = gate;
        }

        @GetMapping("/shipments/101")
        String shipment() throws InterruptedException {
            gate.entered.countDown();
            if (!gate.release.await(12, TimeUnit.SECONDS)) {
                throw new IllegalStateException("test did not release the shipment request");
            }
            return "shipment-101:READY";
        }
    }
}
