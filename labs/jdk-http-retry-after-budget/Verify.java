import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.time.ZonedDateTime;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.Consumer;

public class Verify {
    static final Instant NOW = Instant.parse("2026-12-04T05:00:00Z");
    static final Duration BUDGET = Duration.ofSeconds(6);
    static final Duration RESERVE = Duration.ofSeconds(2);

    static Optional<Duration> plan(HttpResponse<?> response, Instant now, Duration remaining) {
        if (!"GET".equals(response.request().method())
                || (response.statusCode() != 429 && response.statusCode() != 503)
                || remaining.compareTo(RESERVE) < 0) return Optional.empty();
        // A date may contain a comma. Parse one complete value or decline the retry.
        var hints = response.headers().allValues("Retry-After");
        if (hints.size() != 1) return Optional.empty();
        String raw = hints.get(0).trim();
        Duration delay;
        try {
            delay = raw.matches("[0-9]+")
                    ? Duration.ofSeconds(Long.parseLong(raw))
                    : Duration.between(now, ZonedDateTime.parse(raw, DateTimeFormatter.RFC_1123_DATE_TIME)
                                                       .toInstant());
        } catch (NumberFormatException | DateTimeParseException ex) {
            return Optional.empty();
        }
        if (delay.isNegative()) delay = Duration.ZERO;
        return delay.compareTo(remaining.minus(RESERVE)) <= 0 ? Optional.of(delay) : Optional.empty();
    }

    static int read(HttpClient client, HttpRequest request, Consumer<Duration> wait) throws Exception {
        var response = client.send(request, HttpResponse.BodyHandlers.discarding());
        var delay = plan(response, NOW, BUDGET);
        if (delay.isEmpty()) return response.statusCode();
        wait.accept(delay.get()); // The exercise records this instead of sleeping.
        return client.send(request, HttpResponse.BodyHandlers.discarding()).statusCode();
    }

    static void require(boolean condition, String detail) {
        if (!condition) throw new AssertionError(detail);
    }

    public static void main(String[] args) throws Exception {
        var hits = new ConcurrentHashMap<String, Integer>();
        var retry = Map.of(
                "/delta", "2",
                "/date", DateTimeFormatter.RFC_1123_DATE_TIME.format(NOW.plusSeconds(3).atZone(ZoneOffset.UTC)),
                "/too-long", "30",
                "/bad", "not-a-delay",
                "/post", "2");
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> {
            try (exchange) {
                var path = exchange.getRequestURI().getPath();
                int number = hits.merge(path, 1, Integer::sum);
                if (number == 1) {
                    exchange.getResponseHeaders().set("Retry-After", retry.get(path));
                    exchange.sendResponseHeaders("/date".equals(path) ? 503 : 429, -1);
                } else {
                    exchange.sendResponseHeaders(200, -1);
                }
            }
        });
        server.start();
        try (var client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build()) {
            for (String path : new String[]{"/delta", "/date", "/too-long", "/bad", "/post"}) {
                var url = URI.create("http://127.0.0.1:" + server.getAddress().getPort() + path);
                var builder = HttpRequest.newBuilder(url).timeout(RESERVE);
                var request = "/post".equals(path) ? builder.POST(HttpRequest.BodyPublishers.noBody()).build()
                        : builder.GET().build();
                var waits = new java.util.ArrayList<Duration>();
                int status = read(client, request, waits::add);
                if ("/delta".equals(path) || "/date".equals(path)) {
                    var duration = Duration.ofSeconds("/delta".equals(path) ? 2 : 3);
                    require(status == 200 && waits.equals(java.util.List.of(duration))
                            && hits.get(path) == 2, path + " did not retry once");
                } else {
                    require(status == 429 && waits.isEmpty()
                            && hits.get(path) == 1, path + " unexpectedly retried");
                }
                System.out.println(path + " waits=" + waits + " hits=" + hits.get(path) + " status=" + status);
            }
        } finally {
            server.stop(0);
        }
    }
}
