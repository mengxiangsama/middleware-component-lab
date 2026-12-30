import ch.qos.logback.classic.AsyncAppender;
import ch.qos.logback.classic.LoggerContext;
import ch.qos.logback.classic.PatternLayout;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.AppenderBase;
import ch.qos.logback.core.FileAppender;
import ch.qos.logback.classic.encoder.JsonEncoder;
import ch.qos.logback.core.rolling.FixedWindowRollingPolicy;
import ch.qos.logback.core.rolling.RollingFileAppender;
import ch.qos.logback.core.rolling.SizeBasedTriggeringPolicy;
import ch.qos.logback.core.util.Duration;
import ch.qos.logback.core.util.FileSize;
import java.nio.file.Files;
import java.nio.file.Path;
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

        final RollingFileAppender<ILoggingEvent> rolling = new RollingFileAppender<>();

        Gate(LoggerContext context, String output) throws java.io.IOException {
            setContext(context);
            setName("test-downstream");
            layout = new PatternLayout();
            layout.setContext(context);
            layout.setPattern("%msg | %kvp | %X{order}");
            layout.start();

            file.setContext(context);
            file.setName("shipment-json");
            file.setFile(output);
            file.setEncoder(encoder(context));
            file.start();
            expect(file.isStarted(), true);

            // A new, private directory prevents rotation of pre-existing archives.
            Path dir = Files.createDirectory(Path.of(output + ".window"));
            rolling.setContext(context);
            rolling.setName("shipment-window");
            rolling.setFile(dir.resolve("active.jsonl").toString());
            rolling.setEncoder(encoder(context));
            var window = new FixedWindowRollingPolicy();
            window.setContext(context);
            window.setParent(rolling);
            window.setFileNamePattern(dir.resolve("history.%i.jsonl").toString());
            window.setMinIndex(1);
            window.setMaxIndex(2);
            window.start();
            rolling.setRollingPolicy(window);
            var size = new SizeBasedTriggeringPolicy<ILoggingEvent>();
            size.setContext(context);
            // Force a check before every write, even within the same millisecond.
            size.setCheckIncrement(Duration.buildByMilliseconds(0));
            size.setMaxFileSize(new FileSize(1));
            size.start();
            rolling.setTriggeringPolicy(size);
            rolling.start();
            expect(rolling.isStarted(), true);
        }

        private static JsonEncoder encoder(LoggerContext context) {
            var encoder = new JsonEncoder();
            encoder.setContext(context);
            encoder.setWithFormattedMessage(true);
            encoder.setWithArguments(true);
            encoder.setWithKVPList(true);
            encoder.start();
            return encoder;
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
                rolling.doAppend(event);
            } catch (Exception e) {
                failure.set(e);
            } finally {
                if (!event.getMessage().equals("gate")) rendered.countDown();
            }
        }

        @Override public void stop() {
            super.stop();
            rolling.stop();
            file.stop();
            layout.stop();
        }
    }

    public static void main(String[] args) throws Exception {
        if (args.length != 1 && !(args.length == 2 && List.of("replay", "conflict").contains(args[1])))
            throw new IllegalArgumentException("expected a new JSONL path and optional replay or conflict mode");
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
                if (args.length == 2) {
                    for (int version = 1; version <= 3; version++) {
                        MDC.put("event", "E" + version);
                        MDC.put("version", Integer.toString(version));
                        String status = version == 3 && args[1].equals("replay") ? "SHIPPED" : "PENDING";
                        logger.atInfo().addArgument(status).addKeyValue("status", status).log("shipment {}");
                    }
                    downstream.release.countDown();
                    await(downstream.rendered, "three shipment events");
                    if (downstream.failure.get() != null) throw downstream.failure.get();
                    return;
                }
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
                MDC.remove("event");
                MDC.remove("version");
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
