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
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.stream.Collectors;

public class BoxPriceHttp {
    private final Map<String, Long> activeSessions = new ConcurrentHashMap<>(
            Map.of("lab_session=fixture-a", 1L, "lab_session=fixture-b", 2L));
    private final List<BoxListPricing.Box> boxes = List.of(
            new BoxListPricing.Box(11, BoxListPricing.Status.SELLING,
                    BoxListPricing.amount("15"), BoxListPricing.amount("10.50")),
            new BoxListPricing.Box(21, BoxListPricing.Status.SELLING,
                    BoxListPricing.amount("10"), null));

    void handle(HttpExchange exchange) throws IOException {
        try (exchange) {
            // This single URL returns user-dependent prices even if this request is anonymous.
            exchange.getResponseHeaders().set("Cache-Control", "private, no-store");
            if (!"GET".equals(exchange.getRequestMethod())) {
                exchange.getResponseHeaders().set("Allow", "GET");
                exchange.sendResponseHeaders(405, -1);
                return;
            }
            // Fixed test session adapter, not a production cookie parser or login implementation.
            String cookie = exchange.getRequestHeaders().getFirst("Cookie");
            Long member = cookie == null ? null : activeSessions.get(cookie);
            var views = BoxListPricing.list(boxes, member, (id, boxIds) ->
                    Map.of(11L, BoxListPricing.amount(id == 1L ? "9" : "0")));
            // Only bounded decimal, long and enum values are emitted by this fixed fixture.
            // Use your normal framework JSON serializer when integrating it.
            byte[] body = views.stream().map(v -> """
                    {"id":%d,"effectivePrice":"%s","priceSource":"%s"}""".formatted(
                        v.id(), v.displayPrice(), v.priceSource().name()))
                    .collect(Collectors.joining(",", "[", "]")).getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().set("Content-Type", "application/json");
            exchange.sendResponseHeaders(200, body.length);
            exchange.getResponseBody().write(body);
        }
    }

    static void check(HttpClient client, URI endpoint, String cookie, boolean previousValidator,
                      String expected) throws IOException, InterruptedException {
        var request = HttpRequest.newBuilder(endpoint).timeout(Duration.ofSeconds(4));
        if (cookie != null) request.header("Cookie", cookie);
        if (previousValidator) request.header("If-None-Match", "\"old-member-response\"");
        var response = client.send(request.build(), HttpResponse.BodyHandlers.ofString());
        BoxListPricing.equal(response.statusCode(), 200);
        BoxListPricing.equal(response.headers().firstValue("cache-control").orElseThrow(),
                "private, no-store");
        BoxListPricing.equal(response.headers().firstValue("content-type").orElseThrow(),
                "application/json");
        BoxListPricing.equal(response.headers().firstValue("etag").isEmpty(), true);
        BoxListPricing.equal(response.body(), expected);
        System.out.println(response.statusCode() + " " +
                response.headers().firstValue("cache-control").orElseThrow() + " " + response.body());
    }

    public static void main(String[] args) throws Exception {
        var fixture = new BoxPriceHttp();
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/boxes", fixture::handle);
        server.start();
        var endpoint = URI.create("http://127.0.0.1:" + server.getAddress().getPort() + "/boxes");
        String plain = "{\"id\":21,\"effectivePrice\":\"10.00\",\"priceSource\":\"BASE\"}";
        String guest = "[" + plain + ",{\"id\":11,\"effectivePrice\":\"10.50\",\"priceSource\":\"PUBLIC_PROMO\"}]";
        String memberA = "[{\"id\":11,\"effectivePrice\":\"9.00\",\"priceSource\":\"MEMBER_COUPON\"}," + plain + "]";
        String memberB = "[{\"id\":11,\"effectivePrice\":\"0.00\",\"priceSource\":\"MEMBER_COUPON\"}," + plain + "]";
        try (var one = HttpClient.newHttpClient(); var two = HttpClient.newHttpClient()) {
            check(one, endpoint, null, false, guest);
            check(one, endpoint, "lab_session=fixture-a", false, memberA);
            check(two, endpoint, "lab_session=fixture-b", false, memberB);
            check(one, endpoint, "lab_session=fixture-a", true, memberA);
            fixture.activeSessions.remove("lab_session=fixture-a");
            check(one, endpoint, "lab_session=fixture-a", true, guest); // stale cookie after revocation
            check(one, endpoint, null, true, guest);       // cookie removed in client
            check(two, endpoint, "lab_session=fixture-b", false, memberB);
            System.out.println("PASS loopback login, second member, revoked cookie and stale validator");
        } finally {
            server.stop(0);
        }
    }
}
