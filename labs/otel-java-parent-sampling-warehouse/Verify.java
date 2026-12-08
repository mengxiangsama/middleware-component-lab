import io.opentelemetry.api.trace.Span;
import io.opentelemetry.api.trace.Tracer;
import io.opentelemetry.api.trace.propagation.W3CTraceContextPropagator;
import io.opentelemetry.context.Context;
import io.opentelemetry.context.propagation.TextMapGetter;
import io.opentelemetry.sdk.common.CompletableResultCode;
import io.opentelemetry.sdk.trace.SdkTracerProvider;
import io.opentelemetry.sdk.trace.data.SpanData;
import io.opentelemetry.sdk.trace.export.SimpleSpanProcessor;
import io.opentelemetry.sdk.trace.export.SpanExporter;
import io.opentelemetry.sdk.trace.samplers.Sampler;
import java.util.ArrayList;
import java.util.Collection;
import java.util.List;
import java.util.Map;

class Verify {
    static final String TRACE = "0af7651916cd43dd8448eb211c80319c";
    static final String PARENT = "b7ad6b7169203331";
    static final TextMapGetter<Map<String, String>> GETTER = new TextMapGetter<>() {
        public Iterable<String> keys(Map<String, String> carrier) { return carrier.keySet(); }
        public String get(Map<String, String> carrier, String key) {
            return carrier == null ? null : carrier.get(key);
        }
    };

    static void expect(boolean condition, Object details) {
        if (!condition) throw new AssertionError(details);
    }

    static Context parent(String flags) {
        var header = Map.of("traceparent", "00-" + TRACE + "-" + PARENT + "-" + flags);
        var context = W3CTraceContextPropagator.getInstance().extract(Context.root(), header, GETTER);
        var parsed = Span.fromContext(context).getSpanContext();
        expect(parsed.isRemote() && parsed.getTraceId().equals(TRACE)
                && parsed.getSpanId().equals(PARENT), parsed);
        return context;
    }

    public static void main(String[] args) {
        List<SpanData> received = new ArrayList<>();
        SpanExporter locally = new SpanExporter() {
            public CompletableResultCode export(Collection<SpanData> spans) {
                received.addAll(spans);
                return CompletableResultCode.ofSuccess();
            }
            public CompletableResultCode flush() { return CompletableResultCode.ofSuccess(); }
            public CompletableResultCode shutdown() { return CompletableResultCode.ofSuccess(); }
        };
        try (var sdk = SdkTracerProvider.builder().setSampler(Sampler.parentBased(Sampler.alwaysOn()))
                .addSpanProcessor(SimpleSpanProcessor.create(locally)).build()) {
            Tracer tracer = sdk.get("scan-lab");
            Span notRecorded = tracer.spanBuilder("warehouse-unsampled").setParent(parent("00")).startSpan();
            expect(!notRecorded.isRecording() && notRecorded.getSpanContext().isValid()
                    && notRecorded.getSpanContext().getTraceId().equals(TRACE), notRecorded);
            notRecorded.end();
            expect(received.isEmpty(), received);
            Span sampled = tracer.spanBuilder("warehouse-sampled").setParent(parent("01")).startSpan();
            expect(sampled.isRecording(), sampled);
            sampled.end();
            expect(received.size() == 1 && received.getFirst().getTraceId().equals(TRACE)
                    && received.getFirst().getParentSpanId().equals(PARENT), received);

            Span solo = tracer.spanBuilder("local-control-root").setNoParent().startSpan();
            expect(solo.isRecording() && !solo.getSpanContext().getTraceId().equals(TRACE), solo);
            solo.end();
            expect(received.stream().map(SpanData::getName).toList()
                    .equals(List.of("warehouse-sampled", "local-control-root")), received);
            expect(!received.getLast().getParentSpanContext().isValid(), received);
        }
        System.out.println("ParentBased(AlwaysOn root); W3C 00 valid trace/no recording/no export; "
                + "W3C 01 same trace+parent/exported; root control recorded on a different trace");
    }
}
