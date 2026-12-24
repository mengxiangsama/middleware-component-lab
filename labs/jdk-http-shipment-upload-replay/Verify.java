import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.UncheckedIOException;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicInteger;

public class Verify {
    private static final byte[] EAST = utf8("warehouse,tracking,units\n东仓,000042,2\n");
    private static final byte[] WEST = utf8("warehouse,tracking,units\n西仓,000088,2\n");

    record Seen(byte[] body, int status) {}

    static class Batch {
        byte[] registered;
        int writes;
        final List<Seen> seen = new ArrayList<>();

        synchronized void handle(HttpExchange ex, String key) throws IOException {
            byte[] body = ex.getRequestBody().readNBytes(1025);
            int status;
            String reply;
            if (registered == null && Arrays.equals(body, EAST)) {
                registered = body.clone();
                writes++;
                status = 503;
                reply = "synthetic-gateway-failure-after-registration";
            } else if (registered != null && Arrays.equals(body, registered)) {
                status = 200;
                reply = "receipt/" + key;
            } else if (registered != null) {
                status = 409;
                reply = "same-key-different-bytes";
            } else {
                status = 400;
                reply = "invalid-demo-csv";
            }
            seen.add(new Seen(body, status));
            send(ex, status, reply);
        }

        synchronized String check(String key, int replayStatus, byte[] expectedReplay) {
            eq(seen.size() == 2, key + ": expected two server requests");
            eq(seen.get(0).status() == 503 && Arrays.equals(seen.get(0).body(), EAST),
                key + ": initial registration");
            eq(seen.get(1).status() == replayStatus
                && Arrays.equals(seen.get(1).body(), expectedReplay), key + ": replay bytes");
            eq(writes == 1 && Arrays.equals(registered, EAST), key + ": stored original");
            return "%s: bytes=%d,%d status=503,%d writes=%d stored=东仓/000042/2".formatted(
                key, seen.get(0).body().length, seen.get(1).body().length, replayStatus, writes);
        }
    }

    public static void main(String[] args) throws Exception {
        eq(args.length == 1, "provide a disposable writable directory");
        eq(EAST.length == WEST.length && !Arrays.equals(EAST, WEST), "same-size distinct CSV");
        Path original = Files.createTempFile(Path.of(args[0]), "shipment-", ".csv");
        var batches = new ConcurrentHashMap<String, Batch>();
        var loopback = InetAddress.getByName("127.0.0.1");
        var server = HttpServer.create(new InetSocketAddress(loopback, 0), 0);
        server.createContext("/upload", ex -> {
            try (ex) {
                String key = ex.getRequestHeaders().getFirst("Idempotency-Key");
                if (key == null || !ex.getRequestMethod().equals("POST")) {
                    send(ex, 400, "missing-key-or-wrong-method");
                    return;
                }
                batches.computeIfAbsent(key, unused -> new Batch()).handle(ex, key);
            }
        });
        try {
            server.start();
            URI uri = URI.create("http://127.0.0.1:" + server.getAddress().getPort() + "/upload");
            try (var client = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1)
                    .connectTimeout(Duration.ofSeconds(3)).build()) {
                var drained = new ByteArrayInputStream(EAST);
                var reusedCalls = new AtomicInteger();
                run(client, uri, batches, "reuse-stream", HttpRequest.BodyPublishers.ofInputStream(
                    () -> { reusedCalls.incrementAndGet(); return drained; }), () -> {}, 409,
                    new byte[0]);
                eq(reusedCalls.get() == 2, "two subscriptions on reused stream");

                Files.write(original, EAST);
                var fileCalls = new AtomicInteger();
                run(client, uri, batches, "reopen-editable-file",
                    HttpRequest.BodyPublishers.ofInputStream(() -> {
                        fileCalls.incrementAndGet();
                        try { return Files.newInputStream(original); }
                        catch (IOException e) { throw new UncheckedIOException(e); }
                    }), () -> Files.write(original, WEST), 409, WEST);
                eq(fileCalls.get() == 2, "two subscriptions on editable file");

                Files.write(original, EAST);
                byte[] snapshot = Files.readAllBytes(original); // tiny lab fixture, never mutate
                var snapshotCalls = new AtomicInteger();
                run(client, uri, batches, "fresh-stream-fixed-input",
                    HttpRequest.BodyPublishers.ofInputStream(
                        () -> { snapshotCalls.incrementAndGet(); return new ByteArrayInputStream(snapshot); }),
                    () -> Files.write(original, WEST), 200, EAST);
                eq(snapshotCalls.get() == 2, "two subscriptions on frozen bytes");

                Files.write(original, EAST);
                run(client, uri, batches, "byte-array-fixed-input",
                    HttpRequest.BodyPublishers.ofByteArray(Files.readAllBytes(original)),
                    () -> Files.write(original, WEST), 200, EAST);
            }
            eq(batches.size() == 4, "four independent batch keys");
        } finally {
            server.stop(0);
            Files.deleteIfExists(original);
        }
    }

    @FunctionalInterface interface Between { void change() throws IOException; }

    static void run(HttpClient client, URI uri, ConcurrentHashMap<String, Batch> batches,
                    String key, HttpRequest.BodyPublisher publisher, Between between,
                    int replayStatus, byte[] replayBytes) throws Exception {
        var req = HttpRequest.newBuilder(uri).timeout(Duration.ofSeconds(5))
            .header("Content-Type", "text/csv; charset=utf-8")
            .header("Idempotency-Key", key).POST(publisher).build();
        var first = client.send(req, HttpResponse.BodyHandlers.ofString());
        eq(first.statusCode() == 503
            && first.body().equals("synthetic-gateway-failure-after-registration"), key + ": first");
        between.change();
        // Explicit second send under the demo's contract. No general-purpose POST retry policy.
        var second = client.send(req, HttpResponse.BodyHandlers.ofString());
        eq(second.statusCode() == replayStatus, key + ": second status " + second.statusCode());
        eq(second.body().equals(replayStatus == 200 ? "receipt/" + key : "same-key-different-bytes"),
            key + ": correct original receipt or conflict");
        System.out.println(batches.get(key).check(key, replayStatus, replayBytes));
    }

    static void send(HttpExchange ex, int status, String body) throws IOException {
        byte[] data = utf8(body);
        ex.sendResponseHeaders(status, data.length);
        ex.getResponseBody().write(data);
    }

    static byte[] utf8(String s) { return s.getBytes(StandardCharsets.UTF_8); }

    static void eq(boolean ok, String reason) {
        if (!ok) throw new AssertionError(reason);
    }
}
