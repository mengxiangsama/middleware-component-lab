import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.atomic.AtomicInteger;

public class VerifyAmbiguous {
    static void check(HttpClient client, int status, List<String> hints) throws Exception {
        var hits = new AtomicInteger();
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/stock", exchange -> {
            try (exchange) {
                if (hits.incrementAndGet() == 1) {
                    for (String hint : hints) {
                        exchange.getResponseHeaders().add("Retry-After", hint);
                    }
                    exchange.sendResponseHeaders(status, -1);
                } else {
                    exchange.sendResponseHeaders(200, -1);
                }
            }
        });
        server.start();
        try {
            URI uri = URI.create("http://127.0.0.1:" + server.getAddress().getPort() + "/stock");
            var request = HttpRequest.newBuilder(uri).timeout(Duration.ofSeconds(2)).GET().build();
            var waits = new ArrayList<Duration>();
            int result = Verify.read(client, request, waits::add);
            System.out.println(status + " hints=" + hints + " hits=" + hits.get() + " result=" + result);
            Verify.require(hits.get() == 1 && waits.isEmpty() && result == status,
                    "ambiguous advice must not trigger a second stock query");
        } finally {
            server.stop(0);
        }
    }

    public static void main(String[] args) throws Exception {
        try (var client = HttpClient.newHttpClient()) {
            check(client, 429, List.of("0", "30"));
            check(client, 503, List.of("30", "0"));
            check(client, 429, List.of("0", "0"));
            check(client, 503, List.of("0, 30"));
        }
    }
}
