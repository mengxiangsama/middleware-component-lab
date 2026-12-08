import ch.qos.logback.classic.Level;
import ch.qos.logback.classic.LoggerContext;
import ch.qos.logback.classic.PatternLayout;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.AppenderBase;
import java.util.ArrayList;
import java.util.List;
import java.util.Objects;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import org.slf4j.LoggerFactory;
import org.slf4j.MDC;

class Verify {
    static final String KEY = "shipment";

    static void withShipment(String shipment, Runnable work) {
        // The business convention never stores null for this identifier.
        String previous = MDC.get(KEY);
        MDC.put(KEY, Objects.requireNonNull(shipment));
        try {
            work.run();
        } finally {
            if (previous == null) MDC.remove(KEY);
            else MDC.put(KEY, previous);
        }
    }

    static final class CarrierUnavailable extends RuntimeException {}

    public static void main(String[] args) throws Exception {
        var context = (LoggerContext) LoggerFactory.getILoggerFactory();
        var logger = context.getLogger("warehouse.mdc.sample");
        logger.setAdditive(false);
        logger.setLevel(Level.INFO);
        var layout = new PatternLayout();
        layout.setContext(context);
        layout.setPattern("%msg|%X{shipment:-missing}|%X{warehouse:-missing}%n");
        layout.start();
        List<String> rendered = new ArrayList<>();
        var sink = new AppenderBase<ILoggingEvent>() {
            @Override protected void append(ILoggingEvent event) {
                rendered.add(layout.doLayout(event).stripTrailing());
            }
        };
        sink.setContext(context);
        sink.start();
        logger.addAppender(sink);

        try (var worker = Executors.newSingleThreadExecutor()) {
            long used = worker.submit(() -> {
                try {
                    MDC.put("warehouse", "east");
                    MDC.put(KEY, "order-42");
                    try (var ignored = MDC.putCloseable(KEY, "parcel-1")) {
                        logger.info("default-inner");
                    }
                    logger.info("default-after");

                    MDC.put(KEY, "order-42");
                    try {
                        withShipment("parcel-2", () -> {
                            logger.info("restoring-inner");
                            throw new CarrierUnavailable();
                        });
                        throw new AssertionError("missing expected carrier failure");
                    } catch (CarrierUnavailable expected) {
                        logger.info("restoring-after");
                    }

                    MDC.remove(KEY);
                    withShipment("parcel-3", () -> logger.info("no-parent-inner"));
                    logger.info("no-parent-after");
                    return Thread.currentThread().threadId();
                } finally {
                    MDC.clear();  // sample owns the entire top-level worker task
                }
            }).get(5, TimeUnit.SECONDS);
            long next = worker.submit(() -> {
                logger.info("next-request");
                return Thread.currentThread().threadId();
            }).get(5, TimeUnit.SECONDS);
            if (used != next) throw new AssertionError("the worker was not reused");
        } finally {
            logger.detachAppender(sink);
            sink.stop();
            layout.stop();
            context.stop();
        }
        List<String> expected = List.of(
            "default-inner|parcel-1|east", "default-after|missing|east",
            "restoring-inner|parcel-2|east", "restoring-after|order-42|east",
            "no-parent-inner|parcel-3|east", "no-parent-after|missing|east",
            "next-request|missing|missing");
        if (!rendered.equals(expected)) throw new AssertionError(rendered);
        rendered.forEach(System.out::println);
    }
}
