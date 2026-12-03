package io.github.middlewarelab.threadbulkhead;

import io.github.resilience4j.bulkhead.BulkheadFullException;
import io.github.resilience4j.bulkhead.ThreadPoolBulkhead;
import io.github.resilience4j.bulkhead.ThreadPoolBulkheadConfig;
import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentQuoteBulkheadTest {
    @Test
    void offloadsTwoQuotesAndRejectsTheThirdWhileItsQueueIsFull() throws Exception {
        var config = ThreadPoolBulkheadConfig.custom()
                .coreThreadPoolSize(1)
                .maxThreadPoolSize(1)
                .queueCapacity(1)
                .build();
        var firstStarted = new CountDownLatch(1);
        var releaseFirst = new CountDownLatch(1);
        var worker = new AtomicReference<Thread>();
        var rejected = new AtomicInteger();
        List<String> processedShipments = new CopyOnWriteArrayList<>();

        try (var carrierQuotes = ThreadPoolBulkhead.of("carrier-quotes", config)) {
            carrierQuotes.getEventPublisher().onCallRejected(event -> rejected.incrementAndGet());
            try {
                var first = carrierQuotes.executeSupplier(() -> {
                    worker.set(Thread.currentThread());
                    firstStarted.countDown();
                    awaitRelease(releaseFirst);
                    processedShipments.add("S101");
                    return "S101=4900";
                }).toCompletableFuture();
                assertTrue(firstStarted.await(10, TimeUnit.SECONDS));
                assertNotSame(Thread.currentThread(), worker.get());

                var queued = carrierQuotes.executeSupplier(() -> {
                    processedShipments.add("S102");
                    return "S102=5100";
                }).toCompletableFuture();
                assertFalse(queued.isDone());
                assertEquals(1, carrierQuotes.getMetrics().getQueueDepth());

                assertThrows(BulkheadFullException.class, () -> carrierQuotes.executeSupplier(() -> {
                    processedShipments.add("S103");
                    return "S103=5200";
                }));
                assertEquals(1, rejected.get());
                assertEquals(List.of(), processedShipments);

                releaseFirst.countDown();
                assertEquals("S101=4900", first.get(10, TimeUnit.SECONDS));
                assertEquals("S102=5100", queued.get(10, TimeUnit.SECONDS));
                assertEquals(List.of("S101", "S102"), processedShipments);
                assertEquals(0, carrierQuotes.getMetrics().getQueueDepth());
                System.out.println("worker=" + worker.get().getName()
                        + ", processed=" + processedShipments + ", rejected=" + rejected.get());
            } finally {
                releaseFirst.countDown();
            }
        }
    }

    private static void awaitRelease(CountDownLatch latch) {
        try {
            if (!latch.await(10, TimeUnit.SECONDS)) {
                throw new IllegalStateException("Quote fixture timed out waiting for release");
            }
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
            throw new IllegalStateException("Quote fixture was interrupted", interrupted);
        }
    }
}
