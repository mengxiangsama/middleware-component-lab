import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.ByteBuffer;
import java.nio.channels.Channels;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

import static java.nio.file.StandardCopyOption.ATOMIC_MOVE;

public class Verify {
    record Meta(long length, String version) {}
    static final String OLD = "version,waybill,cents\nv1,000042,1200\n";
    static final String EQUAL_NEXT = "version,waybill,cents\nv2,000099,8500\n";
    static final String LONGER_NEXT = EQUAL_NEXT + "v2,000100,0\n";

    static void check(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    // Example CSV has its immutable snapshot version in the first data row.
    static Meta inspect(FileChannel file) throws IOException {
        var prefix = ByteBuffer.allocate(64);
        while (prefix.hasRemaining() && file.read(prefix) > 0) {}
        String text = new String(prefix.array(), 0, prefix.position(), StandardCharsets.US_ASCII);
        int start = text.indexOf('\n') + 1;
        int comma = text.indexOf(',', start);
        if (start <= 0 || comma <= start || !text.substring(start, comma).matches("v[0-9]+")) {
            throw new IOException("unrecognized report version");
        }
        file.position(0);
        return new Meta(file.size(), text.substring(start, comma));
    }

    static void send(HttpExchange exchange, FileChannel file, Meta meta) throws IOException {
        exchange.getResponseHeaders().set("X-Report-Version", meta.version());
        exchange.getResponseHeaders().set("Content-Type", "text/csv");
        exchange.sendResponseHeaders(200, meta.length());
        Channels.newInputStream(file).transferTo(exchange.getResponseBody());
    }

    static void waitOn(CountDownLatch latch) throws IOException {
        try {
            if (!latch.await(5, TimeUnit.SECONDS)) throw new IOException("test switch timed out");
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw new IOException("test wait interrupted", ex);
        }
    }

    static void publish(Path current, String content) throws IOException {
        Path staged = Files.createTempFile(current.getParent(), "stage-", ".csv");
        try {
            Files.writeString(staged, content);
            // For this tested local provider, an existing alias is replaced atomically.
            Files.move(staged, current, ATOMIC_MOVE);
        } finally {
            Files.deleteIfExists(staged);
        }
    }

    static void assertResponse(HttpResponse<String> response, String version, String content) {
        check(response.statusCode() == 200, "HTTP status");
        check(response.headers().firstValue("X-Report-Version").orElseThrow().equals(version), "header version");
        check(response.headers().firstValueAsLong("Content-Length").orElseThrow()
              == content.getBytes(StandardCharsets.UTF_8).length, "HTTP length matches bytes");
        check(response.body().equals(content), "body must match expected bytes");
    }

    static void exercise(Path current, boolean pinned) throws Exception {
        publish(current, OLD);
        var looked = new CountDownLatch(1);
        var changed = new CountDownLatch(1);
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/report", exchange -> {
            try (exchange) {
                if (pinned) {
                    try (FileChannel file = FileChannel.open(current)) {
                        Meta meta = inspect(file);
                        looked.countDown(); // Simulates the publisher replacing the alias mid-request.
                        waitOn(changed);
                        send(exchange, file, meta);
                    }
                } else {
                    Meta meta;
                    try (FileChannel file = FileChannel.open(current)) {
                        meta = inspect(file);
                    }
                    looked.countDown();
                    waitOn(changed);
                    try (FileChannel second = FileChannel.open(current)) {
                        send(exchange, second, meta);
                    }
                }
            }
        });
        server.start();
        try (var client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(3)).build()) {
            var request = HttpRequest.newBuilder(URI.create("http://127.0.0.1:"
                + server.getAddress().getPort() + "/report")).timeout(Duration.ofSeconds(6)).build();
            var inflight = client.sendAsync(request, HttpResponse.BodyHandlers.ofString());
            String next = pinned ? LONGER_NEXT : EQUAL_NEXT;
            try {
                waitOn(looked);
                publish(current, next);
            } finally {
                changed.countDown();
            }
            var first = inflight.get(7, TimeUnit.SECONDS);
            assertResponse(first, "v1", pinned ? OLD : EQUAL_NEXT);
            var second = client.send(request, HttpResponse.BodyHandlers.ofString());
            assertResponse(second, "v2", next);
            System.out.println(pinned
                ? "single descriptor: held response v1 (1200 cents); fresh response v2 (8500 + 0 cents)"
                : "two opens: HTTP 200 and matching length, but v1 header returned v2 row (8500 cents)");
        } finally {
            changed.countDown();
            server.stop(0);
        }
    }

    public static void main(String[] args) throws Exception {
        Path root = Files.createTempDirectory("jdk-report-snapshot-");
        Path current = root.resolve("current.csv");
        try {
            exercise(current, false);
            exercise(current, true);
            System.out.println(System.getProperty("java.version") + "; " + Files.getFileStore(root).type());
        } finally {
            Files.deleteIfExists(current);
            Files.delete(root); // Any leaked stage file fails cleanup verification.
        }
    }
}
