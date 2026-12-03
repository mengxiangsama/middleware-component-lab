package io.github.middlewarelab.jettymultipart;

import jakarta.servlet.MultipartConfigElement;
import org.eclipse.jetty.ee11.servlet.ServletContextHandler;
import org.eclipse.jetty.ee11.servlet.ServletHolder;
import org.eclipse.jetty.server.Server;
import org.eclipse.jetty.server.ServerConnector;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.time.Duration;
import java.util.HexFormat;
import java.util.List;
import java.util.concurrent.ConcurrentLinkedQueue;

import static org.junit.jupiter.api.Assertions.assertEquals;

class ShipmentManifestMultipartTest {
    private static final String MANIFEST = """
            shipment_id,sku,quantity
            SHP-42,CARTON-A1,2
            SHP-43,CARTON-B02,1
            """;
    private static final int MAX_FILE_BYTES = 64;
    private static final int MAX_REQUEST_BYTES = 1024;
    private static final String BOUNDARY = "jetty-shipment-multipart-boundary";

    @TempDir
    Path uploadDirectory;

    @Test
    void receivesFormFieldAndFileAtTheLimitAndRejectsTheNextByte() throws Exception {
        var received = new ConcurrentLinkedQueue<ShipmentManifestServlet.Receipt>();
        var server = new Server();
        var connector = new ServerConnector(server);
        connector.setHost("127.0.0.1");
        connector.setPort(0);
        connector.setIdleTimeout(5000);
        server.addConnector(connector);
        var context = new ServletContextHandler();
        context.setContextPath("/");
        server.setHandler(context);

        var holder = new ServletHolder(new ShipmentManifestServlet(received::add));
        context.addServlet(holder, "/shipments/manifests");
        holder.getRegistration().setMultipartConfig(
                new MultipartConfigElement(uploadDirectory.toString(), MAX_FILE_BYTES, MAX_REQUEST_BYTES, 0));

        byte[] manifest = MANIFEST.getBytes(StandardCharsets.UTF_8);
        byte[] tooLarge = (MANIFEST + "\n").getBytes(StandardCharsets.UTF_8);
        assertEquals(MAX_FILE_BYTES, manifest.length);
        assertEquals(MAX_FILE_BYTES + 1, tooLarge.length);
        String sha256 = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(manifest));

        try {
            server.start();
            HttpClient client = httpClient();
            URI endpoint = URI.create("http://127.0.0.1:" + connector.getLocalPort() + "/shipments/manifests");

            var accepted = upload(client, endpoint, "east", manifest);
            assertEquals(200, accepted.statusCode(), accepted.body());
            assertEquals("east 64 " + sha256, accepted.body().strip());
            assertEquals(List.of(new ShipmentManifestServlet.Receipt("east", 64, sha256)), List.copyOf(received));

            var rejected = upload(client, endpoint, "east", tooLarge);
            assertEquals(400, rejected.statusCode(), rejected.body());
            assertEquals(1, received.size(), "Oversize upload must not reach the receipt handler");

            var next = upload(httpClient(), endpoint, "west", manifest);
            assertEquals(200, next.statusCode(), next.body());
            assertEquals("west 64 " + sha256, next.body().strip());
            assertEquals(List.of(new ShipmentManifestServlet.Receipt("east", 64, sha256),
                    new ShipmentManifestServlet.Receipt("west", 64, sha256)), List.copyOf(received));
            System.out.printf("Multipart: 64 B east=200, 65 B=400, 64 B west=200, receipts=%d, sha256=%s%n",
                    received.size(), sha256);
        } finally {
            try {
                server.stop();
            } finally {
                server.destroy();
            }
        }

        try (var leftovers = Files.list(uploadDirectory)) {
            assertEquals(List.of(), leftovers.toList(), "Multipart temporary files must be removed");
        }
    }

    private static HttpClient httpClient() {
        return HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)
                .connectTimeout(Duration.ofSeconds(2))
                .build();
    }

    private static HttpResponse<String> upload(HttpClient client, URI endpoint, String warehouse, byte[] manifest)
            throws IOException, InterruptedException {
        // RFC multipart boundaries and field headers use CRLF.
        String prefix = ("--%s\r\n" +
                "Content-Disposition: form-data; name=\"warehouse\"\r\n\r\n" +
                "%s\r\n--%s\r\n" +
                "Content-Disposition: form-data; name=\"manifest\"; filename=\"shipments.csv\"\r\n" +
                "Content-Type: text/csv\r\n\r\n").formatted(BOUNDARY, warehouse, BOUNDARY);
        var body = HttpRequest.BodyPublishers.concat(HttpRequest.BodyPublishers.ofString(prefix),
                HttpRequest.BodyPublishers.ofByteArray(manifest),
                HttpRequest.BodyPublishers.ofString("\r\n--" + BOUNDARY + "--\r\n"));
        var request = HttpRequest.newBuilder(endpoint)
                .timeout(Duration.ofSeconds(5))
                .header("Content-Type", "multipart/form-data; boundary=" + BOUNDARY)
                .POST(body)
                .build();
        return client.send(request, HttpResponse.BodyHandlers.ofString());
    }
}
