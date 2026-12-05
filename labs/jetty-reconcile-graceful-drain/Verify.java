import java.net.URI;
import java.net.http.*;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;
import org.eclipse.jetty.server.*;
import org.eclipse.jetty.server.handler.GracefulHandler;
import org.eclipse.jetty.util.Callback;

class Verify {
    static HttpRequest call(String base, String id) {
        return HttpRequest.newBuilder(URI.create(base + "/reconcile/" + id))
                .timeout(Duration.ofSeconds(5)).POST(HttpRequest.BodyPublishers.noBody()).build();
    }

    static void check(boolean ok, String msg) {
        if (!ok) throw new AssertionError(msg);
    }

    public static void main(String[] args) throws Exception {
        var admitted = new AtomicInteger();
        var completeOld = new CompletableFuture<Runnable>();
        var commits = new AtomicInteger();
        var logic = new Handler.Abstract() {
            @Override public boolean handle(Request request, Response response, Callback callback) {
                admitted.incrementAndGet();
                if (Request.getPathInContext(request).endsWith("/old")) {
                    completeOld.complete(() -> {
                        commits.incrementAndGet();
                        response.setStatus(200);
                        response.write(true, ByteBuffer.wrap("old-committed".getBytes(StandardCharsets.UTF_8)), callback);
                    });
                } else {
                    commits.incrementAndGet();
                    response.setStatus(200);
                    response.write(true, ByteBuffer.wrap("unexpected".getBytes(StandardCharsets.UTF_8)), callback);
                }
                return true;
            }
        };
        var drain = new GracefulHandler(logic);
        var server = new Server();
        var connector = new ServerConnector(server);
        connector.setHost("127.0.0.1");
        connector.setPort(0);
        server.addConnector(connector);
        server.setHandler(drain);
        server.setStopTimeout(2_000);
        server.start();
        try (var client = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build()) {
            String base = "http://127.0.0.1:" + connector.getLocalPort();
            var old = client.sendAsync(call(base,"old"), HttpResponse.BodyHandlers.ofString());
            Runnable finish = completeOld.get(4, TimeUnit.SECONDS);
            var shutdown = drain.shutdown();
            try {
                check(drain.isShutdown() && !shutdown.isDone(), "drain must wait for old request");
                var refused = client.send(call(base,"new"), HttpResponse.BodyHandlers.discarding());
                check(refused.statusCode() == 503, "new request should be rejected");
                check(admitted.get()==1 && commits.get()==0 && !shutdown.isDone(), "new request must not reach business code");
            } finally {
                finish.run();
            }
            var result = old.get(4, TimeUnit.SECONDS);
            check(result.statusCode()==200 && result.body().equals("old-committed"), "old request must complete normally");
            shutdown.get(4, TimeUnit.SECONDS);
            check(commits.get()==1, "only the original closure committed");
            System.out.println("old in flight -> drain pending; new=503/no write; old=200/one write; drain complete");
        } finally {
            server.stop();
            server.join();
        }
    }
}
