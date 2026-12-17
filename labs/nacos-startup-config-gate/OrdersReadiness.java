import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.Instant;
import java.util.concurrent.CountDownLatch;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import org.springframework.boot.availability.ApplicationAvailabilityBean;
import org.springframework.boot.availability.AvailabilityChangeEvent;
import org.springframework.boot.availability.ReadinessState;
import org.springframework.context.support.GenericApplicationContext;

class OrdersReadiness {
    static void answer(HttpExchange exchange, int code, String body) throws java.io.IOException {
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        try (exchange) {
            exchange.getResponseHeaders().set("Content-Type", "text/plain; charset=utf-8");
            exchange.sendResponseHeaders(code, bytes.length);
            exchange.getResponseBody().write(bytes);
        }
    }

    public static void main(String[] args) throws Exception {
        var availability = new ApplicationAvailabilityBean();
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        var app = new GenericApplicationContext();
        Runtime.getRuntime().addShutdownHook(new Thread(() -> {
            server.stop(0);
            app.close();
        }));
        server.createContext("/livez", e -> answer(e, 200, "alive"));
        server.createContext("/readyz", e -> {
            boolean ready = availability.getReadinessState() == ReadinessState.ACCEPTING_TRAFFIC;
            answer(e, ready ? 200 : 503, ready ? "ready" : "not ready");
        });
        server.createContext("/orders", e -> {
            boolean ready = availability.getReadinessState() == ReadinessState.ACCEPTING_TRAFFIC;
            answer(e, ready ? 200 : 503, ready ? "orders accepted" : "orders not served");
        });
        server.start();
        System.out.println("PORT=" + server.getAddress().getPort());
        // Test fixture only: hold startup so the test can observe pre-gate HTTP.
        Path start = Path.of(args[4]);
        Instant deadline = Instant.now().plus(Duration.ofSeconds(20));
        while (!Files.exists(start) && Instant.now().isBefore(deadline)) Thread.sleep(40);
        if (!Files.exists(start)) throw new IllegalStateException("test did not release startup");

        // Keep HTTP alive but unavailable to orders if Nacos fetch or binding fails.
        try {
            String result = Gate.check(app, Gate.fetch(args[0], args[1]), args[2],
                                       args[3].equals("allow"));
            if (result.startsWith("READY")) {
                app.refresh();
                availability.onApplicationEvent(
                    new AvailabilityChangeEvent<>(app, ReadinessState.ACCEPTING_TRAFFIC));
            }
            System.out.println(result);
        } catch (Exception failure) {
            System.out.println("BLOCKED startup-error");
        }
        new CountDownLatch(1).await();
    }
}
