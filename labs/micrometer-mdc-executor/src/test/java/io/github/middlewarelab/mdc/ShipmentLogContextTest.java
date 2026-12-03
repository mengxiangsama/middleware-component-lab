package io.github.middlewarelab.mdc;

import java.util.List;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.AppenderBase;
import io.micrometer.context.ContextExecutorService;
import io.micrometer.context.ContextRegistry;
import io.micrometer.context.ContextSnapshotFactory;
import io.micrometer.context.integration.Slf4jThreadLocalAccessor;
import org.junit.jupiter.api.Test;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentLogContextTest {
    private static final String REQUEST_ID = "shipmentRequestId";
    private static final String EXECUTION_LAYER = "executionLayer";
    private static final int WAIT_SECONDS = 5;

    @Test
    void propagatesOnlyTheRequestIdAndRestoresTheWorkerAfterFailure() throws Exception {
        var contexts = new ContextRegistry().registerThreadLocalAccessor(new Slf4jThreadLocalAccessor(REQUEST_ID));
        var snapshots = ContextSnapshotFactory.builder().contextRegistry(contexts).build();
        var worker = Executors.newSingleThreadExecutor();
        var contextualWorker = ContextExecutorService.wrap(worker, snapshots);
        var permit = new CountDownLatch(1);
        var logger = (Logger) LoggerFactory.getLogger("middlewarelab.shipment.inventory");
        var events = new ConcurrentLinkedQueue<LogLine>();
        var appender = new AppenderBase<ILoggingEvent>() {
            @Override
            protected void append(ILoggingEvent event) {
                var context = event.getMDCPropertyMap();
                events.add(new LogLine(event.getFormattedMessage(), context.get(REQUEST_ID),
                        context.get(EXECUTION_LAYER)));
            }
        };
        appender.setContext(logger.getLoggerContext());
        appender.start();
        logger.addAppender(appender);

        try {
            var gate = worker.submit(() -> {
                MDC.put(EXECUTION_LAYER, "stock-pool");
                assertTrue(permit.await(WAIT_SECONDS, TimeUnit.SECONDS));
                return null;
            });

            MDC.put(EXECUTION_LAYER, "web-thread");
            MDC.put(REQUEST_ID, "shipment-101");
            var raw = worker.submit(() -> logger.info("plain"));
            var first = contextualWorker.submit(() -> logger.info("accepted"));

            MDC.put(REQUEST_ID, "shipment-102");
            var failed = contextualWorker.submit(() -> {
                logger.info("failed");
                throw new IllegalStateException("fixture stock backend unavailable");
            });

            MDC.remove(REQUEST_ID);
            var after = worker.submit(() -> {
                logger.info("after");
                MDC.remove(EXECUTION_LAYER);
            });
            permit.countDown();

            gate.get(WAIT_SECONDS, TimeUnit.SECONDS);
            raw.get(WAIT_SECONDS, TimeUnit.SECONDS);
            first.get(WAIT_SECONDS, TimeUnit.SECONDS);
            var failure = assertThrows(ExecutionException.class, () -> failed.get(WAIT_SECONDS, TimeUnit.SECONDS));
            assertEquals("fixture stock backend unavailable", failure.getCause().getMessage());
            after.get(WAIT_SECONDS, TimeUnit.SECONDS);

            assertEquals(List.of(
                    new LogLine("plain", null, "stock-pool"),
                    new LogLine("accepted", "shipment-101", "stock-pool"),
                    new LogLine("failed", "shipment-102", "stock-pool"),
                    new LogLine("after", null, "stock-pool")
            ), List.copyOf(events));
            System.out.println("MDC events: " + events);
        } finally {
            MDC.remove(REQUEST_ID);
            MDC.remove(EXECUTION_LAYER);
            permit.countDown();
            worker.shutdownNow();
            logger.detachAppender(appender);
            appender.stop();
        }
    }

    private record LogLine(String message, String requestId, String executionLayer) {
    }
}
