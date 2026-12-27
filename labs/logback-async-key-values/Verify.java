import ch.qos.logback.classic.AsyncAppender;
import ch.qos.logback.classic.LoggerContext;
import ch.qos.logback.classic.PatternLayout;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.AppenderBase;
import ch.qos.logback.core.FileAppender;
import ch.qos.logback.classic.encoder.JsonEncoder;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import org.slf4j.MDC;

class Verify {
    static void await(CountDownLatch latch, String step) throws InterruptedException {
        if (!latch.await(5, TimeUnit.SECONDS)) throw new AssertionError("timed out: " + step);
    }

    static void expect(Object actual, Object expected) {
        if (!expected.equals(actual)) throw new AssertionError("expected " + expected + ", got " + actual);
    }

    static class Gate extends AppenderBase<ILoggingEvent> {
        final CountDownLatch blocked = new CountDownLatch(1);
        final CountDownLatch release = new CountDownLatch(1);
        final CountDownLatch rendered = new CountDownLatch(3);
        final AtomicReference<Exception> failure = new AtomicReference<>();
        final List<String> lines = new ArrayList<>();
        final PatternLayout layout;

        final FileAppender<ILoggingEvent> file = new FileAppender<>();

        Gate(LoggerContext context, String output) {
            setContext(context);
            setName("test-downstream");
            layout = new PatternLayout();
            layout.setContext(context);
            layout.setPattern("%msg | %kvp | %X{order}");
            layout.start();

            var encoder = new JsonEncoder();
            encoder.setContext(context);
            encoder.setWithFormattedMessage(true);
            encoder.setWithArguments(true);
            encoder.setWithKVPList(true);
            encoder.start();
            file.setContext(context);
            file.setName("shipment-json");
            file.setFile(output);
            file.setEncoder(encoder);
            file.start();
            expect(file.isStarted(), true);
        }

        @Override protected void append(ILoggingEvent event) {
            try {
                if (event.getMessage().equals("gate")) {
                    blocked.countDown();
                    await(release, "release downstream");
                    return;
                }
                lines.add(layout.doLayout(event));
                file.doAppend(event);
            } catch (Exception e) {
                failure.set(e);
            } finally {
                if (!event.getMessage().equals("gate")) rendered.countDown();
            }
        }

        @Override public void stop() {
            super.stop();
            file.stop();
            layout.stop();
        }
    }

    public static void main(String[] args) throws Exception {
        if (args.length != 1) throw new IllegalArgumentException("expected a new JSONL output path");
        java.nio.file.Files.createFile(java.nio.file.Path.of(args[0]));
        var ctx = new LoggerContext();
        try {
            ctx.setMDCAdapter(MDC.getMDCAdapter());
            ctx.start();
            var logger = ctx.getLogger("shipment");
            logger.setAdditive(false);
            var downstream = new Gate(ctx, args[0]);
            downstream.start();
            var async = new AsyncAppender();
            async.setContext(ctx);
            async.setName("shipment-async");
            async.setQueueSize(16);
            async.setDiscardingThreshold(0);
            async.setNeverBlock(false);
            async.setMaxFlushTime(6000);
            async.addAppender(downstream);
            async.start();
            logger.addAppender(async);
            try {
                logger.info("gate");
                await(downstream.blocked, "appender worker reached gate");
                MDC.put("order", "O42");
                var mutable = new StringBuilder("PENDING");
                logger.atInfo().addArgument(mutable).addKeyValue("status", mutable).log("unsafe {}");
                // Use the immutable scalar captured at the business transition.
                String snapshot = mutable.toString();
                logger.atInfo().addArgument(mutable).addKeyValue("status", snapshot).log("field-only {}");
                logger.atInfo().addArgument(snapshot).addKeyValue("status", snapshot).log("safe {}");
                mutable.replace(0, mutable.length(), "SHIPPED");
                MDC.put("order", "O43");
                downstream.release.countDown();
                await(downstream.rendered, "three layout results");
                if (downstream.failure.get() != null) throw downstream.failure.get();
                expect(downstream.lines, List.of("unsafe PENDING | status=\"SHIPPED\" | O42",
                                                 "field-only PENDING | status=\"PENDING\" | O42",
                                                 "safe PENDING | status=\"PENDING\" | O42"));
                downstream.lines.forEach(System.out::println);
            } finally {
                MDC.remove("order");
                downstream.release.countDown();
                async.stop();
                downstream.stop();
            }
        } finally {
            ctx.stop();
        }
    }
}
