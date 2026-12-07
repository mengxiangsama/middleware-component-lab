import io.opentelemetry.sdk.common.CompletableResultCode;
import io.opentelemetry.sdk.trace.SdkTracerProvider;
import io.opentelemetry.sdk.trace.data.SpanData;
import io.opentelemetry.sdk.trace.export.BatchSpanProcessor;
import io.opentelemetry.sdk.trace.export.SpanExporter;
import java.time.Duration;
import java.util.Collection;
import java.util.List;
import java.util.Objects;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

class Verify {
    static final class Receiver implements SpanExporter {
        final List<String> received = new CopyOnWriteArrayList<>();
        final AtomicBoolean stopped = new AtomicBoolean();

        @Override public CompletableResultCode export(Collection<SpanData> spans) {
            for (SpanData span : spans) received.add(span.getName());
            return CompletableResultCode.ofSuccess();
        }

        @Override public CompletableResultCode flush() { return CompletableResultCode.ofSuccess(); }

        @Override public CompletableResultCode shutdown() {
            stopped.set(true);
            return CompletableResultCode.ofSuccess();
        }
    }

    static void equal(Object expected, Object actual) {
        if (!Objects.equals(expected, actual))
            throw new AssertionError(expected + " != " + actual);
    }

    static void await(CompletableResultCode result) {
        result.join(3, TimeUnit.SECONDS);
        if (!result.isSuccess()) throw new AssertionError("SDK completion did not succeed within budget");
    }

    public static void main(String[] args) {
        var out = new Receiver();
        var processor = BatchSpanProcessor.builder(out)
            .setScheduleDelay(Duration.ofMinutes(10))
            .setMaxQueueSize(64)
            .setMaxExportBatchSize(16)
            .build();
        var provider = SdkTracerProvider.builder().addSpanProcessor(processor).build();
        var tracer = provider.get("shipment-local-demo");
        boolean stopped = false;
        try {
            tracer.spanBuilder("load").startSpan().end();
            tracer.spanBuilder("pack").startSpan().end();
            var active = tracer.spanBuilder("dispatch").startSpan();
            equal(List.of(), List.copyOf(out.received));

            await(provider.forceFlush());
            equal(List.of("load", "pack"), List.copyOf(out.received));

            active.end();
            await(provider.shutdown());
            stopped = true;
            equal(List.of("load", "pack", "dispatch"), List.copyOf(out.received));
            equal(true, out.stopped.get());
            System.out.println("before flush=0; forceFlush exports only ended load+pack; shutdown exports ended dispatch and closes exporter");
        } finally {
            if (!stopped) provider.shutdown().join(3, TimeUnit.SECONDS);
        }
    }
}
