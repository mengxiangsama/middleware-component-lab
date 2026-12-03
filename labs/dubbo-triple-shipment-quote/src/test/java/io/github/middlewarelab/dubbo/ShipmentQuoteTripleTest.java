package io.github.middlewarelab.dubbo;

import org.apache.dubbo.config.ReferenceConfig;
import org.apache.dubbo.config.RegistryConfig;
import org.apache.dubbo.config.bootstrap.DubboBootstrap;
import org.apache.dubbo.rpc.model.FrameworkModel;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.api.io.TempDir;

import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.List;

import static io.github.middlewarelab.dubbo.LocalQuoteProvider.LOOPBACK;
import static java.util.concurrent.TimeUnit.SECONDS;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentQuoteTripleTest {
    @TempDir
    Path temporary;

    @Test
    @Timeout(45)
    void clientQuotesBothWarehousesOverAnActualTripleConnection() throws Exception {
        Path portFile = temporary.resolve("provider-port");
        Path providerLog = temporary.resolve("provider.log");
        String java = Path.of(System.getProperty("java.home"), "bin", "java").toString();
        String classpath = System.getProperty("surefire.test.class.path", System.getProperty("java.class.path"));
        Process provider = new ProcessBuilder(java, "-cp", classpath, LocalQuoteProvider.class.getName(), portFile.toString())
                .redirectErrorStream(true)
                .redirectOutput(providerLog.toFile())
                .start();

        try {
            int port = awaitPort(provider, portFile, providerLog);
            assertQuotes(port);

            provider.getOutputStream().close();
            assertTrue(provider.waitFor(15, SECONDS), "Provider must exit after its input closes");
            assertEquals(0, provider.exitValue(), () -> "Provider failed: " + providerLog);
            try (var output = Files.lines(providerLog)) {
                assertEquals(List.of("LOOPBACK_RPC EAST", "LOOPBACK_RPC WEST"),
                        output.filter(line -> line.startsWith("LOOPBACK_RPC ")).toList());
            }
            try (ServerSocket socket = new ServerSocket()) {
                socket.setReuseAddress(true);
                socket.bind(new InetSocketAddress(LOOPBACK, port));
            }
            System.out.println("Provider saw 2 loopback RPCs and exited. Its Triple port could be bound again.");
        } finally {
            if (provider.isAlive()) {
                provider.destroyForcibly();
                provider.waitFor(5, SECONDS);
            }
        }
    }

    private int awaitPort(Process provider, Path portFile, Path providerLog) throws Exception {
        long deadline = System.nanoTime() + Duration.ofSeconds(15).toNanos();
        while (provider.isAlive() && System.nanoTime() < deadline) {
            if (Files.exists(portFile)) {
                return Integer.parseInt(Files.readString(portFile));
            }
            Thread.sleep(25);
        }
        throw new IllegalStateException("Provider did not publish its ready port. Log: " + providerLog);
    }

    private void assertQuotes(int port) {
        FrameworkModel framework = new FrameworkModel();
        try {
            DubboBootstrap consumer = DubboBootstrap.newInstance(framework);
            String directUrl = "tri://[" + LOOPBACK + "]:" + port + "/" + ShipmentQuoteService.class.getName();
            ReferenceConfig<ShipmentQuoteService> reference =
                    new ReferenceConfig<>(consumer.getApplicationModel().getDefaultModule());
            reference.setInterface(ShipmentQuoteService.class);
            reference.setUrl(directUrl);
            reference.setInjvm(false);
            reference.setRetries(0);
            reference.setTimeout(3000);

            consumer.application(LocalQuoteProvider.application("shipment-quote-consumer"))
                    .registry(new RegistryConfig(RegistryConfig.NO_AVAILABLE))
                    .reference(reference)
                    .start();

            ShipmentQuoteService api = reference.get();
            ShipmentQuote east = api.quote("EAST", 3);
            ShipmentQuote west = api.quote("WEST", 3);
            assertEquals(new ShipmentQuote("EAST", 3, 1100), east);
            assertEquals(new ShipmentQuote("WEST", 3, 1800), west);
            System.out.printf("%s -> %s, %s%n", directUrl, east, west);
        } finally {
            framework.destroy();
        }
    }
}
