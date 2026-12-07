import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.net.ProxySelector;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;

class Verify {
    static final String PATH = "/carrier/v1/shipments/000021";
    static final String QUERY = "warehouse=east";

    static String get(HttpClient client, URI uri) throws Exception {
        var req = HttpRequest.newBuilder(uri).timeout(Duration.ofSeconds(2)).GET().build();
        var res = client.send(req, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
        if (res.statusCode() != 200) throw new AssertionError(res.statusCode());
        return res.body();
    }

    static void same(Object expected, Object got) {
        if (!expected.equals(got)) throw new AssertionError("expected=" + expected + "; actual=" + got);
    }

    public static void main(String[] args) throws Exception {
        var calls = new java.util.concurrent.ConcurrentLinkedQueue<String>();
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> {
            try (exchange) {
                var requested = exchange.getRequestURI();
                calls.add(requested.toString());
                String response = PATH.equals(requested.getPath()) && QUERY.equals(requested.getRawQuery())
                    ? "000021,7" : "platform-landing";
                byte[] bytes = response.getBytes(StandardCharsets.UTF_8);
                exchange.sendResponseHeaders(200, bytes.length);
                exchange.getResponseBody().write(bytes);
            }
        });
        server.start();
        try (var client = HttpClient.newBuilder()
                .proxy(ProxySelector.of(null)).connectTimeout(Duration.ofSeconds(1)).build()) {
            var origin = "http://127.0.0.1:" + server.getAddress().getPort();
            var relative = "shipments/000021?" + QUERY;
            var withoutSlash = URI.create(origin + "/carrier/v1");
            var base = URI.create(origin + "/carrier/v1/");
            same("platform-landing", get(client, withoutSlash.resolve(relative)));
            same("platform-landing", get(client, base.resolve("/" + relative)));
            same("000021,7", get(client, base.resolve(relative)));
            same(List.of("/carrier/shipments/000021?" + QUERY,
                         "/shipments/000021?" + QUERY,
                         PATH + "?" + QUERY), new ArrayList<>(calls));
            System.out.println("all HTTP 200; only directory base + relative route returns 000021,7");
            System.out.println(new ArrayList<>(calls));
        } finally {
            server.stop(0);
        }
    }
}
