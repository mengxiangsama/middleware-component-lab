package io.github.middlewarelab.grpcreflection;

import io.grpc.ManagedChannelBuilder;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.TimeUnit;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentReflectionTest {
    private static final String SERVICE = "middlewarelab.shipment.v1.ShipmentStatusService";

    @TempDir
    Path clientDirectory;

    @Test
    void grpcurlDiscoversDescribesAndInvokesWithoutLocalProto() throws IOException, InterruptedException {
        var server = ShipmentReflectionServer.start(0, true);
        try {
            String address = "127.0.0.1:" + server.getPort();

            var services = grpcurl(address, "list");
            assertEquals(0, services.exitCode(), services.output());
            assertTrue(services.output().lines().anyMatch(SERVICE::equals), services.output());

            var descriptor = grpcurl(address, "describe", SERVICE);
            assertEquals(0, descriptor.exitCode(), descriptor.output());
            assertTrue(descriptor.output().contains("rpc GetStatus"), descriptor.output());

            var response = grpcurl("-d", "{\"shipment_id\":\"SHP-42\"}", address, SERVICE + "/GetStatus");
            assertEquals(0, response.exitCode(), response.output());
            assertEquals("{\"shipment_id\":\"SHP-42\",\"status\":\"READY\"}",
                    response.output().replaceAll("\\s+", ""));
            System.out.printf("Discovered %s and invoked GetStatus: SHP-42 READY%n", SERVICE);
        } finally {
            assertTrue(server.shutdownNow().awaitTermination(5, TimeUnit.SECONDS));
        }
    }

    @Test
    void reflectionOffBlocksDiscoveryWhileTheTypedCallStillWorks() throws IOException, InterruptedException {
        var server = ShipmentReflectionServer.start(0, false);
        try {
            var discovery = grpcurl("127.0.0.1:" + server.getPort(), "list");
            assertNotEquals(0, discovery.exitCode(), discovery.output());
            assertTrue(discovery.output().contains("server does not support the reflection API"), discovery.output());

            var channel = ManagedChannelBuilder.forAddress("127.0.0.1", server.getPort()).usePlaintext().build();
            try {
                var request = GetStatusRequest.newBuilder().setShipmentId("SHP-42").build();
                var response = ShipmentStatusServiceGrpc.newBlockingStub(channel)
                        .withDeadlineAfter(5, TimeUnit.SECONDS)
                        .getStatus(request);
                assertEquals("SHP-42", response.getShipmentId());
                assertEquals("READY", response.getStatus());
            } finally {
                assertTrue(channel.shutdownNow().awaitTermination(5, TimeUnit.SECONDS));
            }
            System.out.println("Reflection off: grpcurl list failed, typed GetStatus still returned READY");
        } finally {
            assertTrue(server.shutdownNow().awaitTermination(5, TimeUnit.SECONDS));
        }
    }

    private CommandResult grpcurl(String... arguments) throws IOException, InterruptedException {
        var command = new ArrayList<>(List.of(System.getenv().getOrDefault("GRPCURL", "grpcurl"),
                "-plaintext", "-connect-timeout", "2", "-max-time", "5"));
        command.addAll(List.of(arguments));
        var output = Files.createTempFile(clientDirectory, "grpcurl-", ".log");
        var process = new ProcessBuilder(command)
                .directory(clientDirectory.toFile())
                .redirectErrorStream(true)
                .redirectOutput(output.toFile())
                .start();

        try {
            assertTrue(process.waitFor(8, TimeUnit.SECONDS), "grpcurl did not stop within eight seconds");
            return new CommandResult(process.exitValue(), Files.readString(output));
        } finally {
            if (process.isAlive()) {
                process.destroyForcibly().waitFor(5, TimeUnit.SECONDS);
            }
        }
    }

    private record CommandResult(int exitCode, String output) {
    }
}
