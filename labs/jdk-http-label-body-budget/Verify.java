import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.*;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.concurrent.*;

class Verify {
    static final String LABEL = "label:000031:000042";
    static final long REQUEST_MS = 1200;

    static void check(boolean good, String message) {
        if (!good) throw new AssertionError(message);
    }

    static void reply(HttpExchange exchange, String label, CountDownLatch gate, CountDownLatch sent) {
        try (exchange) {
            var bytes = label.getBytes(StandardCharsets.UTF_8);
            exchange.sendResponseHeaders(200, bytes.length);
            var body = exchange.getResponseBody();
            body.write(bytes, 0, 1);
            body.flush();
            if (sent != null) sent.countDown();
            if (gate != null && !gate.await(8, TimeUnit.SECONDS)) {
                throw new AssertionError("fixture gate not released");
            }
            body.write(bytes, 1, bytes.length - 1);
        } catch (IOException e) {
            // The server may see the connection close after intentional cancellation.
            if (gate == null) throw new RuntimeException(e);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    static HttpRequest req(String base, String path) {
        return HttpRequest.newBuilder(URI.create(base + path))
            .timeout(Duration.ofMillis(REQUEST_MS))
            .GET().build();
    }

    static String verifyLabel(HttpResponse<byte[]> response) throws IOException {
        var content = new String(response.body(), StandardCharsets.UTF_8);
        if (response.statusCode() != 200 || !content.equals(LABEL)) {
            throw new IOException("Not the complete label for this shipment");
        }
        return content;
    }

    static String awaitComplete(CompletableFuture<HttpResponse<byte[]>> operation, long ms)
        throws InterruptedException, ExecutionException, TimeoutException, IOException {
        try {
            return verifyLabel(operation.get(ms, TimeUnit.MILLISECONDS));
        } catch (TimeoutException | InterruptedException e) {
            operation.cancel(true);
            throw e;
        }
    }

    public static void main(String[] args) throws Exception {
        var rawGate = new CountDownLatch(1);
        var boundedGate = new CountDownLatch(1);
        var headersAndByteSent = new CountDownLatch(1);
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        try (var executor = Executors.newVirtualThreadPerTaskExecutor()) {
            server.setExecutor(executor);
            server.createContext("/raw", x -> reply(x, LABEL, rawGate, null));
            server.createContext("/bounded", x -> reply(x, LABEL, boundedGate, headersAndByteSent));
            server.createContext("/complete", x -> reply(x, LABEL, null, null));
            server.createContext("/wrong", x -> reply(x, "label:000032:000042", null, null));
            server.start();
            String base = "http://127.0.0.1:" + server.getAddress().getPort();

            try (var client = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).build()) {
                try {
                    check(awaitComplete(client.sendAsync(req(base, "/complete"),
                        HttpResponse.BodyHandlers.ofByteArray()), 3000).equals(LABEL), "warmup");

                    var early = client.send(req(base, "/raw"), HttpResponse.BodyHandlers.ofInputStream());
                    check(early.statusCode() == 200, "raw status");
                    try (var stream = early.body()) {
                        check(stream.read() == 'l', "first body byte");
                        var rest = executor.submit(stream::readAllBytes);
                        try {
                            rest.get(REQUEST_MS + 250, TimeUnit.MILLISECONDS);
                            throw new AssertionError("body unexpectedly finished with the gate closed");
                        } catch (TimeoutException expected) {
                            check(!rest.isDone(), "read still waits beyond HttpRequest timeout");
                        } finally {
                            rawGate.countDown();
                        }
                        check(("l" + new String(rest.get(2, TimeUnit.SECONDS), StandardCharsets.UTF_8))
                            .equals(LABEL), "raw label after release");
                    }
                    System.out.println("raw: HTTP 200 and first byte; read still pending after 1450 ms; complete after release");

                    long started = System.nanoTime();
                    var operation = client.sendAsync(req(base, "/bounded"), HttpResponse.BodyHandlers.ofByteArray());
                    check(headersAndByteSent.await(900, TimeUnit.MILLISECONDS), "fixture must have sent headers and first byte");
                    long remaining = Math.max(1, 1900 - TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started));
                    try {
                        awaitComplete(operation, remaining);
                        throw new AssertionError("incomplete body was accepted");
                    } catch (TimeoutException expected) {
                        check(operation.isCompletedExceptionally(), "operation not cancelled");
                    } finally {
                        boundedGate.countDown();
                    }
                    System.out.println("budget: full-body deadline reached; cancellation, no partial label accepted");

                    try {
                        awaitComplete(client.sendAsync(req(base, "/wrong"),
                            HttpResponse.BodyHandlers.ofByteArray()), 3000);
                        throw new AssertionError("wrong shipment label accepted");
                    } catch (IOException expected) {
                        check(expected.getMessage().contains("complete label"), "unexpected error: " + expected);
                    }
                    check(awaitComplete(client.sendAsync(req(base, "/complete"),
                        HttpResponse.BodyHandlers.ofByteArray()), 3000).equals(LABEL), "usable retry");
                    System.out.println("PASS: wrong shipment label rejected despite HTTP 200; valid request returns label:000031:000042");
                } finally {
                    rawGate.countDown();
                    boundedGate.countDown();
                }
            } finally {
                server.stop(0);
            }
        }
    }
}
