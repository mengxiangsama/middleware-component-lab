import io.nats.client.*;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.List;
import java.util.concurrent.*;

class Verify {
    static final Duration WAIT = Duration.ofSeconds(4);
    static final List<String> IDS = List.of("000031", "000032", "000033");

    static void check(boolean yes, String problem) {
        if (!yes) throw new AssertionError(problem);
    }

    static void scenario(String url, boolean drain) throws Exception {
        var started = new CopyOnWriteArrayList<String>();
        var finished = new CopyOnWriteArrayList<String>();
        var firstBegan = new CountDownLatch(1);
        var firstExited = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        try (Connection producer = Nats.connect(url); Connection worker = Nats.connect(url)) {
            var subject = drain ? "labels.drain" : "labels.close";
            var dispatcher = worker.createDispatcher(message -> {
                var shipment = new String(message.getData(), StandardCharsets.UTF_8);
                started.add(shipment);
                if (!shipment.equals(IDS.getFirst())) {
                    finished.add(shipment);
                    return;
                }
                firstBegan.countDown();
                try {
                    check(release.await(8, TimeUnit.SECONDS), "test did not release first callback");
                    finished.add(shipment);
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                } finally {
                    firstExited.countDown();
                }
            });
            try {
                dispatcher.subscribe(subject);
                worker.flush(WAIT);
                for (var shipment : IDS) {
                    producer.publish(subject, shipment.getBytes(StandardCharsets.UTF_8));
                }
                producer.flush(WAIT);
                check(firstBegan.await(3, TimeUnit.SECONDS), "first callback did not start");
                long deadline = System.nanoTime() + WAIT.toNanos();
                while (dispatcher.getPendingMessageCount() < 2 && System.nanoTime() < deadline) {
                    Thread.sleep(10);
                }
                check(started.equals(List.of(IDS.getFirst())), "unexpected started=" + started);
                check(dispatcher.getPendingMessageCount() == 2,
                    "both messages must be queued locally: " + dispatcher.getPendingMessageCount());

                if (drain) {
                    var stopping = dispatcher.drain(WAIT);
                    check(!stopping.isDone(), "drain completed before the first callback could finish");
                    release.countDown();
                    check(stopping.get(6, TimeUnit.SECONDS), "drain did not finish within budget");
                    check(started.equals(IDS) && finished.equals(IDS), "drain callbacks: " + finished);
                    System.out.println("drain: queued=2, completed 000031/000032/000033 before completion");
                } else {
                    worker.closeDispatcher(dispatcher);
                    release.countDown();
                    check(firstExited.await(3, TimeUnit.SECONDS), "active callback did not exit");
                    check(!dispatcher.isActive() && started.equals(List.of(IDS.getFirst())),
                        "close unexpectedly ran queued work: " + started);
                    System.out.println("close: queued=2, only 000031 started; 000032/000033 not handled");
                }
            } finally {
                release.countDown();
            }
        }
    }

    static void offloaded(String url) throws Exception {
        var accepted = new CompletableFuture<Future<String>>();
        var entered = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        try (var executor = Executors.newSingleThreadExecutor();
             Connection producer = Nats.connect(url); Connection worker = Nats.connect(url)) {
            try {
                var dispatcher = worker.createDispatcher(m -> {
                    var shipment = new String(m.getData(), StandardCharsets.UTF_8);
                    accepted.complete(executor.submit(() -> {
                        entered.countDown();
                        check(release.await(8, TimeUnit.SECONDS), "external work did not get released");
                        return shipment;
                    }));
                });
                dispatcher.subscribe("labels.offload");
                worker.flush(WAIT);
                producer.publish("labels.offload", "000034".getBytes(StandardCharsets.UTF_8));
                producer.flush(WAIT);
                var outside = accepted.get(3, TimeUnit.SECONDS);
                check(entered.await(3, TimeUnit.SECONDS), "external task did not start");
                check(dispatcher.drain(WAIT).get(6, TimeUnit.SECONDS), "dispatcher drain failed");
                check(!outside.isDone(), "offloaded task finished with its gate closed");
                release.countDown();
                check(outside.get(3, TimeUnit.SECONDS).equals("000034"), "wrong offloaded shipment");
                System.out.println("offload: successful drain while 000034 still pending in app; app must await its own work");
            } finally {
                release.countDown();
            }
        }
    }

    public static void main(String[] args) throws Exception {
        check(args[0].startsWith("nats://127.0.0.1:"), "local test broker only");
        scenario(args[0], false);
        scenario(args[0], true);
        offloaded(args[0]);
        System.out.println("PASS isolated Core NATS close vs drain");
    }
}
