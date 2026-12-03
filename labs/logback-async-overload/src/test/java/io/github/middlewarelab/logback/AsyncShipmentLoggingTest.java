package io.github.middlewarelab.logback;

import ch.qos.logback.classic.AsyncAppender;
import ch.qos.logback.classic.Level;
import ch.qos.logback.classic.LoggerContext;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.classic.util.LogbackMDCAdapter;
import ch.qos.logback.core.AppenderBase;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.CountDownLatch;

import static java.util.concurrent.TimeUnit.SECONDS;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class AsyncShipmentLoggingTest {
    private static final int QUEUE_SIZE = 10;
    private static final String IN_FLIGHT = "shipment reconciliation started";

    @Test
    @Timeout(20)
    void dropsInfoNearCapacityKeepsWarnAndDrainsAcceptedEventsInOrder() throws InterruptedException {
        LoggerContext context = new LoggerContext();
        context.setMDCAdapter(new LogbackMDCAdapter());
        context.start();

        var sink = new PausedSink();
        try {
            sink.setContext(context);
            sink.setName("paused-sink");
            sink.start();

            var async = new AsyncAppender();
            async.setContext(context);
            async.setName("shipment-async");
            async.setQueueSize(QUEUE_SIZE);
            async.setMaxFlushTime(5_000);
            async.addAppender(sink);
            async.start();

            var logger = context.getLogger("shipment-logging");
            logger.setAdditive(false);
            logger.setLevel(Level.INFO);
            logger.addAppender(async);
            assertEquals(2, async.getDiscardingThreshold());
            assertFalse(async.isNeverBlock());

            logger.info(IN_FLIGHT);
            assertTrue(sink.firstWriteStarted.await(5, SECONDS), "the worker must reach the sink");
            assertEquals(0, async.getNumberOfElementsInQueue());

            List<Seen> expected = new ArrayList<>();
            expected.add(new Seen(Level.INFO, IN_FLIGHT));
            for (int sequence = 1; sequence <= 9; sequence++) {
                String message = "shipment checked " + sequence;
                logger.info(message);
                expected.add(new Seen(Level.INFO, message));
            }
            assertEquals(9, async.getNumberOfElementsInQueue());
            assertEquals(1, async.getRemainingCapacity());

            logger.info("shipment detail after discard threshold");
            assertEquals(9, async.getNumberOfElementsInQueue());

            String warning = "shipment needs manual review";
            logger.warn(warning);
            expected.add(new Seen(Level.WARN, warning));
            assertEquals(10, async.getNumberOfElementsInQueue());

            sink.releaseFirstWrite.countDown();
            assertTrue(sink.written.await(5, SECONDS), "the sink must receive the accepted events");
            async.stop();

            assertEquals(0, async.getNumberOfElementsInQueue());
            assertEquals(expected, sink.seen);
            System.out.printf("9 queued -> INFO dropped -> WARN queued as item 10 -> %d ordered events, queue empty%n",
                    sink.seen.size());
        } finally {
            sink.releaseFirstWrite.countDown();
            context.stop();
        }
    }

    private record Seen(Level level, String message) {
    }

    private static final class PausedSink extends AppenderBase<ILoggingEvent> {
        private final CountDownLatch firstWriteStarted = new CountDownLatch(1);
        private final CountDownLatch releaseFirstWrite = new CountDownLatch(1);
        private final CountDownLatch written = new CountDownLatch(QUEUE_SIZE + 1);
        private final List<Seen> seen = new CopyOnWriteArrayList<>();

        @Override
        protected void append(ILoggingEvent event) {
            if (IN_FLIGHT.equals(event.getFormattedMessage())) {
                firstWriteStarted.countDown();
                try {
                    if (!releaseFirstWrite.await(10, SECONDS)) {
                        throw new IllegalStateException("the test did not release the sink");
                    }
                } catch (InterruptedException interrupted) {
                    Thread.currentThread().interrupt();
                    throw new IllegalStateException("the first write was interrupted", interrupted);
                }
            }

            seen.add(new Seen(event.getLevel(), event.getFormattedMessage()));
            written.countDown();
        }
    }
}
