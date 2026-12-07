import java.time.Duration;
import reactor.core.publisher.Mono;
import reactor.core.scheduler.Scheduler;
import reactor.core.scheduler.Schedulers;

class Verify {
    static final ThreadLocal<String> LEGACY = new ThreadLocal<>();
    static final Duration WAIT = Duration.ofSeconds(3);
    static final Object REQUEST = new Object();

    record Seen(String warehouse, String correlation, String legacy, String worker) {}

    static Mono<Seen> operation(String warehouse, Scheduler worker) {
        return Mono.just(warehouse).publishOn(worker)
            .flatMap(value -> Mono.deferContextual(ctx -> Mono.just(new Seen(value,
                ctx.getOrDefault(REQUEST, "missing"), LEGACY.get(), Thread.currentThread().getName()))));
    }

    static void equal(Object expected, Object got) {
        if (!java.util.Objects.equals(expected, got)) throw new AssertionError(expected + " != " + got);
    }

    public static void main(String[] args) {
        Scheduler worker = Schedulers.newSingle("carrier-context");
        LEGACY.set("entry-thread-only");
        try {
            Seen baseline = operation("east", worker).block(WAIT);
            equal(null, baseline.legacy());
            equal("missing", baseline.correlation());

            String misplaced = Mono.just("east").contextWrite(ctx -> ctx.put(REQUEST, "bad-order"))
                .flatMap(w -> Mono.deferContextual(ctx -> Mono.just(ctx.getOrDefault(REQUEST, "missing"))))
                .block(WAIT);
            equal("missing", misplaced);

            var pair = Mono.zip(operation("east", worker).contextWrite(ctx -> ctx.put(REQUEST, "quote-east")),
                                operation("west", worker).contextWrite(ctx -> ctx.put(REQUEST, "quote-west")))
                           .block(WAIT);
            Seen east = pair.getT1(), west = pair.getT2();
            equal("east", east.warehouse());
            equal("quote-east", east.correlation());
            equal("west", west.warehouse());
            equal("quote-west", west.correlation());
            equal(east.worker(), west.worker());
            equal(baseline.worker(), west.worker());
            equal(null, east.legacy());
            equal(null, west.legacy());
            equal("missing", operation("north", worker).block(WAIT).correlation());
            System.out.println("ThreadLocal lost across publishOn; contextWrite before its reader not visible.");
            System.out.println("one reused worker: east=quote-east, west=quote-west, new unscoped subscription=missing");
        } finally {
            LEGACY.remove();
            worker.dispose();
        }
    }
}
