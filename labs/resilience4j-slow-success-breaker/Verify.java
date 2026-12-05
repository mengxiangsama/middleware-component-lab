import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.*;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import io.github.resilience4j.circuitbreaker.*;

class Verify {
    static void equal(Object got,Object expected) {
        if (!java.util.Objects.equals(got,expected)) throw new AssertionError("expected "+expected+", got "+got);
    }
    static HttpResponse<String> call(HttpClient client,HttpRequest request) throws Exception {
        var result=client.send(request,HttpResponse.BodyHandlers.ofString());
        equal(result.statusCode(),200);
        equal(result.body(),"available=42");
        return result;
    }
    public static void main(String[] args) throws Throwable {
        var server=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
        var slow=new AtomicBoolean();
        var requests=new AtomicInteger();
        try(var workers=Executors.newVirtualThreadPerTaskExecutor();
            var client=HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(2)).build()) {
            server.setExecutor(workers);
            server.createContext("/stock",e -> {
                try(e) {
                    requests.incrementAndGet();
                    if(slow.get()) {
                        try { Thread.sleep(480); }
                        catch(InterruptedException ex) { Thread.currentThread().interrupt(); return; }
                    }
                    byte[] payload="available=42".getBytes(StandardCharsets.UTF_8);
                    e.sendResponseHeaders(200,payload.length);
                    e.getResponseBody().write(payload);
                }
            });
            server.start();
            try {
                var request=HttpRequest.newBuilder(URI.create("http://127.0.0.1:"+server.getAddress().getPort()+"/stock"))
                    .timeout(Duration.ofSeconds(3)).GET().build();
                call(client,request); // warm the actual connection; not part of the observation window.
                var cb=CircuitBreaker.of("stock",CircuitBreakerConfig.custom()
                    .slidingWindowSize(2).minimumNumberOfCalls(2)
                    .failureRateThreshold(100).slowCallRateThreshold(100)
                    .slowCallDurationThreshold(Duration.ofMillis(350))
                    .waitDurationInOpenState(Duration.ofSeconds(60))
                    .permittedNumberOfCallsInHalfOpenState(2).build());
                var protectedCall=CircuitBreaker.decorateCheckedSupplier(cb,()->call(client,request));
                slow.set(true);
                protectedCall.get();
                equal(cb.getState(),CircuitBreaker.State.CLOSED);
                protectedCall.get();
                equal(cb.getState(),CircuitBreaker.State.OPEN);
                equal(cb.getMetrics().getNumberOfSlowSuccessfulCalls(),2);
                equal(cb.getMetrics().getNumberOfFailedCalls(),0);
                try { protectedCall.get(); throw new AssertionError("open breaker allowed request"); }
                catch(CallNotPermittedException expected) {}
                equal(requests.get(),3);

                slow.set(false);
                // Explicit transition to isolate the probe test from the open-state timer.
                cb.transitionToHalfOpenState();
                protectedCall.get();
                equal(cb.getState(),CircuitBreaker.State.HALF_OPEN);
                protectedCall.get();
                equal(cb.getState(),CircuitBreaker.State.CLOSED);
                equal(requests.get(),5);
                System.out.println("two slow HTTP 200s, zero failures: circuit opened, next request never reached server");
                System.out.println("two fast HTTP 200 probes: circuit closed, total actual calls=5 including warmup");
            } finally { server.stop(0); }
        }
    }
}
