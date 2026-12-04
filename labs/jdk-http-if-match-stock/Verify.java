import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.*;
import java.net.http.*;
import java.time.Duration;

class Verify {
    static class Stock {
        int units = 7;
        int version = 1;

        String tag() { return "\"stock-" + version + "\""; }

        // This lab has one process. A distributed service must enforce the condition in storage.
        synchronized void handle(HttpExchange exchange) throws IOException {
            try (exchange) {
                switch (exchange.getRequestMethod()) {
                    case "GET" -> respond(exchange, 200, Integer.toString(units), tag());
                    case "PUT" -> {
                        var headers = exchange.getRequestHeaders().get("If-Match");
                        if (headers == null) {
                            respond(exchange, 428, "send one strong ETag in If-Match", null);
                            break;
                        }
                        // Contract for this endpoint: one strong version, not wildcard or a list.
                        if (headers.size() != 1 || !headers.getFirst().matches("\"stock-[1-9][0-9]*\"")) {
                            respond(exchange, 400, "unsupported validator format", null);
                            break;
                        }
                        if (!headers.getFirst().equals(tag())) {
                            respond(exchange, 412, "reload current available stock", null);
                            break;
                        }
                        String input = new String(exchange.getRequestBody().readNBytes(4));
                        if (!input.matches("0|[1-9][0-9]{0,2}")) {
                            respond(exchange, 400, "expected available units 0 to 999", null);
                            break;
                        }
                        units = Integer.parseInt(input);
                        version++;
                        respond(exchange, 200, input, tag());
                    }
                    default -> {
                        exchange.getResponseHeaders().set("Allow", "GET, PUT");
                        respond(exchange, 405, "method not allowed", null);
                    }
                }
            }
        }
    }

    static void respond(HttpExchange e, int status, String text, String tag) throws IOException {
        if (tag != null) e.getResponseHeaders().set("ETag", tag);
        e.getResponseHeaders().set("Cache-Control", "no-store");
        var bytes = text.getBytes(java.nio.charset.StandardCharsets.US_ASCII);
        e.sendResponseHeaders(status, bytes.length);
        e.getResponseBody().write(bytes);
    }

    static void expect(HttpResponse<String> reply, int code, String text) {
        if (reply.statusCode() != code || !reply.body().equals(text)) {
            throw new AssertionError(reply.statusCode() + " " + reply.body());
        }
    }

    static HttpResponse<String> send(HttpClient client, URI url, String target, String validator)
            throws Exception {
        var builder = HttpRequest.newBuilder(url).timeout(Duration.ofSeconds(3));
        if (target == null) builder.GET();
        else builder.PUT(HttpRequest.BodyPublishers.ofString(target));
        if (validator != null) builder.header("If-Match", validator);
        return client.send(builder.build(), HttpResponse.BodyHandlers.ofString());
    }

    static String etag(HttpResponse<?> r) { return r.headers().firstValue("ETag").orElseThrow(); }

    public static void main(String[] args) throws Exception {
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/stock/sku-42", new Stock()::handle);
        server.start();
        var url = URI.create("http://127.0.0.1:" + server.getAddress().getPort() + "/stock/sku-42");
        try (var a = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build();
             var b = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build()) {
            var baseA = send(a, url, null, null);
            var baseB = send(b, url, null, null);
            expect(baseA, 200, "7");
            expect(baseB, 200, "7");
            if (!etag(baseA).equals(etag(baseB))) throw new AssertionError("not the same revision");
            expect(send(b, url, "6", null), 428, "send one strong ETag in If-Match");
            expect(send(a, url, "5", etag(baseA)), 200, "5");
            expect(send(b, url, "6", etag(baseB)), 412, "reload current available stock");
            var refreshed = send(b, url, null, null);
            expect(refreshed, 200, "5");
            // B reserves one unit from the current value, not replacing it with the old target.
            expect(send(b, url, Integer.toString(Integer.parseInt(refreshed.body()) - 1),
                        etag(refreshed)), 200, "4");
            expect(send(a, url, null, null), 200, "4");
            System.out.println("7 -> A:5 -> stale B:412 and remains 5 -> fresh B:4; missing token:428");
        } finally {
            server.stop(0);
        }
    }
}
