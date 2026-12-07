import io.opentelemetry.api.trace.Span;
import io.opentelemetry.api.trace.Tracer;
import io.opentelemetry.context.Context;
import io.opentelemetry.sdk.testing.exporter.InMemorySpanExporter;
import io.opentelemetry.sdk.trace.SdkTracerProvider;
import io.opentelemetry.sdk.trace.export.SimpleSpanProcessor;
import io.opentelemetry.sdk.trace.data.SpanData;
import java.util.Map;
import java.util.concurrent.*;
import java.util.function.Function;
import java.util.stream.Collectors;

class Verify {
    static void check(boolean ok, Object detail) {
        if (!ok) throw new AssertionError(detail);
    }

    static long label(Tracer tracer, String work, boolean fail) {
        var span = tracer.spanBuilder(work).startSpan();
        try (var scope = span.makeCurrent()) {
            if (fail) throw new IllegalStateException("simulated label rejected");
            return Thread.currentThread().threadId();
        } finally {
            span.end();
        }
    }

    static <T> T await(Future<T> task) throws Exception {
        return task.get(5, TimeUnit.SECONDS);
    }

    public static void main(String[] args) throws Exception {
        var output = InMemorySpanExporter.create();
        var release = new CountDownLatch(1);
        try (var sdk = SdkTracerProvider.builder().addSpanProcessor(SimpleSpanProcessor.create(output)).build();
             var raw = Executors.newSingleThreadExecutor()) {
            var tracer = sdk.get("shipment-lab");
            var wrapped = Context.taskWrapping(raw);
            var workerThread = await(raw.submit(() -> Thread.currentThread().threadId()));
            var waiting = raw.submit(() -> {
                check(release.await(8, TimeUnit.SECONDS), "gate timeout");
                return Thread.currentThread().threadId();
            });
            var first = tracer.spanBuilder("accept-000031").setNoParent().startSpan();
            var second = tracer.spanBuilder("accept-000032").setNoParent().startSpan();
            try {
                Future<Long> bare, a, b;
                try (var context = first.makeCurrent()) {
                    bare = raw.submit(() -> label(tracer, "bare-000031", false));
                    a = wrapped.submit(() -> label(tracer, "make-000031", false));
                }
                try (var context = second.makeCurrent()) {
                    b = wrapped.submit(() -> label(tracer, "make-000032", true));
                }
                check(!Span.current().getSpanContext().isValid(), "caller scope leaked");
                release.countDown();
                check(await(waiting) == workerThread, "worker did not get reused");
                check(await(bare) == workerThread && await(a) == workerThread, "wrong thread");
                try {
                    await(b);
                    throw new AssertionError("failing task succeeded");
                } catch (ExecutionException expected) {
                    check(expected.getCause() instanceof IllegalStateException, expected);
                }
                check(await(raw.submit(() -> Thread.currentThread().threadId() == workerThread &&
                    !Span.current().getSpanContext().isValid())), "worker scope leaked after a failure");
            } finally {
                release.countDown();
                first.end();
                second.end();
            }
            Map<String, SpanData> spans = output.getFinishedSpanItems().stream()
                .collect(Collectors.toMap(SpanData::getName, Function.identity()));
            check(spans.size() == 5, spans.keySet());
            var dropped = spans.get("bare-000031");
            check(!dropped.getParentSpanContext().isValid() &&
                !dropped.getTraceId().equals(first.getSpanContext().getTraceId()), dropped);
            for (String id : new String[]{"000031", "000032"}) {
                var parent = spans.get("accept-" + id);
                var child = spans.get("make-" + id);
                check(child.getTraceId().equals(parent.getTraceId()) &&
                    child.getParentSpanId().equals(parent.getSpanId()), child);
            }
            check(!spans.get("make-000031").getTraceId().equals(spans.get("make-000032").getTraceId()), spans);
            System.out.println("PASS OpenTelemetry: raw worker starts a new trace, wrapping preserves two distinct parents, failure leaves no worker context");
        }
    }
}
