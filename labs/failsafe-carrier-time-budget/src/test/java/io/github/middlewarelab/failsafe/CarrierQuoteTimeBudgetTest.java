package io.github.middlewarelab.failsafe;

import java.time.Duration;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import dev.failsafe.Failsafe;
import dev.failsafe.RetryPolicy;
import dev.failsafe.Timeout;
import dev.failsafe.TimeoutExceededException;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

class CarrierQuoteTimeBudgetTest {
    private static final Duration BUDGET = Duration.ofMillis(400);
    private static final Duration RETRY_DELAY = Duration.ofMillis(700);
    private static final Quote AVAILABLE_QUOTE = new Quote("carrier-a", 860);

    @Test
    void outerTimeoutStopsTheEntireLookup() {
        var carrier = new CarrierLookup();

        assertThrows(TimeoutExceededException.class,
                () -> Failsafe.with(timeout(), retry()).get(carrier::lookup));

        assertEquals(1, carrier.attempts.get());
        assertEquals(1, carrier.interruptions.get());
    }

    @Test
    void innerTimeoutLetsRetryStartAnotherAttemptWithItsOwnBudget() {
        var carrier = new CarrierLookup();

        Quote quote = Failsafe.with(retry(), timeout()).get(carrier::lookup);

        assertEquals(AVAILABLE_QUOTE, quote);
        assertEquals(2, carrier.attempts.get());
        assertEquals(1, carrier.interruptions.get());
    }

    private static RetryPolicy<Quote> retry() {
        return RetryPolicy.<Quote>builder()
                .handle(TimeoutExceededException.class)
                .withDelay(RETRY_DELAY)
                .withMaxRetries(1)
                .build();
    }

    private static Timeout<Quote> timeout() {
        return Timeout.<Quote>builder(BUDGET).withInterrupt().build();
    }

    private record Quote(String carrier, int amountInCents) {
    }

    private static final class CarrierLookup {
        private final AtomicInteger attempts = new AtomicInteger();
        private final AtomicInteger interruptions = new AtomicInteger();
        private final CountDownLatch firstResponse = new CountDownLatch(1);

        private Quote lookup() throws InterruptedException {
            if (attempts.incrementAndGet() == 1) {
                try {
                    firstResponse.await(3, TimeUnit.SECONDS);
                    throw new AssertionError("the first request should have been interrupted by Timeout");
                } catch (InterruptedException interrupted) {
                    interruptions.incrementAndGet();
                    throw interrupted;
                }
            }
            return AVAILABLE_QUOTE;
        }
    }
}
