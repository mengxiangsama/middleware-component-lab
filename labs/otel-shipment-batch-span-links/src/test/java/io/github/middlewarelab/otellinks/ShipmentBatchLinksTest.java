package io.github.middlewarelab.otellinks;

import io.opentelemetry.api.common.AttributeKey;
import io.opentelemetry.api.common.Attributes;
import io.opentelemetry.api.trace.Span;
import io.opentelemetry.api.trace.SpanId;
import io.opentelemetry.api.trace.SpanKind;
import io.opentelemetry.api.trace.Tracer;
import io.opentelemetry.api.trace.propagation.W3CTraceContextPropagator;
import io.opentelemetry.context.Context;
import io.opentelemetry.context.propagation.TextMapGetter;
import io.opentelemetry.sdk.testing.exporter.InMemorySpanExporter;
import io.opentelemetry.sdk.trace.SdkTracerProvider;
import io.opentelemetry.sdk.trace.export.SimpleSpanProcessor;
import org.junit.jupiter.api.Test;

import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.stream.Collectors;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ShipmentBatchLinksTest {
    private static final AttributeKey<String> SHIPMENT_ID = AttributeKey.stringKey("shipment.id");
    private static final W3CTraceContextPropagator PROPAGATOR = W3CTraceContextPropagator.getInstance();
    private static final TextMapGetter<Map<String, String>> GET_HEADER = new TextMapGetter<>() {
        @Override
        public Iterable<String> keys(Map<String, String> carrier) {
            return carrier.keySet();
        }

        @Override
        public String get(Map<String, String> carrier, String key) {
            return carrier == null ? null : carrier.get(key);
        }
    };

    @Test
    void linksBatchProcessingToBothPublishersFromDifferentTraces() {
        var exporter = InMemorySpanExporter.create();
        try (var provider = SdkTracerProvider.builder()
                .addSpanProcessor(SimpleSpanProcessor.create(exporter))
                .build()) {
            Tracer tracer = provider.get("shipment-batch-lab");
            List<Message> deliveries = List.of(
                    publish(tracer, "S101"),
                    publish(tracer, "S102"),
                    new Message("S103", Map.of())
            );
            processBatch(tracer, deliveries);

            var exported = exporter.getFinishedSpanItems();
            assertEquals(3, exported.size());
            var first = exported.get(0);
            var second = exported.get(1);
            var batch = exported.get(2);
            assertEquals(SpanKind.CONSUMER, batch.getKind());
            assertEquals(3L, batch.getAttributes().get(AttributeKey.longKey("shipment.batch.size")));
            assertEquals(SpanId.getInvalid(), batch.getParentSpanId());
            assertNotEquals(first.getTraceId(), second.getTraceId());
            assertNotEquals(first.getTraceId(), batch.getTraceId());
            assertNotEquals(second.getTraceId(), batch.getTraceId());
            assertEquals(2, batch.getLinks().size());
            assertEquals(Map.of(first.getTraceId(), first.getSpanId(), second.getTraceId(), second.getSpanId()),
                    batch.getLinks().stream().collect(Collectors.toMap(
                            link -> link.getSpanContext().getTraceId(),
                            link -> link.getSpanContext().getSpanId())));
            assertEquals(Set.of("S101", "S102"), batch.getLinks().stream()
                    .map(link -> link.getAttributes().get(SHIPMENT_ID)).collect(Collectors.toSet()));
            assertTrue(batch.getLinks().stream().allMatch(link -> link.getSpanContext().isRemote()));
            System.out.println("Batch has one new trace, two verified publisher links, and no parent");
        }
    }

    private static Message publish(Tracer tracer, String shipmentId) {
        Span producer = tracer.spanBuilder("publish shipment").setNoParent().setSpanKind(SpanKind.PRODUCER)
                .setAttribute(SHIPMENT_ID, shipmentId).startSpan();
        try {
            Map<String, String> headers = new HashMap<>();
            PROPAGATOR.inject(Context.root().with(producer), headers, Map::put);
            return new Message(shipmentId, Map.copyOf(headers));
        } finally {
            producer.end();
        }
    }

    private static void processBatch(Tracer tracer, List<Message> messages) {
        var builder = tracer.spanBuilder("process shipment batch").setNoParent().setSpanKind(SpanKind.CONSUMER);
        for (Message message : messages) {
            Context extracted = PROPAGATOR.extract(Context.root(), message.headers(), GET_HEADER);
            var origin = Span.fromContext(extracted).getSpanContext();
            if (origin.isValid()) {
                builder.addLink(origin, Attributes.of(SHIPMENT_ID, message.shipmentId()));
            }
        }
        Span consumer = builder.startSpan();
        try {
            consumer.setAttribute("shipment.batch.size", (long) messages.size());
        } finally {
            consumer.end();
        }
    }

    private record Message(String shipmentId, Map<String, String> headers) {}
}
