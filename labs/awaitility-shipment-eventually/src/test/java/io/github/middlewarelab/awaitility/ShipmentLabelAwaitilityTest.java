package io.github.middlewarelab.awaitility;

import org.awaitility.core.TerminalFailureException;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;

import java.time.Duration;
import java.util.Queue;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

import static io.github.middlewarelab.awaitility.ShipmentLabelAwaitilityTest.Phase.CARRIER_REJECTED;
import static io.github.middlewarelab.awaitility.ShipmentLabelAwaitilityTest.Phase.LABEL_READY;
import static io.github.middlewarelab.awaitility.ShipmentLabelAwaitilityTest.Phase.PENDING;
import static java.util.concurrent.TimeUnit.SECONDS;
import static org.awaitility.Awaitility.await;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrowsExactly;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentLabelAwaitilityTest {
    private static final String REJECTION = "carrier rejected label request for SHIP-101";

    private final AtomicReference<Projection> projection = new AtomicReference<>(new Projection(PENDING, null));
    private final Queue<Phase> readinessPolls = new ConcurrentLinkedQueue<>();
    private final AtomicInteger pollsWhenRejected = new AtomicInteger(-1);
    private final CountDownLatch pendingWasRead = new CountDownLatch(1);
    private final ExecutorService consumer = Executors.newSingleThreadExecutor();

    @AfterEach
    void stopConsumer() throws InterruptedException {
        consumer.shutdownNow();
        assertTrue(consumer.awaitTermination(5, SECONDS), "consumer thread did not stop");
    }

    @Test
    void pollsUntilTheIndependentConsumerPublishesTheLabel() throws Exception {
        Future<Projection> previous = publishFromConsumer(new Projection(LABEL_READY, "LBL-101"));

        awaitLabel();

        assertEquals(PENDING, previous.get(5, SECONDS).phase());
        assertEquals(PENDING, readinessPolls.peek());
        assertTrue(readinessPolls.contains(LABEL_READY));
        assertTrue(readinessPolls.size() >= 2);
        assertEquals(new Projection(LABEL_READY, "LBL-101"), projection.get());
        System.out.printf("Label ready: %s, readiness polls: %s%n", projection.get(), readinessPolls);
    }

    @Test
    void failsFastWhenTheConsumerPublishesATerminalRejection() throws Exception {
        Future<Projection> previous = publishFromConsumer(new Projection(CARRIER_REJECTED, null));

        TerminalFailureException failure = assertThrowsExactly(TerminalFailureException.class, this::awaitLabel);

        assertEquals(PENDING, previous.get(5, SECONDS).phase());
        assertEquals(REJECTION, failure.getMessage());
        assertEquals(PENDING, readinessPolls.peek());
        assertTrue(pollsWhenRejected.get() >= 1);
        assertEquals(pollsWhenRejected.get(), readinessPolls.size(), "no readiness poll after fail-fast");
        assertEquals(CARRIER_REJECTED, projection.get().phase());
        System.out.printf("Fail-fast: %s, readiness polls: %d, polls after rejection detection: %d%n",
                failure.getMessage(), readinessPolls.size(), readinessPolls.size() - pollsWhenRejected.get());
    }

    private Future<Projection> publishFromConsumer(Projection next) {
        return consumer.submit(() -> {
            if (!pendingWasRead.await(5, SECONDS)) {
                throw new TimeoutException("the test did not observe the pending shipment");
            }
            return projection.getAndSet(next);
        });
    }

    private void awaitLabel() {
        await("label for SHIP-101")
                .pollDelay(Duration.ZERO)
                .pollInterval(Duration.ofMillis(25))
                .atMost(Duration.ofSeconds(5))
                .failFast(REJECTION, this::carrierRejected)
                .until(this::labelReady);
    }

    private boolean carrierRejected() {
        if (projection.get().phase() != CARRIER_REJECTED) {
            return false;
        }
        pollsWhenRejected.set(readinessPolls.size());
        return true;
    }

    private boolean labelReady() {
        Phase phase = projection.get().phase();
        readinessPolls.add(phase);
        if (phase == PENDING) {
            pendingWasRead.countDown();
        }
        return phase == LABEL_READY;
    }

    enum Phase {
        PENDING, LABEL_READY, CARRIER_REJECTED
    }

    private record Projection(Phase phase, String labelId) {
    }
}
