import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.atomic.AtomicInteger;

class Verify {
    record Quote(String route, int cents) {}

    static CompletableFuture<Quote> request(HttpClient client, URI url, String route, String basket) {
        return client.sendAsync(HttpRequest.newBuilder(url).timeout(Duration.ofSeconds(5)).build(),
                                HttpResponse.BodyHandlers.ofString())
            .thenApply(reply -> {
                if (reply.statusCode() != 200) throw new IllegalArgumentException("non-200 " + route);
                var fields = reply.body().split(":", -1);
                if (fields.length != 2 || !basket.equals(fields[0]) || !fields[1].matches("[0-9]{1,8}"))
                    throw new IllegalArgumentException("wrong basket or money " + route);
                return new Quote(route, Integer.parseInt(fields[1]));
            });
    }

    // The same absolute monotonic deadline is set before dispatch.
    static CompletableFuture<Quote> firstValid(List<CompletableFuture<Quote>> lanes, long deadline) {
        if (lanes.isEmpty()) throw new IllegalArgumentException("no route configured");
        var answer = new CompletableFuture<Quote>();
        var remaining = new AtomicInteger(lanes.size());
        for (var lane : lanes) {
            lane.whenComplete((quote, error) -> {
                if (deadline - System.nanoTime() <= 0)
                    answer.completeExceptionally(new TimeoutException("checkout deadline"));
                else if (error == null)
                    answer.complete(quote);
                else if (remaining.decrementAndGet() == 0)
                    answer.completeExceptionally(new IllegalStateException("all routes failed", error));
            });
        }
        return answer.orTimeout(Math.max(0, deadline - System.nanoTime()), TimeUnit.NANOSECONDS);
    }

    static void reply(HttpExchange ex, int status, String msg, CountDownLatch gate) throws IOException {
        try (ex) {
            if (gate != null && !gate.await(6, TimeUnit.SECONDS)) throw new IOException("fixture gate timeout");
            byte[] data = msg.getBytes(StandardCharsets.UTF_8);
            ex.sendResponseHeaders(status, data.length);
            ex.getResponseBody().write(data);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new IOException(e);
        }
    }

    static void fails(CompletableFuture<?> f, Class<? extends Throwable> kind) throws Exception {
        try {
            throw new AssertionError("unexpected success: " + f.get(6, TimeUnit.SECONDS));
        } catch (ExecutionException e) {
            if (!kind.isInstance(e.getCause())) throw new AssertionError(e);
        }
    }

    static long deadline(long millis) {
        return System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(millis);
    }

    public static void main(String[] args) throws Exception {
        var http = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        var backup = new CountDownLatch(1);
        var late = new CountDownLatch(1);
        try (var handlers = Executors.newFixedThreadPool(4);
             var client = HttpClient.newHttpClient()) {
            http.setExecutor(handlers);
            http.createContext("/fail", x -> reply(x, 503, "", null));
            http.createContext("/wrong", x -> reply(x, 200, "wrong:0", null));
            http.createContext("/backup", x -> reply(x, 200, "basket-7:1749", backup));
            http.createContext("/late", x -> reply(x, 200, "basket-7:0", late));
            http.start();
            try {
                var base = URI.create("http://127.0.0.1:" + http.getAddress().getPort());
                long by = deadline(4200);
                var a = request(client, base.resolve("/fail"), "A", "basket-7");
                var b = request(client, base.resolve("/backup"), "B", "basket-7");
                var badBody = request(client, base.resolve("/wrong"), "C", "basket-7");
                var valid = firstValid(List.of(a, b, badBody), by);
                fails(CompletableFuture.anyOf(a, b), IllegalArgumentException.class);
                fails(badBody, IllegalArgumentException.class);
                if (valid.isDone()) throw new AssertionError("closed before the valid lane was released");
                backup.countDown();
                if (!new Quote("B", 1749).equals(valid.get(6, TimeUnit.SECONDS)))
                    throw new AssertionError("wrong quote");
                fails(firstValid(List.of(a, badBody), deadline(1500)), IllegalStateException.class);
                long shortBy = deadline(200);
                var after = request(client, base.resolve("/late"), "D", "basket-7");
                var expired = firstValid(List.of(after), shortBy);
                fails(expired, TimeoutException.class);
                late.countDown();
                if (!new Quote("D", 0).equals(after.get(6, TimeUnit.SECONDS)))
                    throw new AssertionError("real free freight was lost");
                fails(expired, TimeoutException.class);
                var fresh = request(client, base.resolve("/late"), "D", "basket-7");
                if (!new Quote("D", 0).equals(firstValid(List.of(fresh), deadline(1800))
                                                        .get(6, TimeUnit.SECONDS)))
                    throw new AssertionError("free freight rejected in live page");
                System.out.println("PASS: HTTP 503 wins anyOf; wrong HTTP 200 rejected; B=1749; all fail, late zero blocked, fresh zero accepted");
            } finally {
                backup.countDown();
                late.countDown();
                http.stop(0);
            }
        }
    }
}
