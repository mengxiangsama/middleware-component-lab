import io.github.resilience4j.circuitbreaker.CircuitBreaker;
import java.net.URI;
import java.time.Duration;
import java.util.concurrent.atomic.AtomicInteger;

import static io.github.resilience4j.circuitbreaker.CircuitBreaker.State.CLOSED;
import static io.github.resilience4j.circuitbreaker.CircuitBreaker.State.HALF_OPEN;
import static io.github.resilience4j.circuitbreaker.CircuitBreaker.State.OPEN;

/** Counterpart to nginx-stock-read-fallback/verify_reader.py. Use only the local test gateway. */
public final class ProxyReadDemo {
    private static void check(InventoryReader reader, String sku, InventoryReader.Status status,
                              Integer quantity, CircuitBreaker.State state, int failures) {
        InventoryReader.Result actual = reader.read(sku);
        if (!actual.equals(new InventoryReader.Result(status, quantity))
                || reader.breaker.getState() != state
                || reader.breaker.getMetrics().getNumberOfFailedCalls() != failures) {
            throw new AssertionError(sku + " returned " + actual + " with " + reader.breaker.getState()
                    + ", failures=" + reader.breaker.getMetrics().getNumberOfFailedCalls());
        }
    }

    private static void watch(InventoryReader reader, AtomicInteger retries) {
        reader.retry.getEventPublisher().onRetry(event -> retries.incrementAndGet());
    }

    public static void main(String[] args) throws InterruptedException {
        URI edge = URI.create("http://127.0.0.1:" + Integer.parseInt(args[0]) + "/");
        URI stock = edge.resolve("stock/");
        AtomicInteger retries = new AtomicInteger();

        // Control: the direct-read policy retries a final 503 from the proxy.
        InventoryReader layered = new InventoryReader(stock, 1);
        watch(layered, retries);
        check(layered, "layered", InventoryReader.Status.CIRCUIT_OPEN, null, OPEN, 2);
        if (retries.get() != 2 || layered.breaker.getMetrics().getNumberOfNotPermittedCalls() != 1) {
            throw new AssertionError("Expected two scheduled retries, the last blocked before HTTP");
        }
        System.out.println("layered: reads=1 retry_events=2 denied=1 result=CIRCUIT_OPEN");

        retries.set(0);
        InventoryReader single = InventoryReader.viaFailoverProxy(stock, 1);
        watch(single, retries);
        check(single, "first", InventoryReader.Status.UNAVAILABLE, null, CLOSED, 1);
        check(single, "second", InventoryReader.Status.UNAVAILABLE, null, OPEN, 2);
        check(single, "blocked", InventoryReader.Status.CIRCUIT_OPEN, null, OPEN, 2);
        if (single.breaker.getMetrics().getNumberOfNotPermittedCalls() != 1) {
            throw new AssertionError("The third read should be denied");
        }

        // Both probes reach a healthy backup while the primary continues to return 503.
        Thread.sleep(5200); // The public reader uses a real clock and a five-second open interval.
        check(single, "probe", InventoryReader.Status.QUANTITY, 0, HALF_OPEN, 0);
        check(single, "probe", InventoryReader.Status.QUANTITY, 0, CLOSED, 0);
        System.out.println("recovery: backup=0 HALF_OPEN -> backup=0 CLOSED");

        // A separate window isolates successful fallback and the time limit controls.
        InventoryReader reads = InventoryReader.viaFailoverProxy(stock, 1);
        watch(reads, retries);
        check(reads, "primary", InventoryReader.Status.QUANTITY, 42, CLOSED, 0);
        check(reads, "empty", InventoryReader.Status.QUANTITY, 0, CLOSED, 0);
        check(reads, "gone", InventoryReader.Status.NOT_FOUND, null, CLOSED, 0);
        check(reads, "slow", InventoryReader.Status.UNAVAILABLE, null, CLOSED, 1);
        check(reads, "healthy", InventoryReader.Status.QUANTITY, 42, CLOSED, 1);
        check(reads, "wait", InventoryReader.Status.QUANTITY, 7, CLOSED, 0);

        InventoryReader wide = InventoryReader.viaFailoverProxy(edge.resolve("wide/"), 1);
        watch(wide, retries);
        check(wide, "slow", InventoryReader.Status.QUANTITY, 7, CLOSED, 0);
        // When a 503 can carry a shared backoff, disable proxy failover on that route.
        InventoryReader respect = new InventoryReader(edge.resolve("respect/"), 1);
        watch(respect, retries);
        check(respect, "wait", InventoryReader.Status.UNAVAILABLE, null, CLOSED, 1);
        // An already-started 200 is not a complete stock value.
        URI body = edge.resolve("body/");
        InventoryReader complete = InventoryReader.viaFailoverProxy(body, 1, Duration.ofMillis(1600));
        check(complete, "drip-ok", InventoryReader.Status.QUANTITY, 72, CLOSED, 0);
        InventoryReader deadline = InventoryReader.viaFailoverProxy(body, 1, Duration.ofMillis(450));
        watch(deadline, retries);
        check(deadline, "primary", InventoryReader.Status.QUANTITY, 42, CLOSED, 0);
        long started = System.nanoTime();
        check(deadline, "drip-timeout", InventoryReader.Status.UNAVAILABLE, null, CLOSED, 1);
        long elapsed = Duration.ofNanos(System.nanoTime() - started).toMillis();
        if (elapsed < 350 || elapsed >= 1300) throw new AssertionError("Unexpected deadline: " + elapsed);
        System.out.println("body: complete=72; partial=UNAVAILABLE elapsed_ms=" + elapsed);
        if (retries.get() != 0) throw new AssertionError("Unexpected retry at the application");
        System.out.println("proxy: first=UNAVAILABLE second=UNAVAILABLE third=CIRCUIT_OPEN retry_events=0");
        System.out.println("stock: primary=42 backup=0 gone=NOT_FOUND slow=UNAVAILABLE healthy=42 wide=7");
        System.out.println("Retry-After: failover=7 off=UNAVAILABLE");
    }
}
