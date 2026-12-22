import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.*;
import java.nio.charset.StandardCharsets;
import java.time.*;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import java.util.List;
import java.util.Optional;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicLong;

class VerifyClockSkew {
    private static final DateTimeFormatter HTTP_DATE = DateTimeFormatter.RFC_1123_DATE_TIME;

    static Optional<Duration> retryDelay(HttpHeaders headers, boolean trustOriginClock) {
        var advice = headers.allValues("Retry-After");
        if (advice.size() != 1) return Optional.empty();
        var value = advice.getFirst().trim();
        if (value.matches("[0-9]+")) {
            try { return Optional.of(Duration.ofSeconds(Long.parseLong(value))); }
            catch (NumberFormatException invalid) { return Optional.empty(); }
        }
        var dates = headers.allValues("Date");
        if (!trustOriginClock || dates.size() != 1) return Optional.empty();
        try {
            var generated = ZonedDateTime.parse(dates.getFirst(), HTTP_DATE).toInstant();
            var retryAt = ZonedDateTime.parse(value, HTTP_DATE).toInstant();
            var delay = Duration.between(generated, retryAt);
            return delay.isNegative() ? Optional.empty() : Optional.of(delay);
        } catch (DateTimeParseException invalid) {
            return Optional.empty();
        }
    }

    static HttpResponse<String> attempt(HttpClient client, URI endpoint, Duration remaining) throws Exception {
        return client.send(HttpRequest.newBuilder(endpoint).GET().timeout(remaining).build(),
                HttpResponse.BodyHandlers.ofString());
    }

    static String quote(HttpClient client, URI endpoint, Duration budget, boolean trust) throws Exception {
        long deadline = System.nanoTime() + budget.toNanos();
        var reply = attempt(client, endpoint, budget);
        if (reply.statusCode() == 429) {
            var delay = retryDelay(reply.headers(), trust);
            var remaining = Duration.ofNanos(deadline - System.nanoTime());
            if (delay.isEmpty() || delay.get().compareTo(remaining.minusMillis(80)) >= 0) return "UNAVAILABLE";
            Thread.sleep(delay.get());
            remaining = Duration.ofNanos(deadline - System.nanoTime());
            if (remaining.compareTo(Duration.ofMillis(80)) < 0) return "UNAVAILABLE";
            reply = attempt(client, endpoint, remaining);
        }
        return reply.statusCode() == 200 && reply.body().equals("SKU-42,1850")
                ? reply.body() : "UNAVAILABLE";
    }

    static void check(boolean ok, Object detail) {
        if (!ok) throw new AssertionError(detail);
    }

    public static void main(String[] args) throws Exception {
        var calls = new AtomicInteger();
        var firstSent = new AtomicLong();
        var secondArrived = new AtomicLong();
        var endpoint = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        endpoint.createContext("/quote", x -> {
            try (x) {
                int n = calls.incrementAndGet();
                if (n == 1) {
                    x.getResponseHeaders().set("Retry-After", HTTP_DATE.format(Instant.now().plusSeconds(2).atZone(ZoneOffset.UTC)));
                    firstSent.set(System.nanoTime());
                    x.sendResponseHeaders(429, -1);
                } else {
                    secondArrived.set(System.nanoTime());
                    var bytes = "SKU-42,1850".getBytes(StandardCharsets.UTF_8);
                    x.sendResponseHeaders(200, bytes.length);
                    x.getResponseBody().write(bytes);
                }
            }
        });
        endpoint.start();
        try (var client = HttpClient.newBuilder().connectTimeout(Duration.ofMillis(800))
                .followRedirects(HttpClient.Redirect.NEVER).build()) {
            var uri = URI.create("http://127.0.0.1:" + endpoint.getAddress().getPort() + "/quote");
            var reply = attempt(client, uri, Duration.ofSeconds(3));
            var headers = reply.headers();
            check(reply.statusCode() == 429, reply.statusCode());
            var target = ZonedDateTime.parse(headers.firstValue("Retry-After").orElseThrow(), HTTP_DATE).toInstant();
            var date = ZonedDateTime.parse(headers.firstValue("Date").orElseThrow(), HTTP_DATE).toInstant();
            check(Duration.between(date.plusSeconds(90), target).isNegative(), "injected client skew");
            var wait = retryDelay(headers, true).orElseThrow();
            check(wait.equals(Duration.between(date, target)) && wait.toSeconds() >= 1 && wait.toSeconds() <= 2, headers);
            check(retryDelay(headers, false).isEmpty(), "untrusted origin");
            for (var bad : List.of(List.of("1", "2"), List.of("-1"), List.of("999999999999999999999"))) {
                var h = HttpHeaders.of(java.util.Map.of("Retry-After", bad), (a,b) -> true);
                check(retryDelay(h, false).isEmpty(), bad);
            }
            check(retryDelay(HttpHeaders.of(java.util.Map.of("Retry-After", List.of("2")), (a,b) -> true),
                    false).orElseThrow().equals(Duration.ofSeconds(2)), "delta seconds must not require a Date");
            calls.set(0);
            check(quote(client, uri, Duration.ofMillis(500), true).equals("UNAVAILABLE") && calls.get() == 1,
                    "budget must prevent an early retry");
            calls.set(0);
            check(quote(client, uri, Duration.ofSeconds(3), false).equals("UNAVAILABLE") && calls.get() == 1,
                    "untrusted clock must not retry");
            calls.set(0);
            var result = quote(client, uri, Duration.ofSeconds(4), true);
            check(result.equals("SKU-42,1850") && calls.get() == 2
                    && secondArrived.get() - firstSent.get() >= Duration.ofSeconds(1).toNanos(), result);
            System.out.println("client skew +90s vs origin: HTTP-date still waits 1–2s; bounded GET returns SKU-42 / 1850");
            System.out.println("500ms budget and untrusted Date: one request each; duplicate, invalid, huge hints rejected");
        } finally {
            endpoint.stop(0);
        }
    }
}
